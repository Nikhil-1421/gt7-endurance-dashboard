"""the dashboard in a browser on this computer.

a small http server for the downloadable app (tools/app.py), where there is
no desktop app to run the tracker and the tracker serves its own page:

    GET  /          the dashboard page
    GET  /events    the tracker's messages as they happen (server-sent events)
    POST /command   one json command for the tracker
    POST /find      search the network for consoles; answers with what it found
    GET  /ping      says that this is the tracker, and which version and build
    POST /quit      closes the app: a newer copy asks it of an older one still running

unlike the phone page this one can do everything, so it is not offered to the
network. it listens on this computer only. a request is refused unless its
Host names this computer, so that a website cannot have a browser reach it
under a name of its own, and a POST must be json sent by the page itself.
"""

import asyncio
import json
import socket
from importlib.resources import files
from typing import Awaitable, Callable

DEFAULT_PORT = 8378
PORT_ATTEMPTS = 10
REQUEST_LIMIT = 8192
# room for a lap file, which is a lap's trace and a little more
BODY_LIMIT = 2 * 1024 * 1024
REQUEST_TIMEOUT_S = 5.0
KEEP_ALIVE_S = 15.0
# messages a browser may fall behind by before it is dropped, to reconnect and catch up
BACKLOG = 256
MARKER = b'<meta name="gt7-local" content="1">'


def dashboard_page() -> bytes:
    """the dashboard, marked so that the page knows the tracker itself is serving it."""
    page = files("gt7endurance.web").joinpath("dashboard.html").read_bytes()
    return page.replace(b"<head>", b"<head>\n" + MARKER, 1)


class LocalServer:
    def __init__(self, hello: Callable[[], dict], command: Callable[[dict], Awaitable[None]],
                 find: Callable[[tuple], Awaitable[dict]], version: str = "",
                 host: str = "127.0.0.1", port: int = DEFAULT_PORT, build: str = "",
                 quit: Callable[[], None] | None = None):
        # quit is what closes the app, for a newer copy of it to ask of this one
        self._build, self._quit = build, quit
        self._hello = hello
        self._command = command
        self._find = find
        self._version = version
        self._host = host
        self._first_port = port
        self._server: asyncio.AbstractServer | None = None
        self._listeners: set[asyncio.Queue] = set()
        self.port: int | None = None

    @property
    def url(self) -> str | None:
        return None if self.port is None else f"http://{self._host}:{self.port}"

    @property
    def listeners(self) -> int:
        return len(self._listeners)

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
        for queue in list(self._listeners):
            queue.put_nowait(None)
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        self._server = self.port = None

    def send(self, message: dict) -> None:
        """pass one of the tracker's messages to every dashboard that is listening."""
        line = json.dumps(message)
        for queue in list(self._listeners):
            try:
                queue.put_nowait(line)
            except asyncio.QueueFull:
                # too far behind to be worth catching up message by message
                self._listeners.discard(queue)
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)

    def _allowed_host(self, host: str | None) -> bool:
        return host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), REQUEST_TIMEOUT_S)
            answer = await self._respond(head, reader, writer)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError,
                ConnectionError):
            answer = ("400 Bad Request", "text/plain", b"bad request")
        try:
            if answer is not None:
                status, content_type, body = answer
                writer.write(
                    f"HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\n"
                    f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\n"
                    "Connection: close\r\n\r\n".encode() + body)
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()

    async def _respond(self, head: bytes, reader, writer) -> tuple[str, str, bytes] | None:
        if len(head) > REQUEST_LIMIT:
            return "400 Bad Request", "text/plain", b"bad request"
        lines = head.split(b"\r\n")
        parts = lines[0].split(b" ")
        if len(parts) != 3:
            return "400 Bad Request", "text/plain", b"bad request"
        method, target = parts[0], parts[1].split(b"?", 1)[0]
        headers = _headers(lines[1:])
        if not self._allowed_host(headers.get("host")):
            return "403 Forbidden", "text/plain", b"this page is only for this computer"
        if method == b"POST" and target in (b"/command", b"/find", b"/quit"):
            return await self._post(target, headers, reader)
        if method != b"GET":
            return "405 Method Not Allowed", "text/plain", b"not allowed"
        if target == b"/":
            return "200 OK", "text/html; charset=utf-8", dashboard_page()
        if target == b"/ping":
            return _json("200 OK", {"app": "gt7endurance", "version": self._version,
                                    "build": self._build})
        if target == b"/events":
            await self._stream(reader, writer)
            return None
        return "404 Not Found", "text/plain", b"not found"

    async def _post(self, target: bytes, headers: dict, reader) -> tuple[str, str, bytes]:
        origin = headers.get("origin")
        if origin is not None and origin.split("://", 1)[-1] != headers.get("host"):
            return _json("403 Forbidden", {"ok": False, "error": "not from this page"})
        if not headers.get("content-type", "").startswith("application/json"):
            return _json("415 Unsupported Media Type", {"ok": False, "error": "send json"})
        try:
            length = int(headers.get("content-length", ""))
        except ValueError:
            return _json("411 Length Required", {"ok": False, "error": "no length"})
        if not 0 < length <= BODY_LIMIT:
            return _json("413 Content Too Large", {"ok": False, "error": "too long"})
        try:
            body = json.loads(await asyncio.wait_for(reader.readexactly(length), REQUEST_TIMEOUT_S))
            if not isinstance(body, dict):
                raise ValueError("send one json object")
            if target == b"/find":
                also = tuple(str(address) for address in body.get("also") or ())
                return _json("200 OK", await self._find(also))
            if target == b"/quit":
                if self._quit is None:
                    return _json("404 Not Found", {"ok": False, "error": "this one cannot be asked to quit"})
                self._quit()
                return _json("200 OK", {"ok": True})
            # the tracker answers a command it cannot carry out with a message of its own
            await self._command(body)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError):
            raise
        except Exception as error:
            return _json("400 Bad Request",
                         {"ok": False, "error": str(error) or error.__class__.__name__})
        return _json("200 OK", {"ok": True})

    async def _stream(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """send messages for as long as the browser stays. the first says what is running."""
        queue: asyncio.Queue = asyncio.Queue(BACKLOG)
        queue.put_nowait(json.dumps(self._hello()))
        self._listeners.add(queue)
        gone = asyncio.create_task(reader.read())
        # each message is small and wanted at once: do not hold one back to send it with the next
        connection = writer.get_extra_info("socket")
        if connection is not None:
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                         b"Cache-Control: no-store\r\nConnection: keep-alive\r\n\r\n")
            await writer.drain()
            while not gone.done():
                waiting = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait({waiting, gone}, timeout=KEEP_ALIVE_S,
                                             return_when=asyncio.FIRST_COMPLETED)
                if waiting not in done:
                    waiting.cancel()
                    if gone.done():
                        break
                    writer.write(b": still here\n\n")
                else:
                    line = waiting.result()
                    if line is None:
                        break
                    writer.write(b"data: " + line.encode() + b"\n\n")
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            gone.cancel()
            self._listeners.discard(queue)


def _json(status: str, body: dict) -> tuple[str, str, bytes]:
    return status, "application/json", json.dumps(body).encode()


def _headers(lines: list[bytes]) -> dict[str, str]:
    headers = {}
    for line in lines:
        name, separator, value = line.partition(b":")
        if separator:
            headers[name.strip().lower().decode("latin-1")] = value.strip().decode("latin-1")
    return headers
