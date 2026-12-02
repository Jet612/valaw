"""Client-side rate limiting for the Riot API.

Riot enforces two kinds of limits on every API key
(https://developer.riotgames.com/docs/portal#web-apis_rate-limiting):

* **Application limits** cover every request made with the key.
* **Method limits** cover a single endpoint, such as ``val-match-v1.getMatch``.

Both are counted separately for each routing value (``na``, ``eu``, ``americas``, ...),
and each one is a set of windows, for example "20 requests every 1 second and 100
requests every 120 seconds". Riot reports the limits and the current usage on every
response::

    X-App-Rate-Limit: 20:1,100:120          max requests : window in seconds
    X-App-Rate-Limit-Count: 3:1,15:120      requests used : window in seconds
    X-Method-Rate-Limit: ...                same format, for the endpoint
    X-Method-Rate-Limit-Count: ...

:class:`RateLimiter` learns these limits from responses, remembers when recent requests
were sent, and makes each new request wait until it fits inside every window. That keeps
you from hitting ``429 Too Many Requests`` in the first place. When a 429 does happen
(another process sharing the key, for example), the client backs off for as long as the
``Retry-After`` header says.
"""

from __future__ import annotations

import asyncio
import logging
import time
from bisect import bisect_right
from collections import deque
from collections.abc import Iterable, Mapping
from itertools import islice

log = logging.getLogger("valaw")

Limits = list[tuple[int, float]]
"""A list of ``(max_requests, window_seconds)`` pairs."""

DEFAULT_APP_LIMITS: Limits = [(20, 1), (100, 120)]
"""Application limits to assume before Riot has told us the real ones.

These are the development key limits, the lowest Riot hands out. They only apply until
the first response arrives, so a burst of requests at startup can't overshoot them.
"""

WINDOW_PADDING = 0.1
"""Extra seconds added to every window.

Riot starts counting when a request arrives, which is slightly later than when we send
it. The padding absorbs that network delay so a request we think is safe isn't counted
in a window Riot hasn't closed yet.
"""


def parse_rate_limit_header(value: str | None) -> Limits:
    """Parse a rate limit header like ``"20:1,100:120"`` into ``[(20, 1.0), (100, 120.0)]``.

    Works for both the limit headers and the count headers. Missing or malformed values
    return an empty list instead of raising, since a bad header shouldn't break a request.
    """
    if not value:
        return []
    pairs: Limits = []
    for part in value.split(","):
        try:
            count, window = part.split(":")
            pairs.append((int(count), float(window)))
        except ValueError:
            return []
    return pairs


def parse_retry_after(headers: Mapping[str, str]) -> float | None:
    """Return the ``Retry-After`` header in seconds, or ``None`` if it's missing or invalid."""
    value = headers.get("Retry-After")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return max(seconds, 0.0)


class _Bucket:
    """Tracks the requests counted against one rate limit (one key, routing value and scope).

    Every request's send time is kept in order, so we can count how many requests fall
    inside any window and work out how long until the oldest of them ages out.
    """

    def __init__(self, limits: Iterable[tuple[int, float]] = ()):
        self.limits: Limits = list(limits)
        self.blocked_until = 0.0
        """Monotonic time before which no request may be sent (set after a 429)."""
        self._sent: deque[float] = deque()
        """Monotonic send times of our own recent requests, oldest first."""
        self._reported: dict[float, deque[float]] = {}
        """Requests Riot counted that we didn't send, per window, oldest first.

        Kept separately for each window: usage Riot reports for a 2 minute window may be
        old, so it mustn't fill up the 1 second window too.
        """

    def delay(self, now: float) -> float:
        """Seconds to wait before one more request fits inside every window."""
        wait = self.blocked_until - now
        for limit, window in self.limits:
            span = window + WINDOW_PADDING
            reported = self._reported.get(window, deque())
            sent_start = bisect_right(self._sent, now - span)
            reported_start = bisect_right(reported, now - span)
            used = (len(self._sent) - sent_start) + (len(reported) - reported_start)
            if used >= limit:
                # The window is full. A slot opens when the `limit`-th most recent request
                # in it ages out.
                recent = sorted(
                    [*islice(self._sent, sent_start, None), *islice(reported, reported_start, None)]
                )
                oldest = recent[len(recent) - limit]
                wait = max(wait, oldest + span - now)
        return max(wait, 0.0)

    def record(self, now: float) -> None:
        """Count a request sent at ``now``."""
        self._sent.append(now)
        self._forget_old(now)

    def sync(self, limits: Limits, counts: Limits, now: float) -> None:
        """Update the limits and usage from a response's headers.

        Riot's counts include requests we didn't make ourselves, such as requests from
        another process using the same key, or from before the program restarted. When
        Riot has counted more requests in a window than we know about, we record the
        difference for that window only, as if it were sent now, so the limiter stays on
        the safe side.
        """
        if limits:
            self.limits = limits
        for used, window in counts:
            span = window + WINDOW_PADDING
            reported = self._reported.setdefault(window, deque())
            seen = (len(self._sent) - bisect_right(self._sent, now - span)) + (
                len(reported) - bisect_right(reported, now - span)
            )
            reported.extend([now] * max(used - seen, 0))
        self._forget_old(now)

    def _forget_old(self, now: float) -> None:
        """Drop send times that have aged out of the windows they count against."""
        longest = max((window for _, window in self.limits), default=0) + WINDOW_PADDING
        while self._sent and self._sent[0] <= now - longest:
            self._sent.popleft()
        for window, reported in self._reported.items():
            while reported and reported[0] <= now - (window + WINDOW_PADDING):
                reported.popleft()


