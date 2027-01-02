"""view of the tracker for other devices on the same network.

a very small http server: GET / is the phone page, GET /state is the latest
state as json, and POST /action passes one json command to the tracker,
which decides what it accepts from a phone (only tyre changes, and what
was left of the tyres after a stint). there is no
password: anyone on the network who has the address can look, and can do
whatever the tracker accepts.

a POST must be json sent by the page itself. a form or a script on another
website cannot send one, because a browser asks first before sending json
across sites and this server never says yes.
"""

import asyncio
import json
import socket
from importlib.resources import files
from typing import Awaitable, Callable

DEFAULT_PORT = 8377
PORT_ATTEMPTS = 10
REQUEST_LIMIT = 8192
# room for a reading of the tyres with the part of its photograph that shows the bars
BODY_LIMIT = 300_000
REQUEST_TIMEOUT_S = 5.0


def lan_address(toward: str) -> str | None:
    """this machine's address on the network that reaches `toward`. sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect((toward, 9))
            return probe.getsockname()[0]
        except OSError:
            return None


def phone_page() -> bytes:
    return files("gt7endurance.web").joinpath("phone.html").read_bytes()


class ShareServer:
    def __init__(self, state: Callable[[], dict], host: str = "0.0.0.0", port: int = DEFAULT_PORT,
                 action: Callable[[dict], Awaitable[None]] | None = None):
        self._state = state
        self._action = action
        self._host = host
        self._first_port = port
        self._server: asyncio.AbstractServer | None = None
        self.port: int | None = None
        self.requests = 0

    async def start(self) -> int | None:
        """listen on the first free port from the default upward; None if none is free."""
        for port in range(self._first_port, self._first_port + PORT_ATTEMPTS):
            try:
                self._server = await asyncio.start_server(self._handle, self._host, port)
            except OSError:
                continue
            self.port = port
            return port
        return None

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        self._server = self.port = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), REQUEST_TIMEOUT_S)
            status, content_type, body = await self._respond(head, reader)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError,
                ConnectionError):
            status, content_type, body = "400 Bad Request", "text/plain", b"bad request"
        try:
            writer.write(
                f"HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\n"
                f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\n"
                "Connection: close\r\n\r\n".encode() + body)
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()

    async def _respond(self, head: bytes, reader: asyncio.StreamReader) -> tuple[str, str, bytes]:
        self.requests += 1
        if len(head) > REQUEST_LIMIT:
            return "400 Bad Request", "text/plain", b"bad request"
        lines = head.split(b"\r\n")
        parts = lines[0].split(b" ")
        if len(parts) != 3:
            return "400 Bad Request", "text/plain", b"bad request"
        method, target = parts[0], parts[1].split(b"?", 1)[0]
        if method == b"POST" and target == b"/action" and self._action is not None:
            return await self._act(_headers(lines[1:]), reader)
        if method != b"GET":
            return "405 Method Not Allowed", "text/plain", b"not allowed"
        if target == b"/":
            return "200 OK", "text/html; charset=utf-8", phone_page()
        if target == b"/state":
            return "200 OK", "application/json", json.dumps(self._state()).encode()
        return "404 Not Found", "text/plain", b"not found"

    async def _act(self, headers: dict, reader: asyncio.StreamReader) -> tuple[str, str, bytes]:
        def answer(status: str, error: str | None = None) -> tuple[str, str, bytes]:
            return status, "application/json", json.dumps({"ok": error is None, "error": error}).encode()

        origin = headers.get("origin")
        if origin is not None and origin.split("://", 1)[-1] != headers.get("host"):
            return answer("403 Forbidden", "not from this page")
        if not headers.get("content-type", "").startswith("application/json"):
            return answer("415 Unsupported Media Type", "send json")
        try:
            length = int(headers.get("content-length", ""))
        except ValueError:
            return answer("411 Length Required", "no length")
        if not 0 < length <= BODY_LIMIT:
            return answer("413 Content Too Large", "too long")
        try:
            command = json.loads(await asyncio.wait_for(reader.readexactly(length), REQUEST_TIMEOUT_S))
            if not isinstance(command, dict):
                raise ValueError("send one json object")
            await self._action(command)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError):
            raise
        except Exception as error:
            return answer("400 Bad Request", str(error) or error.__class__.__name__)
        return answer("200 OK")


def _headers(lines: list[bytes]) -> dict[str, str]:
    headers = {}
    for line in lines:
        name, separator, value = line.partition(b":")
        if separator:
            headers[name.strip().lower().decode("latin-1")] = value.strip().decode("latin-1")
    return headers
