import json

import httpx
import pytest

from savant_oracle.client import Budget, Savant, SavantError


def sse(content='{"a":1}', done=True, finish="stop"):
    ev = [{"choices": [{"delta": {"reasoning": "hm"}}]}, {"choices": [{"delta": {"content": content}, "finish_reason": finish}]},
          {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 7, "prompt_tokens_details": {"cached_tokens": 64},
                                    "completion_tokens_details": {"reasoning_tokens": 3}}}]
    return "".join(f"data: {json.dumps(e)}\n\n" for e in ev) + ("data: [DONE]\n\n" if done else "")


def client(responses, seen=None):
    it = iter(responses)

    def handler(req):
        if seen is not None:
            seen.append(json.loads(req.content))
        status, body = next(it)
        return httpx.Response(status, text=body)
    return Savant("k", transport=httpx.MockTransport(handler), backoff=0.001)


async def test_request_shape_and_usage():
    seen = []
    r = await client([(200, sse())], seen).complete("sys", "user", 10, {"type": "object"}, cache_key="abc")
    assert (r.content, r.prompt_tokens, r.cached_tokens, r.reasoning_tokens, r.attempts) == ('{"a":1}', 100, 64, 3, 1)
    b = seen[0]
    assert b["max_tokens"] > 16000 and "max_completion_tokens" not in b and "temperature" not in b
    assert b["response_format"]["json_schema"]["strict"] and b["prompt_cache_key"] == "abc"
    assert [m["role"] for m in b["messages"]] == ["system", "user"]


async def test_retries_busy_timeouts_and_cut_streams():
    err = json.dumps({"error": {"message": "slow down", "code": "rate_limit_exceeded"}})
    notes = []

    async def note(m):
        notes.append(m)
    r = await client([(429, err), (504, "gateway"), (200, sse(done=False)), (200, sse())]).complete("s", "u", 10, on_status=note)
    assert r.attempts == 4 and len(notes) == 3


async def test_bad_request_is_not_retried():
    err = json.dumps({"error": {"message": "too long", "code": "context_length_exceeded"}})
    with pytest.raises(SavantError) as e:
        await client([(400, err)]).complete("s", "u", 10)
    assert e.value.code == "context_length_exceeded" and "1 attempt," in str(e.value)


async def test_missing_key(monkeypatch):
    monkeypatch.delenv("SUBQ_API_KEY", raising=False)
    for k in (None, "${SUBQ_API_KEY}"):  # an unexpanded placeholder from a client config
        with pytest.raises(SavantError, match="SUBQ_API_KEY is not set"):
            await Savant(k).complete("s", "u", 10)


async def test_budget_holds_back_the_second_large_request(monkeypatch):
    import asyncio
    b = Budget(tpm=5_000_000, concurrent=10)
    notes = []

    async def note(m):
        notes.append(m)
    async with b.slot(3_000_000):
        async def second():
            async with b.slot(3_000_000, note):
                return True
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(second(), 0.1)
    assert "rate limit" in notes[0]
    async with b.slot(1_000_000):  # a small one still fits in the same minute
        pass
