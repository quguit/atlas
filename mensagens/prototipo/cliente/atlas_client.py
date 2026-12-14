"""Cliente Python do ATLAS Mensagens.

Implementa o lado do cliente dos algoritmos do artigo:
- criptografia de ponta a ponta com libsodium (PyNaCl): crypto_box em
  conversas 1:1 e crypto_secretbox com chave de grupo em grupos;
- fila local de envios pendentes, reenviados com o mesmo identificador (cid)
  após reconexão;
- reconexão com espera exponencial e jitter ("full jitter");
- sincronização por cursor ao (re)conectar;
- descarte de entregas duplicadas pelo identificador da mensagem (mid).

Usado tanto pelo chat de terminal (chat_cli.py) quanto pelos experimentos.
"""
from __future__ import annotations

import asyncio
import base64
import json
import random
import time
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable

import httpx
import nacl.utils
from nacl.public import Box, PrivateKey, PublicKey
from nacl.secret import SecretBox
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed

_UUID_EPOCH = 0x01B21DD213814000


def mid_key(mid: str):
    u = uuid.UUID(mid)
    return (u.time, u.bytes)


def b64e(b: bytes) -> str:
    return base64.b64encode(b).decode()


def b64d(s: str) -> bytes:
    return base64.b64decode(s)


class SendError(Exception):
    """O gateway recusou o envio (ex.: Unavailable com nós do banco fora)."""


@dataclass
class Conversation:
    conv_id: str
    kind: str                       # direct | group
    peer_id: str | None = None      # conversas 1:1
    last_mid: str | None = None     # cursor local (maior mid recebido)
    seen: set = field(default_factory=set)
    group_key: tuple | None = None  # (versão, chave)


@dataclass
class Pending:
    conv_id: str
    payload: dict
    future: asyncio.Future


