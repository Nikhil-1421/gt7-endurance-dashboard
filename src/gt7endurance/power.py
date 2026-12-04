"""keep the computer awake while a race is being tracked.

a computer left alone beside a rig for hours goes to sleep by itself, and a
sleeping computer receives nothing. each system has its own way of being
asked not to: a helper program on macos and linux, a call on windows. the
request is tied to this process, so it ends when the tracker does.

this stops the computer sleeping because it is idle. closing a laptop's lid
still puts it to sleep.
"""

import os
import shutil
import subprocess
import sys

MAC = "caffeinate"
LINUX = "systemd-inhibit"
WINDOWS = "windows"

# windows: keep this request until told otherwise, the system awake, the display on
_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_ES_DISPLAY_REQUIRED = 0x00000002


def _windows_state(flags: int) -> bool:
    import ctypes
    return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))


class KeepAwake:
    def __init__(self, platform: str = sys.platform, which=shutil.which, popen=subprocess.Popen,
                 windows_state=_windows_state):
        self.platform = platform
        self._which = which
        self._popen = popen
        self._windows_state = windows_state
        self._helper = None
        self._how: str | None = None

    @property
    def how(self) -> str | None:
        """how the computer is being kept awake; None when it is not."""
        if self._helper is not None and self._helper.poll() is not None:
            # the helper has gone, and its request with it
            self._helper, self._how = None, None
        return self._how

    def hold(self) -> str | None:
        """ask the system not to sleep. returns how, or None when there is no way to ask."""
        if self.how is not None:
            return self.how
        try:
            if self.platform == "darwin" and self._which(MAC):
                # idle sleep and display sleep, for as long as this process lives
                self._helper = self._popen([MAC, "-d", "-i", "-w", str(os.getpid())])
                self._how = MAC
            elif self.platform == "win32":
                if self._windows_state(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED | _ES_DISPLAY_REQUIRED):
                    self._how = WINDOWS
            elif self.platform.startswith("linux") and self._which(LINUX):
                self._helper = self._popen(
                    [LINUX, "--what=idle:sleep", "--who=gt7endurance",
                     "--why=tracking a race", "sleep", "infinity"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self._how = LINUX
        except OSError:
            self._helper, self._how = None, None
        return self._how

    def release(self) -> None:
        if self._how == WINDOWS:
            self._windows_state(_ES_CONTINUOUS)
        if self._helper is not None:
            self._helper.terminate()
        self._helper, self._how = None, None
