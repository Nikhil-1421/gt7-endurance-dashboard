"""read-only view of the tracker for other devices on the same network.

a very small http server: GET / is the phone page, GET /state is the latest
state as json. there is nothing to post and no way to change the session
from here, so anyone on the network can look but not touch.
"""

import asyncio
import json
import socket
from importlib.resources import files
from typing import Callable

DEFAULT_PORT = 8377
PORT_ATTEMPTS = 10
REQUEST_LIMIT = 8192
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
    def __init__(self, state: Callable[[], dict], host: str = "0.0.0.0", port: int = DEFAULT_PORT):
        self._state = state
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
            status, content_type, body = self._respond(head)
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

    def _respond(self, head: bytes) -> tuple[str, str, bytes]:
        self.requests += 1
        if len(head) > REQUEST_LIMIT:
            return "400 Bad Request", "text/plain", b"bad request"
        parts = head.split(b"\r\n", 1)[0].split(b" ")
        if len(parts) != 3:
            return "400 Bad Request", "text/plain", b"bad request"
        method, target = parts[0], parts[1].split(b"?", 1)[0]
        if method != b"GET":
            return "405 Method Not Allowed", "text/plain", b"this view is read-only"
        if target == b"/":
            return "200 OK", "text/html; charset=utf-8", phone_page()
        if target == b"/state":
            return "200 OK", "application/json", json.dumps(self._state()).encode()
        return "404 Not Found", "text/plain", b"not found"
