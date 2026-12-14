"""Chat de terminal do ATLAS Mensagens (para a demonstração).

Exemplos:
    python chat_cli.py --user alice --password 123 --to bob
    python chat_cli.py --user bob   --password 123 --to alice
    python chat_cli.py --user alice --password 123 --group bob,carol --title "NOFIM"

Comandos dentro do chat:
    /lida    marca as mensagens como lidas
    /sair    encerra
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid

from atlas_client import AtlasClient

_UUID_EPOCH = 0x01B21DD213814000


def hhmmss(mid: str) -> str:
    import datetime as dt
    ts = (uuid.UUID(mid).time - _UUID_EPOCH) / 1e7
    return dt.datetime.fromtimestamp(ts).strftime("%H:%M:%S")


async def ainput(prompt: str = "") -> str:
    return await asyncio.get_running_loop().run_in_executor(None, lambda: input(prompt))


async def main() -> None:
    ap = argparse.ArgumentParser(description="Chat de terminal do ATLAS Mensagens")
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--to", help="usuário da conversa 1:1")
    g.add_argument("--group", help="membros do grupo, separados por vírgula")
    g.add_argument("--join", help="id de um grupo já criado por outra pessoa")
    ap.add_argument("--title", default="Grupo")
    args = ap.parse_args()

    c = AtlasClient(args.url, args.user, args.password)
    await c.setup()
    names: dict[str, str] = {c.user_id: args.user}

    if args.to:
        peer = await c.user_id_of(args.to)
        names[peer] = args.to
        conv = await c.open_direct(peer)
        print(f"Conversa com {args.to} (cifrada de ponta a ponta)")
    elif args.group:
        ids = [await c.user_id_of(u.strip()) for u in args.group.split(",")]
        conv = await c.open_group(ids, args.title)
        print(f"Grupo '{args.title}' criado. Os outros entram com: --join {conv}")
    else:
        conv = args.join
        await c.join_group(conv)
        print(f"Entrou no grupo {conv}")

    async def on_message(cv, mid, sender, plaintext, via):
        if cv != conv or sender == c.user_id:
            return
        if sender not in names:
            names[sender] = await c.username_of(sender)
        tag = "" if via == "push" else " (sincronizada)"
        print(f"\r[{hhmmss(mid)}] {names[sender]}: {plaintext.decode(errors='replace')}{tag}\n> ",
              end="", flush=True)

    def on_receipt(r):
        label = "entregue" if r["kind"] == "delivered" else "lida"
        print(f"\r   ✓✓ {label} até {hhmmss(r['mid'])}\n> ", end="", flush=True)

    def on_event(name, data):
        if name == "connected":
            print(f"\r[conectado ao {data.get('gateway')}]\n> ", end="", flush=True)
        elif name == "disconnected":
            print("\r[conexão perdida, reconectando...]\n> ", end="", flush=True)

    c.on_message, c.on_receipt, c.on_event = on_message, on_receipt, on_event
    c.start()
    await c.connected.wait()

    try:
        while True:
            line = (await ainput("> ")).strip()
            if not line:
                continue
            if line == "/sair":
                break
            if line == "/lida":
                await c.mark_read(conv)
                continue
            try:
                mid = await c.send(conv, line.encode(), timeout=15)
                print(f"   ✓ enviado {hhmmss(mid)}")
            except Exception as e:  # noqa: BLE001
                print(f"   ✗ falhou ({type(e).__name__}: {e}); tente de novo")
    finally:
        await c.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
