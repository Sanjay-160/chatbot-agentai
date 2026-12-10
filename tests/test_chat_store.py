"""ChatStore against an in-process Redis emulator (same commands as real Redis)."""
import asyncio

import pytest

from backend.chat_store import ChatStore

A, B = "a" * 32, "b" * 32


def run(coro):
    return asyncio.run(coro)


async def make(**kw):
    s = ChatStore(None, **kw)
    await s.connect()
    return s


def test_append_creates_conversation_owned_by_user():
    async def go():
        s = await make()
        await s.append(A, "chat-0001", [{"role": "user", "content": "How does auto-skim work?"},
                                        {"role": "assistant", "content": "It probes the fixture."}])
        turns = await s.messages(A, "chat-0001")
        assert [t["role"] for t in turns] == ["user", "assistant"]
        assert all("ts" in t for t in turns)
        chats = await s.list_chats(A)
        assert chats[0]["id"] == "chat-0001" and chats[0]["title"] == "How does auto-skim work?"
        assert chats[0]["messages"] == 2
    run(go())


def test_other_user_cannot_read_write_or_delete():
    async def go():
        s = await make()
        await s.append(A, "chat-0001", [{"role": "user", "content": "secret"}])
        assert await s.messages(B, "chat-0001") is None
        assert await s.history(B, "chat-0001", 10) == []
        assert not await s.can_access(B, "chat-0001")
        assert await s.can_access(B, "chat-new01")          # unused id is free
        with pytest.raises(Exception):
            await s.append(B, "chat-0001", [{"role": "user", "content": "hijack"}])
        assert not await s.delete(B, "chat-0001")
        assert await s.list_chats(B) == []
        assert len(await s.messages(A, "chat-0001")) == 1
    run(go())


def test_history_returns_last_turns_starting_with_user():
    async def go():
        s = await make()
        turns = []
        for i in range(5):
            turns += [{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": f"a{i}"}]
        await s.append(A, "chat-0001", turns)
        h = await s.history(A, "chat-0001", 3)               # last 3 = a3, q4, a4 -> drop leading assistant
        assert h == [{"role": "user", "content": "q4"}, {"role": "assistant", "content": "a4"}]
        assert set(h[0]) == {"role", "content"}              # no UI-only fields go to the model
    run(go())


def test_caps_messages_and_chats():
    async def go():
        s = await make(max_messages=4, max_chats=2)
        await s.append(A, "chat-0001", [{"role": "user", "content": f"m{i}"} for i in range(10)])
        assert [t["content"] for t in await s.messages(A, "chat-0001")] == ["m6", "m7", "m8", "m9"]
        for cid in ("chat-0002", "chat-0003"):
            await asyncio.sleep(0.01)
            await s.append(A, cid, [{"role": "user", "content": cid}])
        ids = [c["id"] for c in await s.list_chats(A)]
        assert ids == ["chat-0003", "chat-0002"]             # newest first, oldest dropped from the list
    run(go())


def test_delete_and_submitted_flag():
    async def go():
        s = await make()
        await s.append(A, "chat-0001", [{"role": "user", "content": "x"},
                                        {"role": "assistant", "kind": "upload", "content": "sum",
                                         "data": {"doc_id": "d1", "file_name": "f.pdf"}}])
        await s.mark_submitted(A, "chat-0001", "d1")
        up = (await s.messages(A, "chat-0001"))[1]
        assert up["data"]["submitted"] is True
        assert await s.delete(A, "chat-0001")
        assert await s.messages(A, "chat-0001") is None
        assert await s.list_chats(A) == []
    run(go())


def test_keys_expire():
    async def go():
        s = await make(ttl_days=1)
        await s.append(A, "chat-0001", [{"role": "user", "content": "x"}])
        for key in ("chat:chat-0001:meta", "chat:chat-0001:msgs", f"user:{A}:chats"):
            assert 0 < await s.r.ttl(key) <= 86400
    run(go())
