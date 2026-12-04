from gt7endurance.power import KeepAwake


class Helper:
    def __init__(self, command, **options):
        self.command = command
        self.terminated = False
        self.exited = None

    def poll(self):
        return self.exited

    def terminate(self):
        self.terminated = True


def keeper(platform, installed=(), windows_ok=True):
    started, states = [], []

    def popen(command, **options):
        started.append(Helper(command, **options))
        return started[-1]

    def windows_state(flags):
        states.append(flags)
        return windows_ok

    awake = KeepAwake(platform, lambda name: name if name in installed else None, popen,
                      windows_state)
    return awake, started, states


def test_a_mac_is_kept_awake_by_caffeinate_for_as_long_as_the_tracker_lives():
    awake, started, _ = keeper("darwin", installed=("caffeinate",))
    assert awake.hold() == "caffeinate"
    (helper,) = started
    assert helper.command[:3] == ["caffeinate", "-d", "-i"] and helper.command[3] == "-w"
    # asking twice starts nothing more
    assert awake.hold() == "caffeinate" and len(started) == 1
    awake.release()
    assert helper.terminated and awake.how is None


def test_windows_is_asked_directly_and_let_go_afterwards():
    awake, started, states = keeper("win32")
    assert awake.hold() == "windows" and started == []
    awake.release()
    assert states == [0x80000003, 0x80000000]


def test_linux_uses_systemd_inhibit_when_it_is_there():
    awake, started, _ = keeper("linux", installed=("systemd-inhibit",))
    assert awake.hold() == "systemd-inhibit"
    assert started[0].command[-2:] == ["sleep", "infinity"]


def test_with_no_way_to_ask_it_says_so_rather_than_pretend():
    for platform, installed in (("darwin", ()), ("linux", ()), ("sunos5", ("caffeinate",))):
        awake, started, _ = keeper(platform, installed)
        assert awake.hold() is None and awake.how is None and started == []
    awake, _, _ = keeper("win32", windows_ok=False)
    assert awake.hold() is None
    # letting go of nothing is harmless
    awake.release()


def test_a_helper_that_cannot_be_started_is_not_reported_as_holding():
    def popen(command, **options):
        raise OSError("no such file")

    awake = KeepAwake("darwin", lambda name: name, popen)
    assert awake.hold() is None


def test_a_helper_that_has_stopped_is_no_longer_counted_as_holding():
    awake, started, _ = keeper("linux", installed=("systemd-inhibit",))
    assert awake.hold() == "systemd-inhibit"
    # no session bus to talk to, say: the helper exits at once
    started[0].exited = 1
    assert awake.how is None
    # and asking again tries again
    assert awake.hold() == "systemd-inhibit" and len(started) == 2
