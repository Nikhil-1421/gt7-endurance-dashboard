"""the dashboard served to a browser on this computer, and the app that starts it."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from gt7endurance.tools.app import already_running, data_folder
from gt7endurance.web.local import LocalServer

ROOT = Path(__file__).parent.parent
ENV = {**os.environ, "PYTHONPATH": f"{ROOT / 'src'}{os.pathsep}{ROOT / 'tests'}"}


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind(("0.0.0.0", port))
        except OSError:
            return False
    return True


class Tracker:
    """stands in for the tracker behind the page."""

    def __init__(self):
        self.commands = []
        self.searched = []

    def hello(self):
        return {"type": "hello", "running_session": None}

    async def command(self, command):
        if command.get("cmd") == "explode":
            raise ValueError("no such thing")
        self.commands.append(command)

    async def find(self, also):
        self.searched.append(also)
        return {"consoles": [], "pick": None, "notes": []}


async def request(port, method, path, body=None, headers=None):
    """one request by hand, so that every header is under the test's control."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    payload = b"" if body is None else json.dumps(body).encode()
    sent = {"Host": f"127.0.0.1:{port}", **(headers or {})}
    if body is not None:
        sent.setdefault("Content-Type", "application/json")
        sent["Content-Length"] = str(len(payload))
    head = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in sent.items())
    writer.write(head.encode() + b"\r\n" + payload)
    await writer.drain()
    answer = await reader.read()
    writer.close()
    status = int(answer.split(b" ", 2)[1])
    return status, answer.split(b"\r\n\r\n", 1)[1]


def serving(test):
    """run a test against a server on a free port."""
    async def run():
        tracker = Tracker()
        server = LocalServer(tracker.hello, tracker.command, tracker.find, version="9.9",
                             port=free_port())
        assert await server.start() is not None
        try:
            await test(server, tracker)
        finally:
            await server.stop()
    asyncio.run(run())


def test_the_page_is_served_marked_as_coming_from_the_tracker():
    async def test(server, tracker):
        status, body = await request(server.port, "GET", "/")
        assert status == 200 and b"<title>Sekka</title>" in body
        # the mark the page looks for before it talks to the tracker over http
        assert body.count(b'<meta name="gt7-local" content="1">') == 1
        status, body = await request(server.port, "GET", "/ping")
        assert (status, json.loads(body)) == (200, {"app": "gt7endurance", "version": "9.9", "build": ""})
        assert (await request(server.port, "GET", "/nothing"))[0] == 404
        assert (await request(server.port, "PUT", "/"))[0] == 405
    serving(test)


def test_a_request_under_any_other_name_is_refused():
    async def test(server, tracker):
        for host in ("evil.example", f"evil.example:{server.port}", "127.0.0.1", "192.168.1.5:8378"):
            status, _ = await request(server.port, "GET", "/", headers={"Host": host})
            assert status == 403
            status, _ = await request(server.port, "POST", "/command", {"cmd": "end"},
                                      headers={"Host": host})
            assert status == 403
        assert tracker.commands == []
        status, _ = await request(server.port, "GET", "/",
                                  headers={"Host": f"localhost:{server.port}"})
        assert status == 200
    serving(test)


def test_commands_reach_the_tracker_only_as_json_from_the_page_itself():
    async def test(server, tracker):
        here = f"http://127.0.0.1:{server.port}"
        status, body = await request(server.port, "POST", "/command", {"cmd": "tyres", "compound": "RM"},
                                     headers={"Origin": here})
        assert (status, json.loads(body)) == (200, {"ok": True})
        assert tracker.commands == [{"cmd": "tyres", "compound": "RM"}]

        # another website's script, a form, a list in place of an object
        status, _ = await request(server.port, "POST", "/command", {"cmd": "end"},
                                  headers={"Origin": "http://evil.example"})
        assert status == 403
        status, _ = await request(server.port, "POST", "/command", {"cmd": "end"},
                                  headers={"Content-Type": "text/plain"})
        assert status == 415
        status, body = await request(server.port, "POST", "/command", ["end"])
        assert status == 400 and "one json object" in json.loads(body)["error"]
        status, body = await request(server.port, "POST", "/command", {"cmd": "explode"})
        assert (status, json.loads(body)["error"]) == (400, "no such thing")
        assert len(tracker.commands) == 1
    serving(test)


def test_a_search_answers_with_what_was_found():
    async def test(server, tracker):
        status, body = await request(server.port, "POST", "/find", {"also": ["192.168.1.42"]})
        assert (status, json.loads(body)) == (200, {"consoles": [], "pick": None, "notes": []})
        assert tracker.searched == [("192.168.1.42",)]
    serving(test)


