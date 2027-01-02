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

the folder keeps the name the app had before it was called sekka, so that nothing kept
there was lost by the renaming.

settings, all optional, as environment variables:

    GT7_DATA_DIR     keep the data somewhere else
    GT7_PORT         the port the dashboard is served on (8378)
    GT7_NO_BROWSER   set to 1 to not open the browser
    GT7_NO_UPDATE    set to 1 to not ask for a newer car and track list or a newer release
    GT7_NO_WINDOW    set to 1 to run without the small status window
    GT7_BY_HAND      set to 1 to start every session from the page, with nothing found
                     or followed by itself
"""

import asyncio
import json
import os
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from importlib.resources import files
from pathlib import Path

from gt7endurance import __build__, __version__, catalog, updates
from gt7endurance.tools.serve import Server
from gt7endurance.web.local import DEFAULT_PORT, PORT_ATTEMPTS, LocalServer

NAME = "Sekka"
# what the app was called first, and what its data folder is still called
KEPT_UNDER = "GT7 Endurance Tracker"
STOP_TIMEOUT_S = 5.0


def data_folder(platform: str = sys.platform, environ=os.environ, home: Path | None = None) -> Path:
    home = Path.home() if home is None else home
    if environ.get("GT7_DATA_DIR"):
        return Path(environ["GT7_DATA_DIR"]).expanduser()
    if platform == "darwin":
        return home / "Library" / "Application Support" / KEPT_UNDER
    if platform == "win32":
        return Path(environ.get("APPDATA") or home / "AppData" / "Roaming") / KEPT_UNDER
    return Path(environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "gt7-endurance-tracker"


def already_running(first_port: int, what: dict | None = None) -> str | None:
    """the address of a tracker already serving on this computer, if there is one. what, if
    given, is filled with what it says of itself: its version and its build."""
    for port in range(first_port, first_port + PORT_ATTEMPTS):
        url = f"http://127.0.0.1:{port}"
        try:
            with urllib.request.urlopen(f"{url}/ping", timeout=0.5) as response:
                said = json.load(response)
                if said.get("app") == "gt7endurance":
                    if what is not None:
                        what.update(said)
                    return url
        except (OSError, ValueError, urllib.error.URLError):
            continue
    return None


SAME, GONE, STAYS = "the same build", "it has quit", "it is still there"
MAKE_WAY_S = 10.0


def make_way(first_port: int, version: str = __version__, build: str = __build__,
             wait_s: float = MAKE_WAY_S) -> tuple[str | None, str | None]:
    """what to do about a tracker already running here: (its address, SAME, GONE or STAYS),
    or (None, None) when there is none.

    the same build started twice is shown again. another build is asked to quit
    so that this one can take its place: a session is kept across a quit, so
    nothing is lost. one too old to be asked stays, and the user is told.
    """
    what = {}
    url = already_running(first_port, what)
    if url is None:
        return None, None
    if (what.get("version"), what.get("build", "")) == (version, build):
        return url, SAME
    try:
        request = urllib.request.Request(f"{url}/quit", b"{}", {"Content-Type": "application/json"})
        urllib.request.urlopen(request, timeout=2).close()
    except (OSError, ValueError, urllib.error.URLError):
        return url, STAYS
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if already_running(first_port) is None:
            return url, GONE
        time.sleep(0.2)
    return url, STAYS


def tell(text: str) -> None:
    """say something to a user who has no console to read: a box, where there can be one."""
    say(text)
    if os.environ.get("GT7_NO_WINDOW") == "1":
        return
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showwarning(NAME, text)
        root.destroy()
    except Exception:
        pass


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
        # set when another copy of the app asks this one to quit
        self.quit_asked = threading.Event()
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

    def ask_for_updates(self) -> None:
        """ask, in the background, whether there is a newer car and track database, and
        whether a newer release of the app is out. the first is taken; the second is only
        said, on the page and in the small window."""
        def ask() -> None:
            outcome, detail = updates.check(self.folder)
            if outcome == updates.UPDATED and self._loop is not None and self.tracker is not None:
                self._loop.call_soon_threadsafe(self.tracker.emit, {
                    "type": "notice", "message": f"car and track list updated to {detail}"})
            newer = updates.release_check(self.folder, __build__)
            if newer is not None and self._loop is not None and self.tracker is not None:
                self._loop.call_soon_threadsafe(self.tracker.newer_release, newer)

        threading.Thread(target=ask, name="updates", daemon=True).start()

    def status(self) -> str:
        state = self.tracker.last_state if self.tracker is not None else None
        if state is None or self.tracker.session is None:
            follower = None if self.tracker is None else self.tracker.follower
            return "No session running" if follower is None else follower.words()
        link = {"connected": "receiving telemetry", "waiting": "waiting for the PS5",
                "stale": "telemetry interrupted", "disconnected": "no telemetry"}
        return f"Session running: {link.get(state['link']['status'], state['link']['status'])}"

    def newer(self) -> str:
        """a line for the small window when a newer release is out, or nothing."""
        update = None if self.tracker is None else self.tracker.update
        return "" if update is None else f"{update['tag']} is out: see the dashboard"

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
                           version=__version__, port=self.first_port, build=__build__,
                           quit=self.quit_asked.set)
        self.tracker = Server(self.folder, send=page.send,
                              by_itself=os.environ.get("GT7_BY_HAND") != "1")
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
    background, text, dim = "#000000", "#eefcff", "#7c929d"
    root.title(NAME)
    try:
        root.iconphoto(True, tk.PhotoImage(data=files("gt7endurance.web").joinpath("icon.png").read_bytes()))
    except Exception:
        pass
    root.geometry("400x190")
    root.resizable(False, False)
    root.configure(bg=background)
    tk.Label(root, text=NAME, bg=background, fg=text, font=("Helvetica", 16, "bold")).pack(pady=(16, 4))
    status = tk.Label(root, text="", bg=background, fg=dim, font=("Helvetica", 12))
    status.pack()
    # which download this is, so that two of them are never mistaken for each other
    tk.Label(root, text=f"{app.url}   {__build__ or 'version ' + __version__}", bg=background,
             fg=dim, font=("Helvetica", 11)).pack(pady=(2, 12))
    buttons = tk.Frame(root, bg=background)
    buttons.pack()
    tk.Button(buttons, text="Open dashboard", command=lambda: webbrowser.open(app.url),
              padx=10, pady=4, highlightbackground=background).grid(row=0, column=0, padx=6)
    tk.Button(buttons, text="Quit", command=root.destroy, padx=10, pady=4,
              highlightbackground=background).grid(row=0, column=1, padx=6)
    kept = "A running session is kept when you quit, and carries on next time."
    foot = tk.Label(root, text=kept, bg=background, fg=dim, font=("Helvetica", 10))
    foot.pack(pady=(12, 0))

    def refresh() -> None:
        if app.quit_asked.is_set():
            root.destroy()
            return
        status.config(text=app.status())
        # a newer release is said here too, for whoever has the page closed
        newer = app.newer()
        foot.config(text=newer or kept, fg=text if newer else dim)
        root.after(500, refresh)

    refresh()
    root.mainloop()
    return True


def main() -> None:
    port = int(os.environ.get("GT7_PORT") or DEFAULT_PORT)
    open_browser = os.environ.get("GT7_NO_BROWSER") != "1"

    running, outcome = make_way(port)
    if outcome == SAME:
        # started twice: show the one that is already there
        say(f"{NAME} is already running at {running}")
        if open_browser:
            webbrowser.open(running)
        return
    if outcome == STAYS:
        # an older copy that cannot be asked to quit: showing its page as if it were this one
        # is how a new download comes to look like the old
        tell(f"Another copy of {NAME} is still running, and it is not this one "
             f"({__version__}{' ' + __build__ if __build__ else ''}).\n\nClose it first: press "
             "Quit in its small window, or end Sekka (GT7EnduranceTracker, if it is from before "
             "the app was renamed) in Task Manager on Windows "
             "(Activity Monitor on a Mac). Then open this one again.\n\nA session that is "
             "running is kept, and carries on.")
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

    say(f"{NAME} {__version__}{' ' + __build__ if __build__ else ''}\ndashboard: {app.url}\ndata: {folder}\n"
        f"cars and tracks: revision {catalog.revision()}")
    if os.environ.get("GT7_NO_UPDATE") != "1":
        app.ask_for_updates()
    if open_browser:
        webbrowser.open(app.url)
    try:
        if os.environ.get("GT7_NO_WINDOW") == "1" or not show_window(app):
            say("press ctrl+c to quit")
            app.quit_asked.wait()
    except KeyboardInterrupt:
        pass
    finally:
        app.stop()


if __name__ == "__main__":
    main()
