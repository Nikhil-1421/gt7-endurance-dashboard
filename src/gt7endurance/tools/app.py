"""the tracker as an app of its own: start it and the dashboard opens in the browser.

    python -m gt7endurance

this is what the downloadable app runs. it starts the tracker, serves the
dashboard page to this computer only (web/local.py), opens it in the default
browser and stays running until it is quit. closing the browser tab does not
stop a session; opening the page again picks it up.

sessions and recordings are kept in the user's own data folder, not beside
the program:

    macos     ~/Library/Application Support/GT7 Endurance Tracker
    windows   %APPDATA%\\GT7 Endurance Tracker
    linux     ~/.local/share/gt7-endurance-tracker

settings, all optional, as environment variables:

    GT7_DATA_DIR     keep the data somewhere else
    GT7_PORT         the port the dashboard is served on (8378)
    GT7_NO_BROWSER   set to 1 to not open the browser
    GT7_NO_UPDATE    set to 1 to not ask for a newer car and track list
    GT7_NO_WINDOW    set to 1 to run without the small status window
"""

import asyncio
import json
import os
import sys
import threading
import traceback
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from gt7endurance import __version__, catalog, updates
from gt7endurance.tools.serve import Server
from gt7endurance.web.local import DEFAULT_PORT, PORT_ATTEMPTS, LocalServer

NAME = "GT7 Endurance Tracker"
STOP_TIMEOUT_S = 5.0


def data_folder(platform: str = sys.platform, environ=os.environ, home: Path | None = None) -> Path:
    home = Path.home() if home is None else home
    if environ.get("GT7_DATA_DIR"):
        return Path(environ["GT7_DATA_DIR"]).expanduser()
    if platform == "darwin":
        return home / "Library" / "Application Support" / NAME
    if platform == "win32":
        return Path(environ.get("APPDATA") or home / "AppData" / "Roaming") / NAME
    return Path(environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "gt7-endurance-tracker"


def already_running(first_port: int) -> str | None:
    """the address of a tracker already serving on this computer, if there is one."""
    for port in range(first_port, first_port + PORT_ATTEMPTS):
        url = f"http://127.0.0.1:{port}"
        try:
            with urllib.request.urlopen(f"{url}/ping", timeout=0.5) as response:
                if json.load(response).get("app") == "gt7endurance":
                    return url
        except (OSError, ValueError, urllib.error.URLError):
            continue
    return None


class App:
    """the tracker and its page, run on a loop of their own so a window can have the main thread."""

    def __init__(self, folder: Path, port: int):
        self.folder = folder
        self.first_port = port
        self.url: str | None = None
        self.error: str | None = None
        self.tracker: Server | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._stop: asyncio.Event | None = None
        self._thread = threading.Thread(target=self._run, name="tracker", daemon=True)

    def start(self) -> str | None:
        """start serving. returns the dashboard's address, or None with .error set."""
        self._thread.start()
        self._ready.wait()
        return self.url

    def stop(self) -> None:
        """close the session's files and let the computer sleep again."""
        if self._loop is not None and self._stop is not None:
            self._loop.call_soon_threadsafe(self._stop.set)
            self._thread.join(STOP_TIMEOUT_S)

    def update_catalog(self) -> None:
        """ask, in the background, whether there is a newer car and track database."""
        def ask() -> None:
            outcome, detail = updates.check(self.folder)
            if outcome == updates.UPDATED and self._loop is not None and self.tracker is not None:
                self._loop.call_soon_threadsafe(self.tracker.emit, {
                    "type": "notice", "message": f"car and track list updated to {detail}"})

        threading.Thread(target=ask, name="catalog-update", daemon=True).start()

    def status(self) -> str:
        state = self.tracker.last_state if self.tracker is not None else None
        if state is None or self.tracker.session is None:
            return "No session running"
        link = {"connected": "receiving telemetry", "waiting": "waiting for the PS5",
                "stale": "telemetry interrupted", "disconnected": "no telemetry"}
        return f"Session running: {link.get(state['link']['status'], state['link']['status'])}"

    def _run(self) -> None:
        try:
            asyncio.run(self._serve())
        except Exception:
            self.error = traceback.format_exc()
        finally:
            self._ready.set()

    async def _serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        page = LocalServer(hello=lambda: self.tracker.hello(),
                           command=lambda command: self.tracker.command(command),
                           find=lambda also: self.tracker.find(also),
                           version=__version__, port=self.first_port)
        self.tracker = Server(self.folder, send=page.send)
        if await page.start() is None:
            self.error = (f"no free port from {self.first_port} to "
                          f"{self.first_port + PORT_ATTEMPTS - 1} on this computer")
            return
        await self.tracker.start()
        self.url = page.url
        self._ready.set()
        try:
            await self._stop.wait()
        finally:
            await self.tracker.close()
            await page.stop()


def say(text: str) -> None:
    # a windowed build has no console to write to
    if sys.stdout is not None:
        print(text, flush=True)


def show_window(app: App) -> bool:
    """a small window to open the dashboard from and to quit with. false if there can be none."""
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception:
        return False
    background, text, dim = "#14161a", "#e8eaf0", "#8b93a7"
    root.title(NAME)
    root.geometry("400x190")
    root.resizable(False, False)
    root.configure(bg=background)
    tk.Label(root, text=NAME, bg=background, fg=text, font=("Helvetica", 16, "bold")).pack(pady=(16, 4))
    status = tk.Label(root, text="", bg=background, fg=dim, font=("Helvetica", 12))
    status.pack()
    tk.Label(root, text=app.url, bg=background, fg=dim, font=("Helvetica", 11)).pack(pady=(2, 12))
    buttons = tk.Frame(root, bg=background)
    buttons.pack()
    tk.Button(buttons, text="Open dashboard", command=lambda: webbrowser.open(app.url),
              padx=10, pady=4, highlightbackground=background).grid(row=0, column=0, padx=6)
    tk.Button(buttons, text="Quit", command=root.destroy, padx=10, pady=4,
              highlightbackground=background).grid(row=0, column=1, padx=6)
    tk.Label(root, text="A running session is kept when you quit, and carries on next time.",
             bg=background, fg=dim, font=("Helvetica", 10)).pack(pady=(12, 0))

    def refresh() -> None:
        status.config(text=app.status())
        root.after(1000, refresh)

    refresh()
    root.mainloop()
    return True


def main() -> None:
    port = int(os.environ.get("GT7_PORT") or DEFAULT_PORT)
    open_browser = os.environ.get("GT7_NO_BROWSER") != "1"

    running = already_running(port)
    if running is not None:
        # started twice: show the one that is already there
        say(f"{NAME} is already running at {running}")
        if open_browser:
            webbrowser.open(running)
        return

    folder = data_folder()
    folder.mkdir(parents=True, exist_ok=True)
    # a car and track database fetched earlier is used if it is newer than the bundled one
    catalog.use(folder / "catalog.json")
    app = App(folder, port)
    if app.start() is None:
        (folder / "error.log").write_text(app.error or "the tracker did not start")
        say(f"{NAME} could not start: {app.error}")
        sys.exit(1)

    say(f"{NAME} {__version__}\ndashboard: {app.url}\ndata: {folder}\n"
        f"cars and tracks: revision {catalog.revision()}")
    if os.environ.get("GT7_NO_UPDATE") != "1":
        app.update_catalog()
    if open_browser:
        webbrowser.open(app.url)
    try:
        if os.environ.get("GT7_NO_WINDOW") == "1" or not show_window(app):
            say("press ctrl+c to quit")
            threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        app.stop()


if __name__ == "__main__":
    main()
