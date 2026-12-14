"""Conexão do gateway com o cluster NATS.

- Pub/sub (núcleo do NATS): roteamento de mensagens entre gateways pelo
  assunto user.<id>.
- JetStream Key-Value: presença dos usuários, com expiração (TTL).
"""
from __future__ import annotations

import asyncio
import logging

import nats
from nats.js.api import KeyValueConfig

log = logging.getLogger("gateway.bus")


class Bus:
    def __init__(self, urls: list[str], name: str, presence_replicas: int, presence_ttl: float):
        self.urls = urls
        self.name = name
        self.presence_replicas = presence_replicas
        self.presence_ttl = presence_ttl
        self.nc = None
        self.kv = None

    async def connect(self, attempts: int = 60) -> None:
        for i in range(attempts):
            try:
                self.nc = await nats.connect(
                    servers=self.urls,
                    name=self.name,
                    max_reconnect_attempts=-1,
                    reconnect_time_wait=1,
                    connect_timeout=3,
                )
                log.info("conectado ao NATS")
                break
            except Exception as e:  # noqa: BLE001
                log.warning("NATS indisponível (%s), tentativa %d", e, i + 1)
                await asyncio.sleep(2)
        else:
            raise RuntimeError("não foi possível conectar ao NATS")
        asyncio.create_task(self._setup_presence())

    async def _setup_presence(self) -> None:
        """Presença não é crítica: se o JetStream ainda não estiver pronto,
        tenta de novo em segundo plano sem bloquear o gateway."""
        js = self.nc.jetstream()
        for _ in range(60):
            try:
                try:
                    self.kv = await js.key_value("presence")
                except Exception:  # noqa: BLE001
                    self.kv = await js.create_key_value(
                        KeyValueConfig(
                            bucket="presence",
                            history=1,
                            ttl=self.presence_ttl,
                            replicas=self.presence_replicas,
                        )
                    )
                log.info("presença (JetStream KV) pronta")
                return
            except Exception as e:  # noqa: BLE001
                log.warning("JetStream ainda indisponível (%s)", e)
                await asyncio.sleep(3)

    async def publish(self, subject: str, data: bytes) -> None:
        await self.nc.publish(subject, data)

    async def subscribe(self, subject: str, cb):
        return await self.nc.subscribe(subject, cb=cb)

    async def set_online(self, user: str) -> None:
        if self.kv is None:
            return
        try:
            await self.kv.put(user, self.name.encode())
        except Exception:  # noqa: BLE001
            pass

    async def set_offline(self, user: str) -> None:
        if self.kv is None:
            return
        try:
            await self.kv.delete(user)
        except Exception:  # noqa: BLE001
            pass

    async def is_online(self, user: str) -> bool:
        if self.kv is None:
            return False
        try:
            e = await self.kv.get(user)
            return e is not None and e.value is not None and len(e.value) > 0
        except Exception:  # noqa: BLE001
            return False
