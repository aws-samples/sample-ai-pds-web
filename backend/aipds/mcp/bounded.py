"""One HTTP exchange with a hard cap on the reply size and on its total duration.

httpx's `res.content` reads the whole body before anything can check its length, and its read
timeout restarts with every chunk, so a server (or a host its metadata points at) could stream an
endless or huge reply slowly and take the single backend process down. Every MCP and OAuth call
goes through here instead: the body is read in chunks and dropped once it passes the cap, and the
whole exchange shares one deadline.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import httpx


class ExchangeFailed(Exception):
    """Unreachable, too slow, or too large. The message is for the log only."""


@dataclass(frozen=True)
class Reply:
    status: int
    headers: httpx.Headers
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.body)


async def exchange(client: httpx.AsyncClient, method: str, url: str, *, cap: int,
                   deadline: float, **kwargs) -> Reply:
    try:
        async with asyncio.timeout(deadline):
            async with client.stream(method, url, **kwargs) as res:
                buf = bytearray()
                async for chunk in res.aiter_bytes():
                    buf += chunk
                    if len(buf) > cap:
                        raise ExchangeFailed(f"{method} {url}: reply over {cap} bytes")
                return Reply(status=res.status_code, headers=res.headers, body=bytes(buf))
    except TimeoutError as exc:
        raise ExchangeFailed(f"{method} {url}: no complete reply within {deadline}s") from exc
    except httpx.HTTPError as exc:
        raise ExchangeFailed(f"{method} {url}: {type(exc).__name__}") from exc