def test_messages_are_streamed_to_every_dashboard_that_is_listening():
    async def test(server, tracker):
        async def listen():
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
            writer.write(f"GET /events HTTP/1.1\r\nHost: 127.0.0.1:{server.port}\r\n\r\n".encode())
            head = await reader.readuntil(b"\r\n\r\n")
            assert b"200 OK" in head and b"text/event-stream" in head
            return reader, writer

        async def message(reader):
            line = await asyncio.wait_for(reader.readuntil(b"\n\n"), 5)
            assert line.startswith(b"data: ")
            return json.loads(line[6:])

        first, first_writer = await listen()
        # whoever connects is told first whether a session is running
        assert await message(first) == {"type": "hello", "running_session": None}
        second, second_writer = await listen()
        assert (await message(second))["type"] == "hello"
        assert server.listeners == 2

        server.send({"type": "notice", "message": "car: AMG GT3 '20"})
        assert (await message(first))["message"] == "car: AMG GT3 '20"
        assert (await message(second))["message"] == "car: AMG GT3 '20"

        # a tab that is closed is forgotten
        first_writer.close()
        for _ in range(50):
            if server.listeners == 1:
                break
            await asyncio.sleep(0.05)
        assert server.listeners == 1
        server.send({"type": "notice", "message": "still going"})
        assert (await message(second))["message"] == "still going"
        second_writer.close()
    serving(test)


def test_a_dashboard_too_far_behind_is_dropped_rather_than_held_up_for():
    async def test(server, tracker):
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        writer.write(f"GET /events HTTP/1.1\r\nHost: 127.0.0.1:{server.port}\r\n\r\n".encode())
        await reader.readuntil(b"\r\n\r\n")
        await reader.readuntil(b"\n\n")
        # nothing is read while a great many messages are sent
        for number in range(2000):
            server.send({"type": "state", "padding": "x" * 20_000, "number": number})
        await asyncio.sleep(0.2)
        assert server.listeners == 0
        writer.close()
    serving(test)


def test_data_is_kept_in_the_users_own_folder():
    # under the app's first name still: renaming it to sekka moved nobody's sessions
    home = Path("/home/someone")
    assert data_folder("darwin", {}, home) == home / "Library/Application Support/GT7 Endurance Tracker"
    assert data_folder("win32", {"APPDATA": "C:/Users/x/AppData/Roaming"}, home) == \
        Path("C:/Users/x/AppData/Roaming") / "GT7 Endurance Tracker"
    assert data_folder("linux", {}, home) == home / ".local/share/gt7-endurance-tracker"
    assert data_folder("darwin", {"GT7_DATA_DIR": "/somewhere/else"}, home) == Path("/somewhere/else")


