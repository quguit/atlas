"""Gerador de carga do ATLAS Mensagens.

Simula usuários em pares (conversas 1:1 cifradas) conectados por WebSocket.
Remetente e destinatário vivem no mesmo processo, então a latência de ponta a
ponta é medida com um único relógio (time.perf_counter_ns), sem erro de
sincronização entre máquinas.

Cada execução grava, em CSV:
  sends   - cada envio: instante, status (ok/error/timeout), latência até o "sent"
  recvs   - cada recebimento: via push ou sincronização, latência de ponta a ponta
  events  - desconexões e reconexões de cada cliente
e um JSON de auditoria que compara o que foi confirmado com o que está gravado.
"""
from __future__ import annotations

import asyncio
import csv
import json
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "prototipo" / "cliente"))
from atlas_client import AtlasClient, SendError  # noqa: E402

PASSWORD = "atlas-carga-123"


@dataclass
class RunConfig:
    label: str
    rep: int
    n_users: int
    warmup: float
    duration: float
    rate: float = 1.0                 # mensagens/s por usuário (laço aberto)
    closed_loop: bool = False         # envia a próxima assim que a anterior é confirmada
    fault_at: float | None = None     # segundos após o início
    fault: Callable[[], Awaitable[None]] | None = None
    send_timeout: float = 10.0
    drain: float = 3.0


class UserPool:
    """Usuários de carga criados uma vez e reutilizados entre execuções."""

    def __init__(self, base_url: str, n: int, prefix: str = "carga"):
        self.base_url = base_url
        self.n = n if n % 2 == 0 else n + 1
        self.prefix = prefix
        self.clients: list[AtlasClient] = []
        self.conv_of: list[str] = []

    async def setup(self) -> None:
        sem = asyncio.Semaphore(20)

        async def mk(i: int) -> AtlasClient:
            async with sem:
                c = AtlasClient(self.base_url, f"{self.prefix}{i:04d}", PASSWORD,
                                auto_ack_interval=2.0)
                await c.setup()
                return c

        self.clients = list(await asyncio.gather(*[mk(i) for i in range(self.n)]))
        self.conv_of = [""] * self.n
        for i in range(0, self.n, 2):
            a, b = self.clients[i], self.clients[i + 1]
            conv = await a.open_direct(b.user_id)
            await b.open_direct(a.user_id)
            self.conv_of[i] = self.conv_of[i + 1] = conv

    async def close(self) -> None:
        await asyncio.gather(*[c.close() for c in self.clients], return_exceptions=True)


