"""Gateway de chat do ATLAS Mensagens.

Réplica sem estado: guarda em memória apenas as conexões WebSocket abertas e
um cache descartável de membros. Tudo o que precisa sobreviver a uma queda
fica no Cassandra.

Protocolo WebSocket (JSON):
  cliente -> gateway
    {"type": "auth", "token": ...}                         primeira mensagem
    {"type": "send", "conv", "cid", "ct", "nonce", "kv"}   envio
    {"type": "sync", "rid", "conv", "after", "limit"}      sincronização por cursor
    {"type": "ack", "conv", "mid", "kind", "to"}           confirmação (delivered/read)
    {"type": "ping"}
  gateway -> cliente
    {"type": "auth_ok", "user", "gateway"}
    {"type": "sent", "cid", "mid"}                         mensagem persistida em quórum
    {"type": "error", "cid", "reason"}
    {"type": "msg", "conv", "mid", "from", "ct", "nonce", "kv"}
    {"type": "sync_result", "rid", "conv", "messages", "more"}
    {"type": "receipt", "conv", "mid", "by", "kind"}
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import socket
import time
import uuid
from contextlib import asynccontextmanager

import httpx
import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from .bus import Bus
from .store import (
    CassandraStore,
    MemoryStore,
    bucket_of,
    buckets_from,
    current_bucket,
    new_timeuuid,
    previous_bucket,
)

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("gateway")

GATEWAY_ID = os.getenv("GATEWAY_ID") or socket.gethostname()
STORE_KIND = os.getenv("STORE", "cassandra")
CONSISTENCY = os.getenv("CONSISTENCY", "QUORUM").upper()
NATS_URLS = os.getenv("NATS_URL", "nats://localhost:4222").split(",")
JWKS_URL = os.getenv("JWKS_URL", "http://localhost:8000/auth/jwks")
PRESENCE_REPLICAS = int(os.getenv("PRESENCE_REPLICAS", "1"))
PRESENCE_TTL = float(os.getenv("PRESENCE_TTL", "30"))
MEMBERS_CACHE_TTL = float(os.getenv("MEMBERS_CACHE_TTL", "30"))
DIRECT_NS = uuid.UUID("6f1c7a3e-2b5d-4c8e-9a10-a71a5c0de001")

if STORE_KIND == "memory":
    store = MemoryStore()
else:
    store = CassandraStore(
        os.getenv("CASSANDRA_HOSTS", "localhost").split(","),
        os.getenv("CASSANDRA_KEYSPACE", "atlas_chat"),
        CONSISTENCY,
    )
bus = Bus(NATS_URLS, GATEWAY_ID, PRESENCE_REPLICAS, PRESENCE_TTL)

_jwks: dict[str, object] = {}
_members_cache: dict[uuid.UUID, tuple[float, set[uuid.UUID]]] = {}
stats = {"connections": 0, "sent": 0, "errors": 0, "duplicates": 0}


# ---------------------------------------------------------------------------
# Autenticação (validação local do JWT com a chave pública do ATLAS)
# ---------------------------------------------------------------------------
async def load_jwks(attempts: int = 60) -> None:
    async with httpx.AsyncClient(timeout=5) as client:
        for i in range(attempts):
            try:
                r = await client.get(JWKS_URL)
                r.raise_for_status()
                for k in r.json()["keys"]:
                    _jwks[k["kid"]] = jwt.PyJWK(k).key
                log.info("chaves públicas carregadas: %s", list(_jwks))
                return
            except Exception as e:  # noqa: BLE001
                log.warning("JWKS indisponível (%s), tentativa %d", e, i + 1)
                await asyncio.sleep(2)
    raise RuntimeError("não foi possível obter o JWKS")


def verify_token(token: str) -> uuid.UUID:
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        key = _jwks[kid]
        claims = jwt.decode(token, key, algorithms=["RS256"])
        return uuid.UUID(claims["sub"])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(401, f"token inválido: {e}") from e


def current_user(authorization: str = Header(...)) -> uuid.UUID:
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "cabeçalho Authorization ausente")
    return verify_token(authorization.split(" ", 1)[1])


# ---------------------------------------------------------------------------
# Ciclo de vida
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(_app: FastAPI):
    await asyncio.gather(store.connect(), bus.connect(), load_jwks())
    log.info("gateway %s pronto (store=%s, consistência=%s)",
             GATEWAY_ID, STORE_KIND, store.consistency_name)
    yield


app = FastAPI(title="ATLAS gateway", lifespan=lifespan)


async def members_of(conv: uuid.UUID) -> set[uuid.UUID]:
    """Cache descartável: perdê-lo numa queda não perde dados."""
    hit = _members_cache.get(conv)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    members = await store.get_members(conv)
    _members_cache[conv] = (time.monotonic() + MEMBERS_CACHE_TTL, members)
    return members


def b64e(b: bytes | None) -> str | None:
    return None if b is None else base64.b64encode(b).decode()


def b64d(s: str | None) -> bytes | None:
    return None if s is None else base64.b64decode(s)


# ---------------------------------------------------------------------------
# REST
# ---------------------------------------------------------------------------
@app.get("/api/health")
async def health():
    return {"status": "ok", "gateway": GATEWAY_ID, "consistency": store.consistency_name,
            "store": STORE_KIND}


@app.get("/api/now")
async def now():
    """timeuuid gerado pelo relógio do gateway (marcador de cursor)."""
    return {"mid": str(new_timeuuid())}


@app.get("/api/stats")
async def get_stats():
    return {"gateway": GATEWAY_ID, **stats}


class PublicKeyIn(BaseModel):
    public_key: str


@app.put("/api/keys")
async def put_key(body: PublicKeyIn, user: uuid.UUID = Depends(current_user)):
    await store.put_public_key(user, b64d(body.public_key))
    return {"ok": True}


@app.get("/api/keys/{user_id}")
async def get_key(user_id: uuid.UUID, _user: uuid.UUID = Depends(current_user)):
    k = await store.get_public_key(user_id)
    if k is None:
        raise HTTPException(404, "chave não encontrada")
    return {"user_id": str(user_id), "public_key": b64e(k)}


class ConversationIn(BaseModel):
    members: list[uuid.UUID]
    kind: str = "direct"           # direct | group | nucleo
    title: str | None = None
    action_id: uuid.UUID | None = None


@app.post("/api/conversations", status_code=201)
async def create_conversation(body: ConversationIn, user: uuid.UUID = Depends(current_user)):
    members = set(body.members) | {user}
    if body.kind == "direct":
        if len(members) != 2:
            raise HTTPException(400, "conversa direta precisa de exatamente 2 membros")
        conv = uuid.uuid5(DIRECT_NS, ":".join(sorted(str(m) for m in members)))
    else:
        conv = uuid.uuid4()
    await store.add_conversation(conv, body.kind, body.title, members, body.action_id)
    _members_cache[conv] = (time.monotonic() + MEMBERS_CACHE_TTL, members)
    return {"conversation_id": str(conv), "members": [str(m) for m in members]}


@app.get("/api/conversations")
async def list_conversations(user: uuid.UUID = Depends(current_user)):
    rows = await store.list_conversations(user)
    return [
        {"conversation_id": str(r["conversation_id"]), "kind": r["kind"], "title": r["title"],
         "action_id": str(r["action_id"]) if r.get("action_id") else None}
        for r in rows
    ]


@app.get("/api/conversations/{conv}/members")
async def get_members(conv: uuid.UUID, user: uuid.UUID = Depends(current_user)):
    members = await members_of(conv)
    if user not in members:
        raise HTTPException(403, "não é membro")
    return [str(m) for m in members]


class GroupKeysIn(BaseModel):
    version: int
    keys: dict[uuid.UUID, str]     # membro -> chave do grupo cifrada para ele


@app.put("/api/conversations/{conv}/keys")
async def put_group_keys(conv: uuid.UUID, body: GroupKeysIn,
                         user: uuid.UUID = Depends(current_user)):
    if user not in await members_of(conv):
        raise HTTPException(403, "não é membro")
    await store.put_group_keys(conv, body.version, user,
                               {m: b64d(k) for m, k in body.keys.items()})
    return {"ok": True}


@app.get("/api/conversations/{conv}/keys/me")
async def get_my_group_key(conv: uuid.UUID, user: uuid.UUID = Depends(current_user)):
    r = await store.get_group_key(conv, user)
    if r is None:
        raise HTTPException(404, "sem chave para este membro")
    version, issuer, key = r
    return {"version": version, "issuer": str(issuer), "key": b64e(key)}


@app.get("/api/presence/{user_id}")
async def presence(user_id: uuid.UUID, _user: uuid.UUID = Depends(current_user)):
    return {"user_id": str(user_id), "online": await bus.is_online(str(user_id))}


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    try:
        first = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=10))
        user = verify_token(first["token"])
    except Exception:  # noqa: BLE001
        await ws.close(code=4401)
        return

    send_lock = asyncio.Lock()

    async def push(obj_or_text) -> None:
        text = obj_or_text if isinstance(obj_or_text, str) else json.dumps(obj_or_text)
        async with send_lock:
            await ws.send_text(text)

    async def on_bus(msg) -> None:
        try:
            await push(msg.data.decode())
        except Exception:  # noqa: BLE001
            pass

    # Algoritmo 2: assina user.<id> para receber o que qualquer gateway publicar
    sub = await bus.subscribe(f"user.{user}", on_bus)
    stats["connections"] += 1

    async def presence_loop():
        while True:
            await bus.set_online(str(user))
            await asyncio.sleep(PRESENCE_TTL / 3)

    presence_task = asyncio.create_task(presence_loop())
    await push({"type": "auth_ok", "user": str(user), "gateway": GATEWAY_ID})

    try:
        while True:
            req = json.loads(await ws.receive_text())
            kind = req.get("type")
            if kind == "send":
                await handle_send(user, req, push)
            elif kind == "sync":
                await push(await handle_sync(user, req))
            elif kind == "ack":
                await handle_ack(user, req)
            elif kind == "ping":
                await push({"type": "pong"})
            else:
                await push({"type": "error", "reason": "tipo desconhecido"})
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        log.warning("conexão encerrada com erro: %s", e)
    finally:
        presence_task.cancel()
        stats["connections"] -= 1
        try:
            await sub.unsubscribe()
        except Exception:  # noqa: BLE001
            pass
        await bus.set_offline(str(user))


async def handle_send(user: uuid.UUID, req: dict, push) -> None:
    """Algoritmo 1: gravar antes de entregar, com reenvio idempotente."""
    cid_raw = req.get("cid")
    try:
        conv = uuid.UUID(req["conv"])
        cid = uuid.UUID(cid_raw)
        members = await members_of(conv)
        if user not in members:
            await push({"type": "error", "cid": cid_raw, "reason": "não autorizado"})
            return
        mid = new_timeuuid()
        applied, existing = await store.dedup_insert(user, cid, mid)   # LWT (Paxos)
        if not applied:
            mid = existing                                              # reenvio
            stats["duplicates"] += 1
        ct, nonce, kv = b64d(req["ct"]), b64d(req["nonce"]), int(req.get("kv", 0))
        await store.write_message(conv, bucket_of(mid), mid, user, cid, ct, nonce, kv)  # QUORUM
    except Exception as e:  # noqa: BLE001
        stats["errors"] += 1
        await push({"type": "error", "cid": cid_raw, "reason": type(e).__name__})
        return

    stats["sent"] += 1
    await push({"type": "sent", "cid": cid_raw, "mid": str(mid)})      # remetente vê "enviado"
    payload = json.dumps({
        "type": "msg", "conv": str(conv), "mid": str(mid), "from": str(user),
        "ct": req["ct"], "nonce": req["nonce"], "kv": kv,
    }).encode()
    for v in members:
        if v != user:
            await bus.publish(f"user.{v}", payload)


async def handle_sync(user: uuid.UUID, req: dict) -> dict:
    """Algoritmo 3 (lado do servidor): mensagens com message_id > cursor."""
    rid = req.get("rid")
    try:
        conv = uuid.UUID(req["conv"])
        if user not in await members_of(conv):
            return {"type": "error", "rid": rid, "reason": "não autorizado"}
        after = uuid.UUID(req["after"]) if req.get("after") else None
        limit = max(1, min(int(req.get("limit", 200)), 500))
        now_b = current_bucket()
        start = bucket_of(after) if after else previous_bucket(now_b)
        out: list[dict] = []
        for b in buckets_from(start, now_b):
            rows = await store.fetch_messages(
                conv, b, after if (after and b == bucket_of(after)) else None, limit - len(out)
            )
            out.extend(rows)
            if len(out) >= limit:
                break
    except Exception as e:  # noqa: BLE001
        return {"type": "error", "rid": rid, "reason": type(e).__name__}
    return {
        "type": "sync_result", "rid": rid, "conv": str(conv), "more": len(out) >= limit,
        "messages": [
            {"mid": str(r["message_id"]), "from": str(r["sender_id"]),
             "ct": b64e(r["ciphertext"]), "nonce": b64e(r["nonce"]), "kv": r["key_version"]}
            for r in out
        ],
    }


async def handle_ack(user: uuid.UUID, req: dict) -> None:
    """Avança o cursor de entrega/leitura e avisa o remetente."""
    try:
        conv = uuid.UUID(req["conv"])
        mid = uuid.UUID(req["mid"])
        kind = "read" if req.get("kind") == "read" else "delivered"
        if user not in await members_of(conv):
            return
        await store.update_receipt(conv, user, kind, mid)
        to = req.get("to")
        if to and to != str(user):
            await bus.publish(f"user.{to}", json.dumps({
                "type": "receipt", "conv": str(conv), "mid": str(mid),
                "by": str(user), "kind": kind,
            }).encode())
    except Exception:  # noqa: BLE001
        stats["errors"] += 1
