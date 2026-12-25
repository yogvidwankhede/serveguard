"""Bounded concurrency with a bounded wait queue. Excess load is refused, not buffered."""
import asyncio
import collections


class Overloaded(Exception):
    pass


class Admission:
    """At most `max_in_flight` run, `max_queued` wait; optionally a cap per client.

    Waiters are served first in, first out (asyncio.Semaphore ordering). The per-client cap
    counts running plus waiting requests, so one client cannot fill the shared queue.
    """

    def __init__(self, max_in_flight, max_queued, queue_timeout, max_per_client=None):
        self._slots = asyncio.Semaphore(max_in_flight)
        self._limit = max_in_flight + max_queued
        self._timeout = queue_timeout
        self._per_client = max_per_client
        self._clients = collections.Counter()
        self.pending = 0  # running plus waiting

    @classmethod
    def from_config(cls, config):
        return cls(config.max_in_flight, config.max_queued, config.queue_timeout, config.max_per_client)

    def slot(self, client="anonymous", tokens=0):
        """Async context manager holding one place. Raise `Overloaded` to refuse.

        `tokens` is the request's worst-case output, for policies that weigh requests.
        This one ignores it.
        """
        return _Slot(self, client)


class _Slot:
    def __init__(self, admission, client):
        self.a, self.client = admission, client

    async def __aenter__(self):
        a = self.a
        if a._per_client is not None and a._clients[self.client] >= a._per_client:
            raise Overloaded("client concurrency limit")
        if a.pending >= a._limit:
            raise Overloaded("queue full")
        a.pending += 1
        a._clients[self.client] += 1
        try:
            # Not wait_for: on Python 3.11 it can lose a cancellation that races the acquire.
            async with asyncio.timeout(a._timeout):
                await a._slots.acquire()
        except TimeoutError:
            self._leave()
            raise Overloaded("queue timeout") from None
        except BaseException:
            self._leave()
            raise

    async def __aexit__(self, *exc):
        self.a._slots.release()
        self._leave()

    def _leave(self):
        self.a.pending -= 1
        self.a._clients[self.client] -= 1
        if not self.a._clients[self.client]:
            del self.a._clients[self.client]
