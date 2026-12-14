"""Savant chat-completions client: streaming, retries, and the org's per-minute token limit."""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from dataclasses import dataclass

import httpx

BASE_URL = os.environ.get("SUBQ_BASE_URL", "https://api.subq.ai/v1")
MODEL = os.environ.get("SAVANT_ORACLE_MODEL", "subq-savant-1.4")
MAX_OUTPUT = int(os.environ.get("SAVANT_ORACLE_MAX_OUTPUT", "128000"))  # includes reasoning
TPM = int(os.environ.get("SAVANT_ORACLE_TPM", "5000000"))
MAX_CONCURRENT = int(os.environ.get("SAVANT_ORACLE_CONCURRENCY", "10"))
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}


class SavantError(RuntimeError):
    def __init__(self, message: str, code: str = "", status: int = 0):
        super().__init__(message)
        self.code, self.status = code, status


@dataclass
class Reply:
    content: str
    finish_reason: str
    prompt_tokens: int
    cached_tokens: int
    completion_tokens: int
    reasoning_tokens: int
    seconds: float  # successful attempt only
    first_token_seconds: float
    queued_seconds: float
    attempts: int


class Budget:
    """Keeps this process under the input-tokens-per-minute and concurrent-input limits."""

    def __init__(self, tpm: int = TPM, concurrent: int = MAX_CONCURRENT):
        self.tpm, self.concurrent = tpm, concurrent
        self.recent: deque[tuple[float, int]] = deque()
        self.live: dict[object, int] = {}
        self.lock = asyncio.Lock()  # FIFO, so a large request is not starved by small ones

    @contextlib.asynccontextmanager
    async def slot(self, tokens: int, on_wait=None):
        tokens = min(tokens, self.tpm)
        key = object()
        async with self.lock:
            told = False
            while True:
                now = time.monotonic()
                while self.recent and now - self.recent[0][0] > 61:
                    self.recent.popleft()
                used = max(sum(t for _, t in self.recent), sum(self.live.values()))
                if used + tokens <= self.tpm and len(self.live) < self.concurrent:
                    break
                if on_wait and not told:
                    told = True
                    await on_wait(f"waiting for the Savant rate limit ({used:,} of {self.tpm:,} input tokens used this minute)")
                await asyncio.sleep(0.5)
            self.recent.append((now, tokens))
            self.live[key] = tokens
        try:
            yield
        finally:
            self.live.pop(key, None)


@contextlib.asynccontextmanager
async def _dev_gate(tokens: int):
    """Optional cross-process gate used while developing (SAVANT_GATE_DIR). Not needed by users."""
    d = os.environ.get("SAVANT_GATE_DIR")
    if not d:
        yield
        return
    if d not in sys.path:
        sys.path.append(d)
    from savant_gate import gate  # type: ignore

    g = gate(tokens, project="savant-oracle")
    loop = asyncio.get_running_loop()
    pool = ThreadPoolExecutor(1)  # not the shared pool: waiters could fill it and block the calls that need to leave
    await loop.run_in_executor(pool, g.__enter__)
    try:
        yield
    finally:
        await loop.run_in_executor(pool, g.__exit__, None, None, None)
        pool.shutdown(wait=False)


class Savant:
    def __init__(self, api_key: str | None = None, base_url: str = BASE_URL, model: str = MODEL,
                 transport: httpx.AsyncBaseTransport | None = None, max_attempts: int = 6, backoff: float = 2.0):
        self.api_key = api_key or os.environ.get("SUBQ_API_KEY", "")
        self.base_url, self.model = base_url.rstrip("/"), model
        self.transport, self.max_attempts, self.backoff = transport, max_attempts, backoff
        self.budget = Budget()

    async def complete(self, system: str, user: str, est_tokens: int, schema: dict | None = None,
                       effort: str = "high", cache_key: str | None = None, max_tokens: int = MAX_OUTPUT,
                       on_status=None) -> Reply:
        if not self.api_key or self.api_key.startswith("${"):
            raise SavantError("SUBQ_API_KEY is not set. Create a key at https://console.subq.ai/api-keys and "
                              "export it in the environment that starts your coding agent.", "no_api_key")
        body: dict = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "reasoning_effort": effort,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if schema:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "oracle_answer", "strict": True, "schema": schema}}
        if cache_key:
            body["prompt_cache_key"] = cache_key

        t_queue, waited, attempt = time.monotonic(), 0.0, 0
        while True:
            attempt += 1
            t0 = time.monotonic()
            try:
                async with _dev_gate(est_tokens), self.budget.slot(est_tokens, on_status):
                    waited += time.monotonic() - t0
                    r = await self._once(body)
                r.queued_seconds, r.attempts = waited, attempt
                return r
            except SavantError as e:
                retry = e.status in RETRY_STATUS or e.code == "stream_failed"
                if not retry or attempt >= self.max_attempts:
                    raise SavantError(f"{e} (after {attempt} attempt{'s' * (attempt > 1)}, "
                                      f"{time.monotonic() - t_queue:.0f}s)", e.code, e.status) from None
                delay = min(60.0, self.backoff * 2 ** attempt) * random.uniform(0.6, 1.4)
                if on_status:
                    await on_status(f"Savant returned {e.status or e.code}; retrying in {delay:.0f}s "
                                    f"(attempt {attempt + 1} of {self.max_attempts})")
                await asyncio.sleep(delay)

    async def _once(self, body: dict) -> Reply:
        t0 = time.monotonic()
        first = 0.0
        parts: list[str] = []
        usage: dict = {}
        finish, done = "", False
        timeout = httpx.Timeout(connect=30, write=300, read=900, pool=30)
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=timeout) as http:
                async with http.stream("POST", f"{self.base_url}/chat/completions", json=body,
                                       headers={"Authorization": f"Bearer {self.api_key}"}) as resp:
                    if resp.status_code != 200:
                        raise _error(resp.status_code, await resp.aread())
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            done = True
                            break
                        ev = json.loads(data)
                        if ev.get("error"):
                            err = ev["error"]
                            raise SavantError(str(err.get("message", err)), "stream_failed")
                        usage = ev.get("usage") or usage
                        for ch in ev.get("choices") or []:
                            delta = ch.get("delta") or {}
                            if not first and any(delta.get(k) for k in ("content", "reasoning")):
                                first = time.monotonic() - t0
                            if delta.get("content"):
                                parts.append(delta["content"])
                            finish = ch.get("finish_reason") or finish
        except (httpx.TransportError, json.JSONDecodeError) as e:
            raise SavantError(f"connection failed: {e.__class__.__name__} {e}", "stream_failed") from None
        if not done:  # documented: a stream that ends early reports no error
            raise SavantError("the response stream ended before it was complete", "stream_failed")
        return Reply(
            content="".join(parts), finish_reason=finish,
            prompt_tokens=usage.get("prompt_tokens") or 0,
            cached_tokens=(usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
            completion_tokens=usage.get("completion_tokens") or 0,
            reasoning_tokens=(usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0,
            seconds=time.monotonic() - t0, first_token_seconds=first, queued_seconds=0.0, attempts=1)


def _error(status: int, raw: bytes) -> SavantError:
    try:
        e = json.loads(raw).get("error") or {}
        msg, code = e.get("message") or raw[:300].decode("utf-8", "replace"), e.get("code") or ""
    except (ValueError, AttributeError):
        msg, code = raw[:300].decode("utf-8", "replace"), ""
    return SavantError(f"Savant {status}: {msg}", code, status)
