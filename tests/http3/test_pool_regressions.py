import asyncio
import unittest

from cereja.http.async_ import AsyncClient
from cereja.http.async_.pool import AsyncConnectionPool
from cereja.http.sync import Client
from ._server import running_server


class SyncPoolRegressionTest(unittest.TestCase):
    def test_global_limit_can_move_idle_capacity_between_origins(self):
        with running_server() as (first, _), running_server() as (second, _):
            with Client(max_connections=1, timeout=0.5) as client:
                self.assertEqual(client.get(first + "/fixed").content, b"hello")
                self.assertEqual(client.get(second + "/fixed").content, b"hello")


class AsyncPoolRegressionTest(unittest.IsolatedAsyncioTestCase):
    async def test_global_limit_can_move_idle_capacity_between_origins(self):
        with running_server() as (first, _), running_server() as (second, _):
            async with AsyncClient(max_connections=1, timeout=0.5) as client:
                self.assertEqual((await client.get(first + "/fixed")).content, b"hello")
                self.assertEqual((await client.get(second + "/fixed")).content, b"hello")


class CancelledDiscardRegressionTest(unittest.TestCase):
    def test_cancelled_discard_releases_pool_slot(self):
        async def scenario():
            started = asyncio.Event()

            class _HangingWriter:
                def __init__(self, hang=False):
                    self.closed = False
                    self._hang = hang

                def is_closing(self):
                    return self.closed

                def close(self):
                    self.closed = True

                async def wait_closed(self):
                    if self._hang:
                        started.set()
                        await asyncio.Event().wait()

            class _FakeConn:
                def __init__(self, hang=False):
                    self.writer = _HangingWriter(hang=hang)

            pool = AsyncConnectionPool(max_connections=1)
            conn = await pool.acquire(
                "origin",
                lambda: asyncio.sleep(0, result=_FakeConn(hang=True)),
                timeout=0.5,
            )
            discard_task = asyncio.create_task(pool.discard(conn))
            await started.wait()
            discard_task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await discard_task
            next_conn = await pool.acquire(
                "origin",
                lambda: asyncio.sleep(0, result=_FakeConn(hang=False)),
                timeout=0.5,
            )
            self.assertIsNot(next_conn, conn)
            self.assertEqual(pool._total, 1)
            await pool.release("origin", next_conn)
            await pool.close()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
