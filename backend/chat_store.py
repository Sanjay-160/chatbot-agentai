"""Chat history in Redis: every conversation, per user, shared by all server instances.

Keys (all expire after `ttl_days` of inactivity):
    user:{uid}:chats      sorted set  conversation id -> last update (unix time)
    chat:{cid}:meta       hash        user, title, created, updated
    chat:{cid}:msgs       list        JSON turns, oldest first, capped at `max_messages`
    chat:{cid}:kb         set         upload doc ids already submitted to the knowledge base

Set REDIS_URL (e.g. redis://localhost:6379/0, or rediss://... for Memorystore with TLS).
Without it an in-process emulator (fakeredis) is used: fine for a demo on one PC, but
chats are lost on restart and are not shared between instances.
"""

import asyncio
import json
import logging
import time

log = logging.getLogger("chatbot.store")

OP_TIMEOUT = 1.0  # seconds for any single Redis round trip


class StoreError(Exception):
    pass


class ChatStore:
    def __init__(self, url: str | None, ttl_days: int = 30, max_messages: int = 200, max_chats: int = 100):
        self.url = url
        self.ttl = int(ttl_days * 86400)
        self.max_messages = max_messages
        self.max_chats = max_chats
        self.r = None
        self.backend = ""

    async def connect(self) -> None:
        if self.url:
            import redis.asyncio as redis

            self.r = redis.from_url(
                self.url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=OP_TIMEOUT,
                health_check_interval=30,
                max_connections=50,
            )
            await self.r.ping()
            self.backend = "redis"
            log.info("Chat history: Redis at %s", self.url.split("@")[-1])
        else:
            import fakeredis

            self.r = fakeredis.FakeAsyncRedis(decode_responses=True)
            self.backend = "memory"
            log.warning("REDIS_URL is not set: chat history is kept in memory only and lost on restart.")

    async def close(self) -> None:
        if self.r is not None:
            await self.r.aclose()

    async def _run(self, coro):
        try:
            return await asyncio.wait_for(coro, OP_TIMEOUT * 2)
        except Exception as e:  # timeouts and connection errors alike
            raise StoreError(str(e) or type(e).__name__) from e

    # ------------------------------------------------------------------ reads

    async def owner(self, cid: str) -> str | None:
        return await self._run(self.r.hget(f"chat:{cid}:meta", "user"))

    async def can_access(self, uid: str, cid: str) -> bool:
        """True for the owner, and for a new (not yet saved) conversation id."""
        o = await self.owner(cid)
        return o is None or o == uid

    async def messages(self, uid: str, cid: str) -> list[dict] | None:
        """All stored turns of a conversation, or None if it belongs to someone else / does not exist."""
        if await self.owner(cid) != uid:
            return None
        raw, submitted = await self._run(self._pipe_get(cid))
        turns = []
        for item in raw:
            try:
                t = json.loads(item)
            except json.JSONDecodeError:
                continue
            if t.get("kind") == "upload" and t.get("data", {}).get("doc_id") in submitted:
                t["data"]["submitted"] = True
            turns.append(t)
        return turns

    async def _pipe_get(self, cid: str):
        p = self.r.pipeline(transaction=False)
        p.lrange(f"chat:{cid}:msgs", 0, -1)
        p.smembers(f"chat:{cid}:kb")
        raw, submitted = await p.execute()
        return raw, set(submitted)

    async def history(self, uid: str, cid: str, limit: int) -> list[dict]:
        """The last `limit` turns as {role, content} for the model, starting with a user turn."""
        if await self.owner(cid) != uid:
            return []
        raw = await self._run(self.r.lrange(f"chat:{cid}:msgs", -limit, -1))
        turns = []
        for item in raw:
            try:
                t = json.loads(item)
            except json.JSONDecodeError:
                continue
            if t.get("role") in ("user", "assistant") and t.get("content", "").strip():
                turns.append({"role": t["role"], "content": t["content"]})
        while turns and turns[0]["role"] != "user":
            turns.pop(0)
        return turns

    async def list_chats(self, uid: str, limit: int = 50) -> list[dict]:
        ids = await self._run(self.r.zrevrange(f"user:{uid}:chats", 0, limit - 1))
        if not ids:
            return []
        p = self.r.pipeline(transaction=False)
        for cid in ids:
            p.hgetall(f"chat:{cid}:meta")
            p.llen(f"chat:{cid}:msgs")
        res = await self._run(p.execute())
        out, stale = [], []
        for i, cid in enumerate(ids):
            meta, count = res[2 * i], res[2 * i + 1]
            if not meta:
                stale.append(cid)  # expired conversation still listed in the index
                continue
            out.append({"id": cid, "title": meta.get("title", "Conversation"),
                        "updated": float(meta.get("updated", 0)), "messages": count})
        if stale:
            await self._run(self.r.zrem(f"user:{uid}:chats", *stale))
        return out

    # ------------------------------------------------------------------ writes

    async def append(self, uid: str, cid: str, turns: list[dict]) -> None:
        """Add turns to a conversation, creating it (owned by uid) on first use."""
        owner = await self.owner(cid)
        if owner is not None and owner != uid:
            raise StoreError("conversation belongs to another user")
        now = time.time()
        meta_key, msgs_key, idx_key = f"chat:{cid}:meta", f"chat:{cid}:msgs", f"user:{uid}:chats"
        p = self.r.pipeline(transaction=True)
        if owner is None:
            first_user = next((t for t in turns if t.get("role") == "user"), None)
            title = (first_user.get("display") or first_user.get("content", "")) if first_user else "Conversation"
            title = " ".join(title.split())[:80] or "Conversation"
            p.hset(meta_key, mapping={"user": uid, "title": title, "created": now})
        p.hset(meta_key, "updated", now)
        p.rpush(msgs_key, *[json.dumps({**t, "ts": now}, ensure_ascii=False) for t in turns])
        p.ltrim(msgs_key, -self.max_messages, -1)
        p.zadd(idx_key, {cid: now})
        p.zremrangebyrank(idx_key, 0, -(self.max_chats + 1))      # keep the newest max_chats
        p.zremrangebyscore(idx_key, 0, now - self.ttl)            # and drop expired ones
        for k in (meta_key, msgs_key, idx_key, f"chat:{cid}:kb"):
            p.expire(k, self.ttl)
        await self._run(p.execute())

    async def mark_submitted(self, uid: str, cid: str, doc_id: str) -> None:
        if await self.owner(cid) == uid:
            p = self.r.pipeline(transaction=False)
            p.sadd(f"chat:{cid}:kb", doc_id)
            p.expire(f"chat:{cid}:kb", self.ttl)
            await self._run(p.execute())

    async def rename(self, uid: str, cid: str, title: str) -> bool:
        if await self.owner(cid) != uid:
            return False
        await self._run(self.r.hset(f"chat:{cid}:meta", "title", " ".join(title.split())[:80] or "Conversation"))
        return True

    async def delete(self, uid: str, cid: str) -> bool:
        if await self.owner(cid) != uid:
            return False
        p = self.r.pipeline(transaction=True)
        p.delete(f"chat:{cid}:meta", f"chat:{cid}:msgs", f"chat:{cid}:kb")
        p.zrem(f"user:{uid}:chats", cid)
        await self._run(p.execute())
        return True

    async def ping(self) -> bool:
        try:
            return bool(await self._run(self.r.ping()))
        except StoreError:
            return False
