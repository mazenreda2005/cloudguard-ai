import asyncio

from app.db_proxy import serve


async def _echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(1024):
        writer.write(data.upper())
        await writer.drain()
    writer.close()


def test_bytes_pass_through_in_both_directions() -> None:
    async def run() -> bytes:
        upstream = await asyncio.start_server(_echo, "127.0.0.1", 0)
        upstream_port = upstream.sockets[0].getsockname()[1]
        proxy = await serve("127.0.0.1", upstream_port, listen_host="127.0.0.1", listen_port=0)
        proxy_port = proxy.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy_port)
        writer.write(b"select 1")
        await writer.drain()
        answer = await asyncio.wait_for(reader.read(1024), 5)
        writer.close()
        proxy.close()
        upstream.close()
        return answer

    assert asyncio.run(run()) == b"SELECT 1"


def test_an_unreachable_database_closes_the_client() -> None:
    async def run() -> bytes:
        closed = await asyncio.start_server(_echo, "127.0.0.1", 0)
        port = closed.sockets[0].getsockname()[1]
        closed.close()
        await closed.wait_closed()
        proxy = await serve("127.0.0.1", port, listen_host="127.0.0.1", listen_port=0)
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy.sockets[0].getsockname()[1])
        answer = await asyncio.wait_for(reader.read(1024), 15)
        writer.close()
        proxy.close()
        return answer

    assert asyncio.run(run()) == b""