class Dashboard:
    """a browser's side of the conversation: one stream of messages, commands posted."""

    def __init__(self, url):
        self.url = url
        self.stream = urllib.request.urlopen(f"{url}/events", timeout=30)

    def read(self, wanted, timeout=30.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = self.stream.readline()
            if not line:
                raise AssertionError("the stream ended")
            if line.startswith(b"data: "):
                message = json.loads(line[6:])
                if wanted(message):
                    return message
        raise AssertionError("no matching message in time")

    def send(self, **command):
        request = urllib.request.Request(
            f"{self.url}/command", json.dumps(command).encode(),
            {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def close(self):
        self.stream.close()


@pytest.mark.skipif(not (port_free(33739) and port_free(33740)),
                    reason="the telemetry ports are in use on this machine")
def test_the_app_tracks_a_session_for_a_browser_and_keeps_it_when_the_tab_is_closed(tmp_path):
    port = free_port()
    env = {**ENV, "GT7_DATA_DIR": str(tmp_path / "data folder"), "GT7_PORT": str(port),
           "GT7_NO_BROWSER": "1", "GT7_NO_WINDOW": "1", "GT7_BY_HAND": "1"}
    console = subprocess.Popen([sys.executable, str(ROOT / "tests" / "fake_console.py"), "1"],
                               env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    app = subprocess.Popen([sys.executable, "-m", "gt7endurance"], env=env, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 20
        while already_running(port) is None:
            assert app.poll() is None, app.stderr.read()
            assert time.monotonic() < deadline, "the app did not start serving"
            time.sleep(0.1)
        assert already_running(port) == url

        with urllib.request.urlopen(url, timeout=5) as response:
            assert b'name="gt7-local"' in response.read()

        tab = Dashboard(url)
        assert tab.read(lambda m: m["type"] == "hello")["running_session"] is None
        tab.send(cmd="new", ip="127.0.0.1", minutes=5, compound="RM")
        state = tab.read(lambda m: m["type"] == "state" and len(m["laps"]) >= 2)
        assert state["session"]["status"] == "running"
        assert state["link"]["status"] == "connected"
        assert state["session"]["car"] == "AMG GT3 '20"
        # the recording is in the user's data folder, not beside the program
        assert str(tmp_path / "data folder") in state["session"]["capture_file"]
        session_id, capture = state["session"]["id"], state["session"]["capture_file"]
        # a command the tracker cannot carry out is answered on the stream, as in the app
        tab.send(cmd="tyres", compound="XX")
        assert "compound must be one of" in tab.read(lambda m: m["type"] == "error")["message"]
        tab.close()

        # the tab is closed and opened again: the session went on without it
        time.sleep(2.5)
        tab = Dashboard(url)
        hello = tab.read(lambda m: m["type"] == "hello")
        assert hello["running_session"]["id"] == session_id
        tab.send(cmd="resume", ip="127.0.0.1")
        later = tab.read(lambda m: m["type"] == "state")
        assert len(later["laps"]) >= len(state["laps"]) + 2
        # picked up, not attached afresh: the same recording is still being written
        assert later["session"]["capture_file"] == capture
        assert later["link"]["missed"] == 0

        # a second start shows the app that is already running and does not start another
        second = subprocess.run([sys.executable, "-m", "gt7endurance"], env=env, text=True,
                                capture_output=True, timeout=20)
        assert second.returncode == 0 and f"already running at {url}" in second.stdout

        tab.send(cmd="end")
        assert tab.read(lambda m: m["type"] == "notice" and m["message"] == "session ended")
        tab.close()
    finally:
        app.terminate()
        console.terminate()
        app.wait(timeout=10)
        console.wait(timeout=10)
    assert (tmp_path / "data folder" / "data" / "sessions.db").exists()


@pytest.mark.skipif(not (port_free(33739) and port_free(33740)),
                    reason="the telemetry ports are in use on this machine")
def test_opened_and_driven_the_app_makes_a_session_and_picks_it_up_when_opened_again(tmp_path):
    port, folder = free_port(), tmp_path / "data folder"
    # the console it listened to last time
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "console.json").write_text('{"ip": "127.0.0.1"}')
    env = {**ENV, "GT7_DATA_DIR": str(folder), "GT7_PORT": str(port),
           "GT7_NO_BROWSER": "1", "GT7_NO_WINDOW": "1", "GT7_NO_UPDATE": "1"}
    url = f"http://127.0.0.1:{port}"

    def opened():
        app = subprocess.Popen([sys.executable, "-m", "gt7endurance"], env=env, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 20
        while already_running(port) is None:
            assert app.poll() is None, app.stderr.read()
            assert time.monotonic() < deadline, "the app did not start serving"
            time.sleep(0.1)
        return app

    app, console = opened(), None
    try:
        tab = Dashboard(url)
        assert tab.read(lambda m: m["type"] == "hello")["by_itself"]
        assert tab.read(lambda m: m["type"] == "watching" and m["status"] == "silent")
        console = subprocess.Popen([sys.executable, str(ROOT / "tests" / "fake_console.py"), "1"],
                                   env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # nothing is sent to the tracker from here on
        state = tab.read(lambda m: m["type"] == "state" and len(m["laps"]) >= 2)
        assert state["session"]["by_itself"] and state["session"]["car"] == "AMG GT3 '20"
        tab.close()
        app.terminate()
        app.wait(timeout=10)

        app = opened()
        tab = Dashboard(url)
        later = tab.read(lambda m: m["type"] == "state" and len(m["laps"]) > len(state["laps"]))
        assert later["session"]["id"] == state["session"]["id"]
        tab.close()
    finally:
        app.terminate()
        if console is not None:
            console.terminate()
        app.wait(timeout=10)


def test_a_different_build_still_running_is_asked_to_make_way_and_an_old_one_is_reported():
    from gt7endurance.tools.app import GONE, SAME, STAYS, make_way

    async def run():
        tracker = Tracker()
        port = free_port()
        holder = {}
        server = LocalServer(tracker.hello, tracker.command, tracker.find, version="0.3.0",
                             port=port, build="v0.3.0-b3",
                             quit=lambda: holder.setdefault("stop", asyncio.ensure_future(server.stop())))
        assert await server.start() == port
        url = server.url
        said = {}
        assert await asyncio.to_thread(already_running, port, said) == url
        assert (said["version"], said["build"]) == ("0.3.0", "v0.3.0-b3")
        # the same download opened twice is left as it is
        assert await asyncio.to_thread(make_way, port, "0.3.0", "v0.3.0-b3") == (url, SAME)
        assert "stop" not in holder
        # another build asks it to quit, and waits for it to have gone
        assert await asyncio.to_thread(make_way, port, "0.3.0", "v0.3.0-b4", 5.0) == (url, GONE)
        await holder["stop"]

        # a copy from before any of this cannot be asked: it stays, and that is reported
        old_port = free_port()
        old = LocalServer(tracker.hello, tracker.command, tracker.find, version="0.3.0", port=old_port)
        assert await old.start() == old_port
        try:
            assert await asyncio.to_thread(make_way, old_port, "0.3.0", "v0.3.0-b4", 1.0) == (old.url, STAYS)
            status, body = await request(old_port, "POST", "/quit", {})
            assert status == 404 and json.loads(body)["ok"] is False
        finally:
            await old.stop()
        assert await asyncio.to_thread(make_way, free_port()) == (None, None)
    asyncio.run(run())
