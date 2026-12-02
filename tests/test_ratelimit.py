import unittest

from helpers import FakeClock

from valaw.ratelimit import (
    DEFAULT_APP_LIMITS,
    WINDOW_PADDING,
    RateLimiter,
    _Bucket,
    parse_rate_limit_header,
    parse_retry_after,
)


class HeaderParsingTests(unittest.TestCase):
    def test_parses_limit_pairs(self):
        self.assertEqual(parse_rate_limit_header("20:1,100:120"), [(20, 1.0), (100, 120.0)])

    def test_missing_or_malformed_headers_are_ignored(self):
        for value in (None, "", "garbage", "20:1,oops"):
            self.assertEqual(parse_rate_limit_header(value), [], value)

    def test_parses_retry_after(self):
        self.assertEqual(parse_retry_after({"Retry-After": "7"}), 7.0)
        self.assertIsNone(parse_retry_after({}))
        self.assertIsNone(parse_retry_after({"Retry-After": "soon"}))


class BucketTests(unittest.TestCase):
    def test_no_delay_until_the_window_is_full(self):
        bucket = _Bucket([(2, 1)])
        bucket.record(0.0)
        self.assertEqual(bucket.delay(0.0), 0)

        bucket.record(0.0)
        # Full: wait for the first request to leave the (padded) one second window.
        self.assertAlmostEqual(bucket.delay(0.5), 0.5 + WINDOW_PADDING)
        self.assertEqual(bucket.delay(1.0 + WINDOW_PADDING), 0)

    def test_every_window_is_respected(self):
        bucket = _Bucket([(10, 1), (3, 60)])
        for t in (0.0, 0.1, 0.2):
            bucket.record(t)

        # The short window has room, but the long one is full until the first request ages out.
        self.assertAlmostEqual(bucket.delay(5.0), 55.0 + WINDOW_PADDING)

    def test_sync_counts_requests_made_elsewhere(self):
        bucket = _Bucket()
        bucket.record(0.0)

        # Riot has counted 5 requests in the last 10 seconds, but we only sent one.
        bucket.sync([(5, 10)], [(5, 10)], now=1.0)

        self.assertEqual(bucket.limits, [(5, 10)])
        self.assertGreater(bucket.delay(1.0), 0)

    def test_old_usage_in_a_long_window_does_not_fill_a_short_one(self):
        bucket = _Bucket()
        bucket.record(0.0)

        # Riot says 1 request this second but 80 in the last two minutes (say, from
        # before a restart). Only the two-minute window should be affected.
        bucket.sync([(20, 1), (100, 120)], [(1, 1), (80, 120)], now=0.0)
        self.assertEqual(bucket.delay(0.0), 0)

        # The reported usage still counts against the two-minute window.
        bucket.sync([], [(100, 120)], now=0.0)
        self.assertGreater(bucket.delay(0.0), 100)

    def test_sync_without_headers_keeps_known_limits(self):
        bucket = _Bucket([(5, 10)])
        bucket.sync([], [], now=0.0)
        self.assertEqual(bucket.limits, [(5, 10)])

    def test_blocked_bucket_waits(self):
        bucket = _Bucket()
        bucket.blocked_until = 30.0
        self.assertEqual(bucket.delay(10.0), 20.0)


class RateLimiterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.clock = FakeClock().install(self)
        self.limiter = RateLimiter()

    async def test_assumes_development_key_limits_until_told_otherwise(self):
        per_second = DEFAULT_APP_LIMITS[0][0]
        for _ in range(per_second):
            await self.limiter.acquire("na", "test.method")
        self.assertEqual(self.clock.sleeps, [])

        await self.limiter.acquire("na", "test.method")
        self.assertEqual(len(self.clock.sleeps), 1)

    async def test_routing_values_are_limited_separately(self):
        self.limiter.update("na", "test.method", {"X-App-Rate-Limit": "1:10"})
        await self.limiter.acquire("na", "test.method")
        await self.limiter.acquire("eu", "test.method")

        self.assertEqual(self.clock.sleeps, [])

    async def test_method_limits_are_per_endpoint(self):
        self.limiter.update("na", "slow.method", {"X-Method-Rate-Limit": "1:10"})
        await self.limiter.acquire("na", "slow.method")
        await self.limiter.acquire("na", "other.method")
        self.assertEqual(self.clock.sleeps, [])

        await self.limiter.acquire("na", "slow.method")
        self.assertEqual(len(self.clock.sleeps), 1)

    async def test_application_429_pauses_every_endpoint(self):
        self.limiter.block("na", "test.method", 5, "application")
        await self.limiter.acquire("na", "other.method")

        self.assertEqual(self.clock.sleeps, [5])

    async def test_method_429_pauses_only_that_endpoint(self):
        self.limiter.block("na", "test.method", 5, "method")
        await self.limiter.acquire("na", "other.method")
        self.assertEqual(self.clock.sleeps, [])

        await self.limiter.acquire("na", "test.method")
        self.assertEqual(self.clock.sleeps, [5])

    async def test_service_429_pauses_nothing(self):
        self.limiter.block("na", "test.method", 5, "service")
        await self.limiter.acquire("na", "test.method")

        self.assertEqual(self.clock.sleeps, [])


if __name__ == "__main__":
    unittest.main()