async def run(pool: UserPool, cfg: RunConfig, out_dir: Path) -> dict:
    n = min(cfg.n_users, pool.n)
    n -= n % 2
    clients = pool.clients[:n]
    convs = pool.conv_of[:n]
    out_dir.mkdir(parents=True, exist_ok=True)

    sends: list[list] = []
    recvs: list[list] = []
    events: list[list] = []
    t0 = time.perf_counter()

    # --- prepara o estado de cada cliente para esta execução -------------
    marker = await clients[0].server_now()      # cursor inicial = "agora" no gateway
    for i, c in enumerate(clients):
        conv = c.convs[convs[i]]
        conv.last_mid = marker
        conv.seen.clear()
        c.pending.clear()
        c.duplicate_pushes = 0
        c.reconnects = 0

        def on_message(cv, mid, sender, plaintext, via, i=i):
            try:
                d = json.loads(plaintext)
            except Exception:  # noqa: BLE001
                return
            now = time.perf_counter_ns()
            recvs.append([round(time.perf_counter() - t0, 4), i, d["u"], d["s"], mid, via,
                          round((now - d["t"]) / 1e6, 3)])

        def on_event(name, data, i=i):
            events.append([round(data["t"] - t0, 4), i, name, data.get("gateway")])

        c.on_message, c.on_event = on_message, on_event

    for c in clients:
        c.start()
    await asyncio.wait_for(asyncio.gather(*[c.connected.wait() for c in clients]), timeout=60)

    t0 = time.perf_counter()
    events.clear()
    stop = asyncio.Event()
    inflight: set[asyncio.Task] = set()

    async def one_send(i: int, seq: int) -> None:
        c = clients[i]
        body = json.dumps({"u": i, "s": seq, "t": time.perf_counter_ns()}).encode()
        ts = time.perf_counter()
        status, reason, mid = "ok", "", ""
        try:
            mid = await c.send(convs[i], body, timeout=cfg.send_timeout)
        except asyncio.TimeoutError:
            status = "timeout"
        except SendError as e:
            status, reason = "error", str(e)
        except Exception as e:  # noqa: BLE001
            status, reason = "error", type(e).__name__
        sends.append([round(ts - t0, 4), i, seq, status, reason,
                      round((time.perf_counter() - ts) * 1000, 3), mid])

    async def sender(i: int) -> None:
        seq = 0
        if cfg.closed_loop:
            while not stop.is_set():
                seq += 1
                await one_send(i, seq)
            return
        interval = 1.0 / cfg.rate
        start = time.perf_counter() + random.uniform(0, interval)
        while not stop.is_set():
            delay = start + seq * interval - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
            if stop.is_set():
                break
            seq += 1
            task = asyncio.create_task(one_send(i, seq))
            inflight.add(task)
            task.add_done_callback(inflight.discard)

    async def fault_runner() -> None:
        if cfg.fault and cfg.fault_at is not None:
            await asyncio.sleep(cfg.fault_at)
            events.append([round(time.perf_counter() - t0, 4), -1, "fault", ""])
            await cfg.fault()

    senders = [asyncio.create_task(sender(i)) for i in range(n)]
    fault_task = asyncio.create_task(fault_runner())
    await asyncio.sleep(cfg.warmup + cfg.duration)
    stop.set()
    await asyncio.gather(*senders, return_exceptions=True)
    if inflight:
        await asyncio.wait(list(inflight), timeout=cfg.send_timeout + 2)
    await asyncio.sleep(cfg.drain)
    fault_task.cancel()

    # --- recuperação pelo cursor e auditoria ------------------------------
    async def catch_up(i: int, c: AtlasClient) -> None:
        try:
            await asyncio.wait_for(c.connected.wait(), timeout=20)
            await c.sync(convs[i])                        # catch-up pelo cursor
        except Exception:  # noqa: BLE001
            pass

    await asyncio.gather(*[catch_up(i, c) for i, c in enumerate(clients)])

    stored: dict[tuple[int, int], set[str]] = {}
    audit_ok = True
    for i in range(0, n, 2):                              # um leitor por conversa
        c = clients[i]
        try:
            msgs = await c.sync(convs[i], after=marker, use_cursor=False, deliver=False,
                                limit=500)
        except Exception:  # noqa: BLE001
            audit_ok = False
            continue
        for m in msgs:
            try:
                d = json.loads(c.decrypt(convs[i], m["ct"], m["nonce"]))
                stored.setdefault((d["u"], d["s"]), set()).add(m["mid"])
            except Exception:  # noqa: BLE001
                pass

    dup_pushes = sum(c.duplicate_pushes for c in clients)
    await asyncio.gather(*[c.stop() for c in clients], return_exceptions=True)

    acked = {(r[1], r[2]): r[6] for r in sends if r[3] == "ok"}
    received = {(r[2], r[3]) for r in recvs}
    audit = {
        "label": cfg.label, "rep": cfg.rep, "n_users": n, "audit_complete": audit_ok,
        "acked": len(acked),
        "lost_durable": sum(1 for k in acked if k not in stored),
        "not_delivered": sum(1 for k in acked if k not in received),
        "duplicate_pushes": dup_pushes,
        "duplicate_stored": sum(1 for v in stored.values() if len(v) > 1),
        "config": {"warmup": cfg.warmup, "duration": cfg.duration, "rate": cfg.rate,
                   "closed_loop": cfg.closed_loop, "fault_at": cfg.fault_at},
    }

    stem = f"{cfg.label}_r{cfg.rep}"
    _write_csv(out_dir / f"{stem}_sends.csv",
               ["t", "sender", "seq", "status", "reason", "ack_ms", "mid"], sends)
    _write_csv(out_dir / f"{stem}_recvs.csv",
               ["t", "receiver", "sender", "seq", "mid", "via", "e2e_ms"], recvs)
    _write_csv(out_dir / f"{stem}_events.csv", ["t", "client", "event", "gateway"], events)
    (out_dir / f"{stem}_audit.json").write_text(json.dumps(audit, indent=2))
    return audit


def _write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
