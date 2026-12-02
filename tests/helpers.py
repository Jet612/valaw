"""Fakes shared by the unit tests, so no test talks to the real Riot API."""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from valaw import client as client_module
from valaw import ratelimit

_real_sleep = asyncio.sleep


class FakeResponse:
    """Stands in for an aiohttp response."""

    def __init__(
        self,
        *,
        status=200,
        content_type="application/json",
        payload=None,
        text="",
        headers=None,
    ):
        self.status = status
        self.headers = {"Content-Type": content_type} if content_type is not None else {}
        self.headers.update(headers or {})
        self.payload = payload
        self._text = text

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def json(self, *, content_type=None):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload

    async def text(self):
        return self._text


class FakeSession:
    """Stands in for an aiohttp session. Returns the given responses in order."""

    def __init__(self, *responses):
        self.closed = False
        self.responses = list(responses)
        self.requests = []

    def get(self, url, *, headers):
        self.requests.append((url, headers))
        return self.responses.pop(0)


class FakeClock:
    """Replaces the clock and sleep used for rate limiting, so waits finish instantly.

    Sleeping moves the fake time forward, and every sleep is recorded in ``sleeps``.
    Only valaw's modules are patched, so the test's event loop keeps its real clock.
    """

    def __init__(self, start=1000.0):
        self.now = start
        self.sleeps = []

    def monotonic(self):
        return self.now

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        await _real_sleep(0)  # still yield to the event loop like a real sleep

    def install(self, test_case):
        fake_asyncio = SimpleNamespace(sleep=self.sleep)
        patches = [
            patch.object(ratelimit, "time", SimpleNamespace(monotonic=self.monotonic)),
            patch.object(ratelimit, "asyncio", fake_asyncio),
            patch.object(client_module, "asyncio", fake_asyncio),
        ]
        for p in patches:
            p.start()
            test_case.addCleanup(p.stop)
        return self
