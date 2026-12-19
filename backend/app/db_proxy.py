"""Forward database connections from the internal Docker network to Amazon RDS.

On an Auto Scaling instance the database is RDS, outside the Compose networks. The scan worker sits on the internal
network only, with no route out, and that must stay true because it handles untrusted files. This proxy is the one
container on both networks: it listens as host `db` and forwards raw TCP to RDS, so the scan worker can reach the
database and nothing else. TLS is negotiated end to end between the client and RDS; the proxy only copies bytes.

Run with: python -m app.db_proxy   (DB_UPSTREAM_HOST, DB_UPSTREAM_PORT=5432, LISTEN_PORT=5432)
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os

logger = logging.getLogger("db_proxy")
CHUNK = 65536
CONNECT_TIMEOUT = 10


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(CHUNK):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()
        with contextlib.suppress(ConnectionError, OSError):
            await writer.wait_closed()


async def _handle(host: str, port: int, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        upstream_reader, upstream_writer = await asyncio.wait_for(asyncio.open_connection(host, port), CONNECT_TIMEOUT)
    except (OSError, TimeoutError) as exc:
        logger.warning("upstream unreachable: %s", exc.__class__.__name__)
        writer.close()
        return
    await asyncio.gather(_pipe(reader, upstream_writer), _pipe(upstream_reader, writer))


async def serve(host: str, port: int, listen_host: str = "0.0.0.0", listen_port: int = 5432) -> asyncio.Server:  # noqa: S104
    """Start forwarding. Listens on all interfaces of the container, which only Compose networks can reach."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await _handle(host, port, reader, writer)

    return await asyncio.start_server(handle, listen_host, listen_port)


async def _main() -> None:
    upstream = os.environ["DB_UPSTREAM_HOST"]
    upstream_port = int(os.environ.get("DB_UPSTREAM_PORT", "5432"))
    listen_port = int(os.environ.get("LISTEN_PORT", "5432"))
    server = await serve(upstream, upstream_port, listen_port=listen_port)
    logger.info("forwarding port %s to the database", listen_port)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    asyncio.run(_main())
