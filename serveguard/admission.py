"""Bounded concurrency with a bounded wait queue. Excess load is refused, not buffered."""
import asyncio


class Overloaded(Exception):
    pass


class Admission:
    def __init__(self, max_in_flight, max_queued, queue_timeout):
        self._slots = asyncio.Semaphore(max_in_flight)
        self._limit = max_in_flight + max_queued
        self._timeout = queue_timeout
        self.pending = 0  # running plus waiting

    async def __aenter__(self):
        if self.pending >= self._limit:
            raise Overloaded("queue full")
        self.pending += 1
        try:
            await asyncio.wait_for(self._slots.acquire(), self._timeout)
        except asyncio.TimeoutError:
            self.pending -= 1
            raise Overloaded("queue timeout") from None
        except BaseException:
            self.pending -= 1
            raise

    async def __aexit__(self, *exc):
        self._slots.release()
        self.pending -= 1
