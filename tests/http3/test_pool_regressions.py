import asyncio
import unittest

from cereja.http.async_ import AsyncClient
from cereja.http.async_.pool import AsyncConnectionPool
from cereja.http.errors import PoolTimeout
from cereja.http.sync import Client
from ._server import running_server


class SyncPoolRegressionTest(unittest.TestCase):
    def test_global_limit_can_move_idle_capacity_between_origins(self):
        with running_server() as (first, _), running_server() as (second, _):
            with Client(max_connections=1, timeout=0.5) as client:
                self.assertEqual(client.get(first + "/fixed").content, b"hello")
                self.assertEqual(client.get(second + "/fixed").content, b"hello")


class _Writer:
    """Writer whose close finishes only when the test says so."""

    def __init__(self):
        self.closing = asyncio.Event()
        self.closed = asyncio.get_running_loop().create_future()

    def close(self):
        self.closing.set()

    def is_closing(self):
        return self.closing.is_set()

    async def wait_closed(self):
        await self.closed


class _Connection:
    def __init__(self):
        self.writer = _Writer()


async def _connect():
    return _Connection()


class AsyncPoolRegressionTest(unittest.IsolatedAsyncioTestCase):
    async def test_global_limit_can_move_idle_capacity_between_origins(self):
        with running_server() as (first, _), running_server() as (second, _):
            async with AsyncClient(max_connections=1, timeout=0.5) as client:
                self.assertEqual((await client.get(first + "/fixed")).content, b"hello")
                self.assertEqual((await client.get(second + "/fixed")).content, b"hello")

    async def test_cancelled_discard_returns_its_slot(self):
        pool = AsyncConnectionPool(max_connections=1)
        connection = await pool.acquire("origin", _connect, None)
        waiter = asyncio.create_task(pool.acquire("origin", _connect, 1))
        discard = asyncio.create_task(pool.discard(connection))
        await connection.writer.closing.wait()

        discard.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await discard

        self.assertIsNot(await waiter, connection)

    async def test_discard_returns_its_slot_when_closing_fails(self):
        pool = AsyncConnectionPool(max_connections=1)
        connection = await pool.acquire("origin", _connect, None)
        connection.writer.closed.set_exception(RuntimeError("close failed"))

        with self.assertRaisesRegex(RuntimeError, "close failed"):
            await pool.discard(connection)

        self.assertIsNot(await pool.acquire("origin", _connect, 1), connection)

    async def test_discard_returns_its_slot_once(self):
        pool = AsyncConnectionPool(max_connections=1)
        connection = await pool.acquire("origin", _connect, None)
        connection.writer.closed.set_result(None)
        await pool.discard(connection)

        await pool.acquire("origin", _connect, 1)
        with self.assertRaises(PoolTimeout):
            await pool.acquire("origin", _connect, 0.05)


if __name__ == "__main__":
    unittest.main()
