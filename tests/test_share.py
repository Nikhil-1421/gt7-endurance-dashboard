import asyncio
import json
import socket

from gt7endurance.web.share import DEFAULT_PORT, ShareServer, lan_address, phone_page


async def request(port, raw):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(raw)
    await writer.drain()
    response = await asyncio.wait_for(reader.read(), timeout=5)
    writer.close()
    head, _, body = response.partition(b"\r\n\r\n")
    return head.split(b"\r\n")[0].decode(), head.decode(), body


def run(scenario):
    asyncio.run(scenario())


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_serves_the_phone_page_and_the_current_state():
    async def scenario():
        state = {"seq": 1, "state": {"session": {"id": 4}}}
        server = ShareServer(lambda: state, host="127.0.0.1", port=free_port())
        port = await server.start()
        try:
            status, head, body = await request(port, b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
            assert status == "HTTP/1.1 200 OK"
            assert "text/html" in head and "no-store" in head
            assert body == phone_page() and b"GT7 Endurance Tracker" in body

            status, head, body = await request(port, b"GET /state HTTP/1.1\r\nHost: x\r\n\r\n")
            assert status == "HTTP/1.1 200 OK" and "application/json" in head
            assert json.loads(body) == state

            state["seq"] = 2
            _, _, body = await request(port, b"GET /state?x=1 HTTP/1.1\r\n\r\n")
            assert json.loads(body)["seq"] == 2
        finally:
            await server.stop()
        assert server.port is None

    run(scenario)


def test_is_read_only_and_refuses_everything_else():
    async def scenario():
        server = ShareServer(lambda: {"seq": 0, "state": None}, host="127.0.0.1", port=free_port())
        port = await server.start()
        try:
            for method in (b"POST", b"PUT", b"DELETE"):
                status, _, body = await request(port, method + b" /state HTTP/1.1\r\n\r\n")
                assert status == "HTTP/1.1 405 Method Not Allowed"
                assert body == b"this view is read-only"
            for target in (b"/end", b"/../../etc/passwd", b"/data/sessions.db", b"/state/x"):
                status, _, _ = await request(port, b"GET " + target + b" HTTP/1.1\r\n\r\n")
                assert status == "HTTP/1.1 404 Not Found"
            status, _, _ = await request(port, b"nonsense\r\n\r\n")
            assert status == "HTTP/1.1 400 Bad Request"
            status, _, _ = await request(port, b"GET / HTTP/1.1\r\nX: " + b"a" * 9000 + b"\r\n\r\n")
            assert status == "HTTP/1.1 400 Bad Request"
            # still serving after all of that
            status, _, _ = await request(port, b"GET /state HTTP/1.1\r\n\r\n")
            assert status == "HTTP/1.1 200 OK"
        finally:
            await server.stop()

    run(scenario)


def test_takes_the_next_port_when_the_first_is_busy():
    async def scenario():
        first = free_port()
        blocker = socket.socket()
        blocker.bind(("127.0.0.1", first))
        blocker.listen()
        server = ShareServer(lambda: {}, host="127.0.0.1", port=first)
        try:
            port = await server.start()
            assert port is not None and first < port < first + 10
        finally:
            await server.stop()
            blocker.close()

    run(scenario)


def test_lan_address():
    assert lan_address("127.0.0.1") == "127.0.0.1"
    assert DEFAULT_PORT == 8377
