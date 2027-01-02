import asyncio
import json
import re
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


def post(port, command, content_type="application/json", origin=None, target=b"/action"):
    body = command if isinstance(command, bytes) else json.dumps(command).encode()
    head = (b"POST " + target + b" HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Type: %s\r\n"
            b"Content-Length: %d\r\n" % (port, content_type.encode(), len(body)))
    if origin is not None:
        head += b"Origin: " + origin.encode() + b"\r\n"
    return head + b"\r\n" + body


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
            assert body == phone_page() and b"<title>Sekka</title>" in body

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


def test_without_an_action_handler_nothing_can_be_changed():
    async def scenario():
        server = ShareServer(lambda: {"seq": 0, "state": None}, host="127.0.0.1", port=free_port())
        port = await server.start()
        try:
            for method in (b"POST", b"PUT", b"DELETE"):
                status, _, body = await request(port, method + b" /state HTTP/1.1\r\n\r\n")
                assert status == "HTTP/1.1 405 Method Not Allowed"
                assert body == b"not allowed"
            status, _, _ = await request(port, post(port, {"cmd": "tyres", "compound": "RM"}))
            assert status == "HTTP/1.1 405 Method Not Allowed"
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


def test_a_json_command_from_the_page_reaches_the_tracker():
    async def scenario():
        received = []

        async def action(command):
            if command.get("cmd") != "tyres":
                raise ValueError("only the tyres can be changed from a phone")
            received.append(command)

        server = ShareServer(lambda: {"seq": 0, "state": None}, host="127.0.0.1",
                             port=free_port(), action=action)
        port = await server.start()
        try:
            own = f"http://127.0.0.1:{port}"
            status, _, body = await request(port, post(port, {"cmd": "tyres", "compound": "RS"}, origin=own))
            assert (status, json.loads(body)) == ("HTTP/1.1 200 OK", {"ok": True, "error": None})
            assert received == [{"cmd": "tyres", "compound": "RS"}]

            # what the tracker refuses comes back as the reason
            status, _, body = await request(port, post(port, {"cmd": "end"}))
            assert status == "HTTP/1.1 400 Bad Request"
            assert json.loads(body) == {"ok": False, "error": "only the tyres can be changed from a phone"}

            # a form or a script on another website
            status, _, _ = await request(port, post(port, b"cmd=tyres", "application/x-www-form-urlencoded"))
            assert status == "HTTP/1.1 415 Unsupported Media Type"
            status, _, _ = await request(port, post(port, {"cmd": "tyres"}, "text/plain"))
            assert status == "HTTP/1.1 415 Unsupported Media Type"
            status, _, _ = await request(port, post(port, {"cmd": "tyres"}, origin="http://example.com"))
            assert status == "HTTP/1.1 403 Forbidden"

            status, _, _ = await request(port, post(port, b"not json"))
            assert status == "HTTP/1.1 400 Bad Request"
            status, _, _ = await request(port, post(port, b"[1, 2]"))
            assert status == "HTTP/1.1 400 Bad Request"
            # longer than a reading of the tyres with its picture: refused on its stated length
            long = re.sub(rb"Content-Length: \d+", b"Content-Length: 300001", post(port, {"cmd": "tyres"}))
            status, _, _ = await request(port, long)
            assert status == "HTTP/1.1 413 Content Too Large"
            status, _, _ = await request(
                port, b"POST /action HTTP/1.1\r\nContent-Type: application/json\r\n\r\n{}")
            assert status == "HTTP/1.1 411 Length Required"
            status, _, _ = await request(port, post(port, {"cmd": "tyres"}, target=b"/state"))
            assert status == "HTTP/1.1 405 Method Not Allowed"
            assert received == [{"cmd": "tyres", "compound": "RS"}]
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
