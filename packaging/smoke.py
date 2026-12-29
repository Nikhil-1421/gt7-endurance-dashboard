"""check that a built app starts, serves its page and can follow a session.

    python packaging/smoke.py <path to the built program>

run after a build, on the system it was built for. it needs no console: the
session it starts is ended before any telemetry could arrive.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

PORT = 8391
URL = f"http://127.0.0.1:{PORT}"


def get(path: str) -> bytes:
    with urllib.request.urlopen(URL + path, timeout=5) as response:
        return response.read()


def post(path: str, body: dict) -> dict:
    request = urllib.request.Request(URL + path, json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def next_message(stream, kind: str) -> dict:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        line = stream.readline()
        if line.startswith(b"data: ") and json.loads(line[6:])["type"] == kind:
            return json.loads(line[6:])
    raise SystemExit(f"no {kind} message from the app")


def main() -> None:
    folder = tempfile.mkdtemp()
    env = {**os.environ, "GT7_DATA_DIR": folder, "GT7_PORT": str(PORT), "GT7_NO_BROWSER": "1",
           "GT7_NO_WINDOW": "1"}
    app = subprocess.Popen([sys.argv[1]], env=env)
    try:
        for _ in range(100):
            try:
                ping = json.loads(get("/ping"))
                break
            except OSError:
                if app.poll() is not None:
                    raise SystemExit(f"the app stopped with exit code {app.returncode}")
                time.sleep(0.3)
        else:
            raise SystemExit("the app did not start serving")
        assert ping["app"] == "gt7endurance", ping
        # a release says which release it is, so that two downloads can be told apart
        named = os.environ.get("GITHUB_REF_NAME")
        assert not named or ping.get("build") == named, f"the build calls itself {ping.get('build')!r}, not {named!r}"
        assert b'name="gt7-local"' in get("/"), "the dashboard page is not being served"

        stream = urllib.request.urlopen(URL + "/events", timeout=30)
        hello = next_message(stream, "hello")
        assert hello["running_session"] is None and hello["by_itself"], hello
        # opened and left alone it looks for a console, and says so
        assert next_message(stream, "watching")["console"] is None
        # the guide and its walkthroughs are files beside the program: they have to be in it
        post("/command", {"cmd": "guide"})
        said = next_message(stream, "guide")
        assert said["text"] and said["walkthroughs"] and said["moments"]
        post("/command", {"cmd": "new", "ip": "127.0.0.1", "minutes": 1})
        state = next_message(stream, "state")
        assert state["session"]["status"] == "not_started", state["session"]
        post("/command", {"cmd": "end"})
        stream.close()
        assert os.path.exists(os.path.join(folder, "data", "sessions.db"))
        print(f"ok: version {ping['version']} {ping.get('build')}, kept awake by {state['link']['kept_awake']}")
    finally:
        app.terminate()
        app.wait(timeout=10)


if __name__ == "__main__":
    main()
