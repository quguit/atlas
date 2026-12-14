"""Camada de armazenamento do gateway.

CassandraStore é a implementação real (cluster de 3 nós, nível de consistência
configurável). MemoryStore reproduz a mesma interface em memória e serve só
para testes locais sem Cassandra.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import uuid
from typing import Any

log = logging.getLogger("gateway.store")

_UUID_EPOCH = 0x01B21DD213814000  # 1582-10-15 em intervalos de 100 ns


def new_timeuuid() -> uuid.UUID:
    """UUID versão 1 (timeuuid): ordenado pelo relógio do gateway."""
    return uuid.uuid1()


def timeuuid_seconds(u: uuid.UUID) -> float:
    return (u.time - _UUID_EPOCH) / 1e7


def bucket_of(u: uuid.UUID) -> int:
    d = dt.datetime.fromtimestamp(timeuuid_seconds(u), tz=dt.timezone.utc)
    return d.year * 100 + d.month


def buckets_from(start: int, end: int) -> list[int]:
    """Meses AAAAMM de start até end, inclusive."""
    out, y, m = [], start // 100, start % 100
    while y * 100 + m <= end:
        out.append(y * 100 + m)
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def current_bucket() -> int:
    now = dt.datetime.now(dt.timezone.utc)
    return now.year * 100 + now.month


def previous_bucket(b: int) -> int:
    y, m = b // 100, b % 100
    return (y - 1) * 100 + 12 if m == 1 else y * 100 + m - 1


def _tu_key(u: uuid.UUID):
    return (u.time, u.bytes)


# ===========================================================================
# Cassandra
# ===========================================================================
class CassandraStore:
    def __init__(self, hosts: list[str], keyspace: str, consistency: str):
        self.hosts = hosts
        self.keyspace = keyspace
        self.consistency_name = consistency.upper()
        self.session = None
        self.ps: dict[str, Any] = {}

    async def connect(self, attempts: int = 60) -> None:
        for i in range(attempts):
            try:
                await asyncio.to_thread(self._connect_sync)
                log.info("conectado ao Cassandra (consistência %s)", self.consistency_name)
                return
            except Exception as e:  # noqa: BLE001
                log.warning("Cassandra indisponível (%s), tentativa %d", e, i + 1)
                await asyncio.sleep(3)
        raise RuntimeError("não foi possível conectar ao Cassandra")

    def _connect_sync(self) -> None:
        from cassandra import ConsistencyLevel
        from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile
        from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy
        from cassandra.query import dict_factory

        levels = {
            "ONE": ConsistencyLevel.ONE,
            "QUORUM": ConsistencyLevel.QUORUM,
            "ALL": ConsistencyLevel.ALL,
        }
        profile = ExecutionProfile(
            load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy()),
            consistency_level=levels[self.consistency_name],
            serial_consistency_level=ConsistencyLevel.SERIAL,
            request_timeout=5.0,
            row_factory=dict_factory,
        )
        cluster = Cluster(self.hosts, execution_profiles={EXEC_PROFILE_DEFAULT: profile})
        self.session = cluster.connect(self.keyspace)
        p = self.session.prepare
        self.ps = {
            "dedup": p(
                "INSERT INTO message_dedup (sender_id, client_msg_id, message_id) "
                "VALUES (?, ?, ?) IF NOT EXISTS"
            ),
            "write_msg": p(
                "INSERT INTO messages_by_conversation (conversation_id, bucket, message_id, "
                "sender_id, client_msg_id, ciphertext, nonce, key_version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            ),
            "fetch_after": p(
                "SELECT message_id, sender_id, ciphertext, nonce, key_version "
                "FROM messages_by_conversation WHERE conversation_id = ? AND bucket = ? "
                "AND message_id > ? ORDER BY message_id ASC LIMIT ?"
            ),
            "fetch_all": p(
                "SELECT message_id, sender_id, ciphertext, nonce, key_version "
                "FROM messages_by_conversation WHERE conversation_id = ? AND bucket = ? "
                "ORDER BY message_id ASC LIMIT ?"
            ),
            "members": p(
                "SELECT user_id FROM members_by_conversation WHERE conversation_id = ?"
            ),
            "add_member": p(
                "INSERT INTO members_by_conversation (conversation_id, user_id) VALUES (?, ?)"
            ),
            "add_conv": p(
                "INSERT INTO conversations_by_user (user_id, conversation_id, kind, title, action_id) "
                "VALUES (?, ?, ?, ?, ?)"
            ),
            "list_conv": p(
                "SELECT conversation_id, kind, title, action_id FROM conversations_by_user "
                "WHERE user_id = ?"
            ),
            "receipt_delivered": p(
                "UPDATE receipts_by_conversation SET last_delivered = ? "
                "WHERE conversation_id = ? AND user_id = ?"
            ),
            "receipt_read": p(
                "UPDATE receipts_by_conversation SET last_read = ? "
                "WHERE conversation_id = ? AND user_id = ?"
            ),
            "put_pk": p(
                "INSERT INTO public_keys (user_id, device_id, public_key, created_at) "
                "VALUES (?, ?, ?, toTimestamp(now()))"
            ),
            "get_pk": p("SELECT public_key FROM public_keys WHERE user_id = ? LIMIT 1"),
            "put_gk": p(
                "INSERT INTO group_keys (conversation_id, member_id, key_version, issuer_id, "
                "encrypted_key) VALUES (?, ?, ?, ?, ?)"
            ),
            "get_gk": p(
                "SELECT key_version, issuer_id, encrypted_key FROM group_keys "
                "WHERE conversation_id = ? AND member_id = ? LIMIT 1"
            ),
        }

    async def _exec(self, name: str, params: tuple) -> list[dict]:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()

        def ok(rows):
            if not fut.done():
                loop.call_soon_threadsafe(_set, fut, list(rows or []), None)

        def err(exc):
            if not fut.done():
                loop.call_soon_threadsafe(_set, fut, None, exc)

        rf = self.session.execute_async(self.ps[name], params)
        rf.add_callbacks(ok, err)
        return await fut

    # ---- mensagens -------------------------------------------------------
    async def dedup_insert(self, sender: uuid.UUID, cid: uuid.UUID, mid: uuid.UUID):
        rows = await self._exec("dedup", (sender, cid, mid))
        r = rows[0]
        if r["[applied]"]:
            return True, mid
        return False, r["message_id"]

    async def write_message(self, conv, bucket, mid, sender, cid, ct, nonce, kv) -> None:
        await self._exec("write_msg", (conv, bucket, mid, sender, cid, ct, nonce, kv))

    async def fetch_messages(self, conv, bucket, after, limit) -> list[dict]:
        if after is None:
            return await self._exec("fetch_all", (conv, bucket, limit))
        return await self._exec("fetch_after", (conv, bucket, after, limit))

    # ---- conversas -------------------------------------------------------
    async def get_members(self, conv) -> set[uuid.UUID]:
        return {r["user_id"] for r in await self._exec("members", (conv,))}

    async def add_conversation(self, conv, kind, title, members, action_id) -> None:
        tasks = []
        for m in members:
            tasks.append(self._exec("add_member", (conv, m)))
            tasks.append(self._exec("add_conv", (m, conv, kind, title, action_id)))
        await asyncio.gather(*tasks)

    async def list_conversations(self, user) -> list[dict]:
        return await self._exec("list_conv", (user,))

    async def update_receipt(self, conv, user, kind, mid) -> None:
        stmt = "receipt_read" if kind == "read" else "receipt_delivered"
        await self._exec(stmt, (mid, conv, user))

    # ---- chaves ----------------------------------------------------------
    async def put_public_key(self, user, key: bytes) -> None:
        await self._exec("put_pk", (user, uuid.UUID(int=0), key))

    async def get_public_key(self, user) -> bytes | None:
        rows = await self._exec("get_pk", (user,))
        return rows[0]["public_key"] if rows else None

    async def put_group_keys(self, conv, version, issuer, keys: dict) -> None:
        await asyncio.gather(
            *[self._exec("put_gk", (conv, m, version, issuer, k)) for m, k in keys.items()]
        )

    async def get_group_key(self, conv, member):
        rows = await self._exec("get_gk", (conv, member))
        if not rows:
            return None
        r = rows[0]
        return r["key_version"], r["issuer_id"], r["encrypted_key"]


def _set(fut: asyncio.Future, value, exc) -> None:
    if fut.done():
        return
    if exc is not None:
        fut.set_exception(exc)
    else:
        fut.set_result(value)


# ===========================================================================
# Memória (somente testes locais)
# ===========================================================================
class MemoryStore:
    consistency_name = "MEMORY"

    def __init__(self):
        self.dedup: dict = {}
        self.messages: dict = {}
        self.members: dict = {}
        self.convs: dict = {}
        self.receipts: dict = {}
        self.pks: dict = {}
        self.gks: dict = {}

    async def connect(self) -> None:
        return None

    async def dedup_insert(self, sender, cid, mid):
        key = (sender, cid)
        if key in self.dedup:
            return False, self.dedup[key]
        self.dedup[key] = mid
        return True, mid

    async def write_message(self, conv, bucket, mid, sender, cid, ct, nonce, kv) -> None:
        self.messages.setdefault((conv, bucket), {})[mid] = {
            "message_id": mid, "sender_id": sender, "ciphertext": ct,
            "nonce": nonce, "key_version": kv,
        }

    async def fetch_messages(self, conv, bucket, after, limit):
        rows = sorted(self.messages.get((conv, bucket), {}).values(),
                      key=lambda r: _tu_key(r["message_id"]))
        if after is not None:
            rows = [r for r in rows if _tu_key(r["message_id"]) > _tu_key(after)]
        return rows[:limit]

    async def get_members(self, conv):
        return set(self.members.get(conv, set()))

    async def add_conversation(self, conv, kind, title, members, action_id) -> None:
        self.members.setdefault(conv, set()).update(members)
        for m in members:
            self.convs.setdefault(m, {})[conv] = {
                "conversation_id": conv, "kind": kind, "title": title, "action_id": action_id,
            }

    async def list_conversations(self, user):
        return list(self.convs.get(user, {}).values())

    async def update_receipt(self, conv, user, kind, mid) -> None:
        self.receipts.setdefault((conv, user), {})[kind] = mid

    async def put_public_key(self, user, key) -> None:
        self.pks[user] = key

    async def get_public_key(self, user):
        return self.pks.get(user)

    async def put_group_keys(self, conv, version, issuer, keys) -> None:
        for m, k in keys.items():
            cur = self.gks.get((conv, m))
            if cur is None or version >= cur[0]:
                self.gks[(conv, m)] = (version, issuer, k)

    async def get_group_key(self, conv, member):
        return self.gks.get((conv, member))