class RateLimiter:
    """Keeps requests under Riot's application and method rate limits.

    One limiter is created per :class:`~valaw.Client`, so every request the client makes
    goes through it. You don't normally need to touch it directly.
    """

    def __init__(self) -> None:
        self._app: dict[str, _Bucket] = {}
        self._method: dict[tuple[str, str], _Bucket] = {}

    def _buckets(self, routing: str, method: str) -> tuple[_Bucket, _Bucket]:
        """Return the (application, method) buckets for a request, creating them if new."""
        routing = routing.lower()
        app = self._app.get(routing)
        if app is None:
            app = self._app[routing] = _Bucket(DEFAULT_APP_LIMITS)
        endpoint = self._method.get((routing, method))
        if endpoint is None:
            # Method limits vary by endpoint, so start with none and learn them from the
            # first response.
            endpoint = self._method[(routing, method)] = _Bucket()
        return app, endpoint

    async def acquire(self, routing: str, method: str) -> None:
        """Wait until a request to ``method`` on ``routing`` fits every limit, then count it.

        :param routing: The routing value the request goes to, e.g. ``"na"`` or ``"americas"``.
        :param method: The endpoint name, e.g. ``"val-match-v1.getMatch"``.
        """
        app, endpoint = self._buckets(routing, method)
        while True:
            now = time.monotonic()
            wait = max(app.delay(now), endpoint.delay(now))
            if wait <= 0:
                # No await between the check and the record, so no other task can take
                # this slot in between.
                app.record(now)
                endpoint.record(now)
                return
            log.debug("Waiting %.2fs for the rate limit before %s on %s", wait, method, routing)
            await asyncio.sleep(wait)

    def update(self, routing: str, method: str, headers: Mapping[str, str]) -> None:
        """Learn the current limits and usage from a response's headers."""
        app, endpoint = self._buckets(routing, method)
        now = time.monotonic()
        app.sync(
            parse_rate_limit_header(headers.get("X-App-Rate-Limit")),
            parse_rate_limit_header(headers.get("X-App-Rate-Limit-Count")),
            now,
        )
        endpoint.sync(
            parse_rate_limit_header(headers.get("X-Method-Rate-Limit")),
            parse_rate_limit_header(headers.get("X-Method-Rate-Limit-Count")),
            now,
        )

    def block(self, routing: str, method: str, seconds: float, limit_type: str | None) -> None:
        """Pause requests after a 429 so other tasks don't run into the same limit.

        :param limit_type: The ``X-Rate-Limit-Type`` header. ``"application"`` pauses every
            request to this routing value, and ``"method"`` pauses this endpoint. Anything
            else (``"service"`` or missing) means Riot's backend is overloaded rather than
            our key being over its limit, so nothing else is paused.
        """
        app, endpoint = self._buckets(routing, method)
        until = time.monotonic() + seconds
        if limit_type == "application":
            app.blocked_until = max(app.blocked_until, until)
        elif limit_type == "method":
            endpoint.blocked_until = max(endpoint.blocked_until, until)