class AtlasClient:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        heartbeat: float = 2.0,
        heartbeat_timeout: float = 3.0,
        backoff_base: float = 0.1,
        backoff_cap: float = 2.0,
        auto_ack_interval: float | None = 2.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.ws_url = self.base_url.replace("http://", "ws://").replace("https://", "wss://") + "/ws"
        self.username = username
        self.password = password
        self.heartbeat = heartbeat
        self.heartbeat_timeout = heartbeat_timeout
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self.auto_ack_interval = auto_ack_interval

        self.user_id: str | None = None
        self.token: str | None = None
        self.sk = PrivateKey.generate()
        self.http: httpx.AsyncClient | None = None

        self.convs: dict[str, Conversation] = {}
        self.peer_keys: dict[str, PublicKey] = {}
        self._boxes: dict[str, Box] = {}
        self.pending: dict[str, Pending] = {}
        self._sync_waiters: dict[str, asyncio.Future] = {}

        self.ws = None
        self.connected = asyncio.Event()
        self._runner: asyncio.Task | None = None
        self._stopping = False

        # callbacks
        self.on_message: Callable[[str, str, str, bytes, str], Awaitable[None] | None] | None = None
        self.on_receipt: Callable[[dict], None] | None = None
        self.on_event: Callable[[str, dict], None] | None = None

        # métricas
        self.duplicate_pushes = 0
        self.reconnects = 0
        self.gateway: str | None = None

    # ------------------------------------------------------------------ REST
    async def setup(self) -> None:
        """Cadastra (se preciso), faz login e publica a chave pública."""
        self.http = httpx.AsyncClient(base_url=self.base_url, timeout=15)
        cred = {"username": self.username, "password": self.password}
        r = await self.http.post("/auth/register", json=cred)
        if r.status_code not in (201, 409):
            r.raise_for_status()
        r = await self.http.post("/auth/login", json=cred)
        r.raise_for_status()
        data = r.json()
        self.token, self.user_id = data["access_token"], data["user_id"]
        self.http.headers["Authorization"] = f"Bearer {self.token}"
        r = await self.http.put("/api/keys", json={"public_key": b64e(bytes(self.sk.public_key))})
        r.raise_for_status()

    async def user_id_of(self, username: str) -> str:
        r = await self.http.get(f"/auth/users/{username}")
        r.raise_for_status()
        return r.json()["user_id"]

    async def username_of(self, user_id: str) -> str:
        r = await self.http.get(f"/auth/user-ids/{user_id}")
        return r.json()["username"] if r.status_code == 200 else user_id[:8]

    async def peer_key(self, user_id: str) -> PublicKey:
        if user_id not in self.peer_keys:
            r = await self.http.get(f"/api/keys/{user_id}")
            r.raise_for_status()
            self.peer_keys[user_id] = PublicKey(b64d(r.json()["public_key"]))
        return self.peer_keys[user_id]

    async def open_direct(self, peer_id: str) -> str:
        r = await self.http.post("/api/conversations",
                                 json={"members": [self.user_id, peer_id], "kind": "direct"})
        r.raise_for_status()
        conv = r.json()["conversation_id"]
        self.convs.setdefault(conv, Conversation(conv, "direct", peer_id=peer_id))
        await self.peer_key(peer_id)
        return conv

    async def open_group(self, member_ids: list[str], title: str) -> str:
        """Cria o grupo, gera a chave simétrica e a cifra para cada membro."""
        members = sorted(set(member_ids) | {self.user_id})
        r = await self.http.post("/api/conversations",
                                 json={"members": members, "kind": "group", "title": title})
        r.raise_for_status()
        conv = r.json()["conversation_id"]
        key = nacl.utils.random(SecretBox.KEY_SIZE)
        enc = {m: b64e(bytes(Box(self.sk, await self.peer_key(m)).encrypt(key))) for m in members}
        r = await self.http.put(f"/api/conversations/{conv}/keys", json={"version": 1, "keys": enc})
        r.raise_for_status()
        self.convs[conv] = Conversation(conv, "group", group_key=(1, key))
        return conv

    async def join_group(self, conv: str) -> None:
        r = await self.http.get(f"/api/conversations/{conv}/keys/me")
        r.raise_for_status()
        d = r.json()
        key = Box(self.sk, await self.peer_key(d["issuer"])).decrypt(b64d(d["key"]))
        self.convs[conv] = Conversation(conv, "group", group_key=(d["version"], key))

    async def load_conversations(self) -> None:
        r = await self.http.get("/api/conversations")
        r.raise_for_status()
        for c in r.json():
            if c["conversation_id"] in self.convs:
                continue
            if c["kind"] == "direct":
                m = await self.http.get(f"/api/conversations/{c['conversation_id']}/members")
                peer = next(x for x in m.json() if x != self.user_id)
                self.convs[c["conversation_id"]] = Conversation(c["conversation_id"], "direct",
                                                                peer_id=peer)
                await self.peer_key(peer)
            else:
                await self.join_group(c["conversation_id"])

    # ------------------------------------------------------------ cripto
    def _box(self, peer_id: str) -> Box:
        """Chave compartilhada X25519 calculada uma vez por par e reutilizada."""
        box = self._boxes.get(peer_id)
        if box is None:
            box = self._boxes[peer_id] = Box(self.sk, self.peer_keys[peer_id])
        return box

    def encrypt(self, conv: str, plaintext: bytes) -> tuple[str, str, int]:
        c = self.convs[conv]
        if c.kind == "direct":
            enc = self._box(c.peer_id).encrypt(plaintext)
            return b64e(enc.ciphertext), b64e(enc.nonce), 0
        version, key = c.group_key
        enc = SecretBox(key).encrypt(plaintext)
        return b64e(enc.ciphertext), b64e(enc.nonce), version

    def decrypt(self, conv: str, ct: str, nonce: str) -> bytes:
        c = self.convs[conv]
        if c.kind == "direct":
            return self._box(c.peer_id).decrypt(b64d(ct), b64d(nonce))
        return SecretBox(c.group_key[1]).decrypt(b64d(ct), b64d(nonce))

    # -------------------------------------------------------- conexão
    def start(self) -> None:
        self._stopping = False
        self._runner = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._stopping = True
        if self.ws is not None:
            try:
                await self.ws.close()
            except Exception:  # noqa: BLE001
                pass
        if self._runner:
            self._runner.cancel()
            try:
                await self._runner
            except BaseException:  # noqa: BLE001
                pass
        self._runner = None
        self.connected.clear()

    async def close(self) -> None:
        await self.stop()
        if self.http:
            await self.http.aclose()

    def _emit(self, name: str, **data) -> None:
        if self.on_event:
            self.on_event(name, {"t": time.perf_counter(), **data})

    async def _run(self) -> None:
        attempt = 0
        while not self._stopping:
            try:
                async with ws_connect(
                    self.ws_url,
                    open_timeout=5,
                    ping_interval=self.heartbeat,
                    ping_timeout=self.heartbeat_timeout,
                    close_timeout=1,
                    max_size=8 * 1024 * 1024,
                ) as ws:
                    await ws.send(json.dumps({"type": "auth", "token": self.token}))
                    first = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                    if first.get("type") != "auth_ok":
                        raise ConnectionError(f"autenticação recusada: {first}")
                    self.ws, self.gateway = ws, first.get("gateway")
                    attempt = 0
                    reader = asyncio.create_task(self._read_loop(ws))
                    acker = asyncio.create_task(self._ack_loop()) if self.auto_ack_interval else None
                    # Algoritmo 3: sincroniza a partir do cursor e reenvia pendentes
                    for conv in list(self.convs):
                        try:
                            await self.sync(conv)
                        except SendError:
                            pass           # falha pontual; o próximo ack/sync recupera
                    for p in list(self.pending.values()):
                        await ws.send(json.dumps(p.payload))
                    self.connected.set()
                    self._emit("connected", gateway=self.gateway)
                    try:
                        await reader
                    finally:
                        if acker:
                            acker.cancel()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                pass
            if self.connected.is_set():
                self.reconnects += 1
                self._emit("disconnected", gateway=self.gateway)
            self.connected.clear()
            self.ws = None
            for f in self._sync_waiters.values():
                if not f.done():
                    f.set_exception(ConnectionError("conexão perdida"))
            self._sync_waiters.clear()
            if self._stopping:
                break
            # espera exponencial com full jitter
            await asyncio.sleep(random.uniform(0, min(self.backoff_cap,
                                                      self.backoff_base * 2 ** attempt)))
            attempt += 1

    async def _read_loop(self, ws) -> None:
        try:
            async for raw in ws:
                m = json.loads(raw)
                t = m.get("type")
                if t == "sent":
                    p = self.pending.pop(m["cid"], None)
                    if p and not p.future.done():
                        p.future.set_result(m["mid"])
                elif t == "error" and m.get("cid"):
                    p = self.pending.pop(m["cid"], None)
                    if p and not p.future.done():
                        p.future.set_exception(SendError(m.get("reason")))
                elif t == "msg":
                    await self._deliver(m["conv"], m["mid"], m["from"], m["ct"], m["nonce"], "push")
                elif t == "sync_result" or (t == "error" and m.get("rid")):
                    f = self._sync_waiters.pop(m.get("rid"), None)
                    if f and not f.done():
                        f.set_result(m)
                elif t == "receipt" and self.on_receipt:
                    self.on_receipt(m)
        except ConnectionClosed:
            pass

    async def _deliver(self, conv: str, mid: str, sender: str, ct: str, nonce: str, via: str):
        c = self.convs.get(conv)
        if c is None:
            return
        if mid in c.seen:
            if via == "push":
                self.duplicate_pushes += 1
            return
        c.seen.add(mid)
        if c.last_mid is None or mid_key(mid) > mid_key(c.last_mid):
            c.last_mid = mid
        try:
            plaintext = self.decrypt(conv, ct, nonce)
        except Exception:  # noqa: BLE001
            plaintext = b""
        if self.on_message:
            r = self.on_message(conv, mid, sender, plaintext, via)
            if asyncio.iscoroutine(r):
                await r

    async def _ack_loop(self) -> None:
        acked: dict[str, str] = {}
        while True:
            await asyncio.sleep(self.auto_ack_interval)
            for conv, c in list(self.convs.items()):
                if c.last_mid and acked.get(conv) != c.last_mid:
                    acked[conv] = c.last_mid
                    await self._send_raw({"type": "ack", "conv": conv, "mid": c.last_mid,
                                          "kind": "delivered", "to": c.peer_id})

    async def _send_raw(self, obj: dict) -> bool:
        ws = self.ws
        if ws is None:
            return False
        try:
            await ws.send(json.dumps(obj))
            return True
        except Exception:  # noqa: BLE001
            return False

    # -------------------------------------------------------- operações
    async def send(self, conv: str, plaintext: bytes, timeout: float = 10.0) -> str:
        """Envia e espera a confirmação "sent" (gravado em quórum). Devolve o mid."""
        ct, nonce, kv = self.encrypt(conv, plaintext)
        cid = str(uuid.uuid4())
        payload = {"type": "send", "conv": conv, "cid": cid, "ct": ct, "nonce": nonce, "kv": kv}
        fut = asyncio.get_running_loop().create_future()
        self.pending[cid] = Pending(conv, payload, fut)
        await self._send_raw(payload)          # se desconectado, vai na reconexão
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self.pending.pop(cid, None)

    async def sync(self, conv: str, after: str | None = None, *, use_cursor: bool = True,
                   limit: int = 200, deliver: bool = True) -> list[dict]:
        """Busca mensagens posteriores ao cursor. Com use_cursor=False e
        after=None, lê o histórico recente inteiro (auditoria)."""
        cursor = self.convs[conv].last_mid if (use_cursor and after is None) else after
        got: list[dict] = []
        while True:
            rid = str(uuid.uuid4())
            fut = asyncio.get_running_loop().create_future()
            self._sync_waiters[rid] = fut
            if not await self._send_raw({"type": "sync", "rid": rid, "conv": conv,
                                         "after": cursor, "limit": limit}):
                self._sync_waiters.pop(rid, None)
                raise ConnectionError("desconectado")
            res = await asyncio.wait_for(fut, 15)
            if res.get("type") != "sync_result":
                raise SendError(res.get("reason"))
            msgs = res["messages"]
            got.extend(msgs)
            if deliver:
                for m in msgs:
                    await self._deliver(conv, m["mid"], m["from"], m["ct"], m["nonce"], "sync")
            if not res["more"] or not msgs:
                return got
            cursor = msgs[-1]["mid"]

    async def server_now(self) -> str:
        """timeuuid do relógio do gateway; serve de marcador de cursor."""
        r = await self.http.get("/api/now")
        r.raise_for_status()
        return r.json()["mid"]

    async def mark_read(self, conv: str) -> None:
        c = self.convs[conv]
        if c.last_mid:
            await self._send_raw({"type": "ack", "conv": conv, "mid": c.last_mid,
                                  "kind": "read", "to": c.peer_id})
