"""the serve process end to end, driven the way the dashboard app drives it."""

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

ROOT = Path(__file__).parent.parent
ENV = {**os.environ, "PYTHONPATH": f"{ROOT / 'src'}{os.pathsep}{ROOT / 'tests'}"}


def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind(("0.0.0.0", port))
        except OSError:
            return False
    return True


class Serve:
    def __init__(self, cwd):
        self.process = subprocess.Popen(
            [sys.executable, "-m", "gt7endurance.tools.serve"], cwd=cwd, env=ENV, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def send(self, **command):
        self.process.stdin.write(json.dumps(command) + "\n")
        self.process.stdin.flush()

    def read(self, wanted, timeout=20.0):
        """next message for which wanted(message) is true."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = self.process.stdout.readline()
            if not line:
                raise AssertionError(f"serve exited: {self.process.stderr.read()}")
            message = json.loads(line)
            if wanted(message):
                return message
        raise AssertionError("no matching message in time")

    def close(self):
        self.process.stdin.close()
        return self.process.wait(timeout=10)


@pytest.mark.skipif(not (port_free(33739) and port_free(33740)),
                    reason="the telemetry ports are in use on this machine")
def test_serve_runs_a_session_from_commands_and_reports_state(tmp_path):
    console = subprocess.Popen([sys.executable, str(ROOT / "tests" / "fake_console.py"), "1"],
                               env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    serve = Serve(tmp_path)
    try:
        hello = serve.read(lambda m: m["type"] == "hello")
        assert hello["running_session"] is None

        serve.send(cmd="calc", id=1, pace_ms=1000)
        assert "no session is attached" in serve.read(lambda m: m["type"] == "error")["message"]

        serve.send(cmd="new", ip="127.0.0.1", minutes=1, compound="soft")
        assert "compound must be one of" in serve.read(lambda m: m["type"] == "error")["message"]
        serve.send(cmd="new", ip="127.0.0.1", minutes=1, settings={"refuel_lps": 0})
        assert "refuelling speed must be" in serve.read(lambda m: m["type"] == "error")["message"]
        serve.send(cmd="new", ip="127.0.0.1", minutes=1, planned_pit_losses_ms=[2000],
                   compound="RM", tyre_life={"RM": 25},
                   settings={"usable_tyres": ["RH", "RM", "RS"], "required_tyres": ["RH", "RM"],
                             "min_pit_stops": 1, "refuel_lps": 3, "tyre_wear": 8})
        armed = serve.read(lambda m: m["type"] == "state")
        assert armed["session"]["status"] == "not_started"
        assert [(s["compound"], s["name"], s["from_lap"], s["laps"])
                for s in armed["tyres"]["sets"]] == [("RM", "Racing Medium", 1, 0)]
        assert armed["tyres"]["current_set_id"] == armed["tyres"]["sets"][0]["id"]
        # the race settings come back as entered, with where the race stands against them
        assert armed["settings"] == {
            "usable_tyres": ["RH", "RM", "RS"], "required_tyres": ["RH", "RM"],
            "min_pit_stops": 1, "refuel_lps": 3.0, "stop_loss_ms": None, "tyre_wear": 8,
            "fuel_use": None, "start": None, "weather_method": None, "weather": None,
            "weather_blocks": [], "equal_conditions": None, "time_of_day": None,
            "time_multiplier": None}
        assert armed["rules"] == {
            "required": [{"compound": "RH", "name": "Racing Hard", "used": False},
                         {"compound": "RM", "name": "Racing Medium", "used": True}],
            "required_left": ["RH"], "min_pit_stops": 1, "stops_made": 0, "min_stops_left": 1}
        assert armed["tyres"]["life"] == {"RM": 25}
        assert armed["stop_model"] == {"base_ms": None, "measured": False, "refuel_lps": 3.0,
                                       "refuel_ms": 0}
        assert armed["session"]["remaining_ms"] is None

        state = serve.read(lambda m: m["type"] == "state" and len(m["laps"]) >= 3)
        assert state["session"]["status"] == "running"
        assert state["session"]["car"] == "AMG GT3 '20"
        assert state["link"]["status"] == "connected" and state["link"]["missed"] == 0
        assert [lap["number"] for lap in state["laps"][:3]] == [1, 2, 3]
        assert [lap["kind"] for lap in state["laps"][:3]] == ["start", "normal", "normal"]
        assert state["laps"][0]["counts_for_pace"] is False
        assert len(state["live"]["tyre_temps"]) == 4 and state["live"]["tyre_temps"][1] == 61.0
        tyres = state["laps"][1]["tyre_temps"]
        assert tyres["complete"] and tyres["average"][1:] == [61.0, 58.5, 59.0]
        assert 60.0 <= tyres["low"][0] <= tyres["average"][0] <= tyres["peak"][0] <= 80.0
        assert 900 < state["pace"]["rolling_ms"] < 1100
        projection = state["projection"]["at_pace"]
        assert projection["pit_loss_ms"] == 2000
        assert projection["laps_to_go"] == projection["laps_before_time_runs_out"] + 1
        assert projection["total_at_flag"] == len(state["laps"]) + projection["laps_to_go"]
        labels = [s["label"] for s in state["scenarios"]]
        assert labels[:4] == ["Rolling average", "Overall average", "Last lap", "Fastest lap"]
        # one more row for each compound that has counted laps
        assert len(labels) == 5 and labels[4].startswith("Racing Medium, last ")
        assert state["scenarios"][4]["compound"] == "RM"
        assert (state["projection"]["compound"], state["projection"]["pace_on_compound"]) == (
            "RM", True)

        # fuel use comes from the level at the end of each lap
        fuel = state["fuel"]
        assert 0 < fuel["lowest"] <= fuel["per_lap"] <= fuel["highest"] < 1
        assert fuel["laps_in_tank"] > 100 and fuel["short_by"] == 0
        assert fuel["last_lap"] > state["stint"]["final_lap"]
        # no fuel stop is needed, but the hards and one stop are still owed
        final_lap = state["stint"]["final_lap"]
        assert state["stint"]["fuel_stops"] == 0
        # a 25-lap tyre life asks for stops as well
        assert state["stint"]["stops_needed"] == max(1, state["stint"]["tyre_stops"])
        assert state["stint"]["next_stop"]["by_lap"] <= final_lap - 1
        assert state["session"]["capture_file"].endswith(".gt7cap")

        # the same state is served, read-only, for a phone on the network
        share = state["share"]
        assert share["url"] == f"http://127.0.0.1:{share['port']}" and hello["share_port"] == share["port"]
        with urllib.request.urlopen(share["url"] + "/state", timeout=5) as response:
            shared = json.loads(response.read())
        assert shared["state"]["session"]["id"] == state["session"]["id"]
        assert len(shared["state"]["laps"]) >= 3 and shared["seq"] > 0
        with urllib.request.urlopen(share["url"] + "/", timeout=5) as response:
            assert b"Laps to go" in response.read()

        serve.send(cmd="calc", id=7, pace_ms=2000, laps=10, pit_losses_ms=[])
        reply = serve.read(lambda m: m["type"] == "reply")
        assert reply["id"] == 7 and reply["pit_loss_ms"] == 0
        assert reply["at_pace"]["pace_ms"] == 2000
        assert 10 <= reply["at_pace"]["laps_to_go"] <= 30
        assert (reply["for_laps"]["pace_to_count_at_flag_under_ms"]
                > reply["for_laps"]["pace_to_complete_before_time_runs_out_ms"])

        lap_id = state["laps"][1]["id"]
        serve.send(cmd="mark", lap_id=lap_id, kind="pit", reason="test")
        marked = serve.read(lambda m: m["type"] == "state"
                            and any(l["id"] == lap_id and l["kind"] == "pit" for l in m["laps"]))
        assert next(l for l in marked["laps"] if l["id"] == lap_id)["counts_for_pace"] is False

        serve.send(cmd="pit", duration_ms=1900)
        after_pit = serve.read(lambda m: m["type"] == "state" and m["pit_stops"])
        assert after_pit["planned_pit_losses_remaining_ms"] == []

        # settings can be corrected while the session runs
        serve.send(cmd="settings", settings={"required_tyres": ["RH", "RM"], "refuel_lps": 5},
                   tyre_life={"RM": None, "RH": 30})
        corrected = serve.read(lambda m: m["type"] == "state" and m["settings"]["refuel_lps"] == 5)
        assert corrected["settings"]["usable_tyres"] == [] and corrected["tyres"]["life"] == {"RH": 30}
        assert corrected["rules"]["min_pit_stops"] == 0
        serve.send(cmd="settings", settings={"required_tyres": ["nope"]})
        assert "is not one of" in serve.read(lambda m: m["type"] == "error")["message"]

        # the compound is what the driver says it is, from the lap they say
        assert {lap["compound"] for lap in state["laps"]} == {"RM"}
        serve.send(cmd="tyres", compound="RH", from_lap=3)
        changed = serve.read(lambda m: m["type"] == "state" and len(m["tyres"]["sets"]) == 2
                             and len(m["laps"]) >= 5)
        assert [lap["compound"] for lap in changed["laps"][:3]] == ["RM", "RM", "RH"]
        medium, hard = changed["tyres"]["sets"]
        assert (medium["laps"], hard["from_lap"], hard["name"]) == (2, 3, "Racing Hard")
        assert hard["laps"] == len(changed["laps"]) - 2 and hard["fastest_ms"] is not None
        assert hard["average_temps"][1:] == [61.0, 58.5, 59.0]
        assert changed["tyres"]["current_set_id"] == hard["id"]
        assert changed["tyres"]["lap_in_progress"] >= len(changed["laps"])

        # with no lap given it counts from this lap or the next, by how far round the car is
        assert changed["tyres"]["next_from_lap"] - changed["tyres"]["lap_in_progress"] in (0, 1)
        serve.send(cmd="tyres", compound="RS")
        fitted_now = serve.read(lambda m: m["type"] == "state" and len(m["tyres"]["sets"]) == 3)
        soft = fitted_now["tyres"]["sets"][2]
        assert soft["compound"] == "RS" and soft["from_lap"] > 3

        # the phone page can change the tyres and nothing else
        def phone(command):
            request = urllib.request.Request(
                share["url"] + "/action", json.dumps(command).encode(),
                {"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=5) as response:
                    return json.loads(response.read())
            except urllib.error.HTTPError as refused:
                return json.loads(refused.read())

        assert phone({"cmd": "end"}) == {
            "ok": False, "error": "only the tyres can be changed from a phone"}
        assert phone({"cmd": "tyres", "compound": "soft"})["ok"] is False
        assert phone({"cmd": "tyres", "compound": "IM", "from_lap": 2}) == {"ok": True, "error": None}
        wet = serve.read(lambda m: m["type"] == "state"
                         and any(s["compound"] == "IM" for s in m["tyres"]["sets"]))
        inter = next(s for s in wet["tyres"]["sets"] if s["compound"] == "IM")
        assert phone({"cmd": "tyres_remove", "tyre_set_id": inter["id"]})["ok"] is True
        serve.read(lambda m: m["type"] == "state"
                   and not any(s["compound"] == "IM" for s in m["tyres"]["sets"]))

        serve.send(cmd="tyres_move", tyre_set_id=hard["id"], from_lap=2)
        moved = serve.read(lambda m: m["type"] == "state" and any(
            s["id"] == hard["id"] and s["from_lap"] == 2 for s in m["tyres"]["sets"]))
        assert [lap["compound"] for lap in moved["laps"][:3]] == ["RM", "RH", "RH"]
        serve.send(cmd="tyres_move", tyre_set_id=hard["id"], from_lap=1)
        assert "already entered from lap 1" in serve.read(lambda m: m["type"] == "error")["message"]
        serve.send(cmd="tyres_remove", tyre_set_id=soft["id"])
        removed = serve.read(lambda m: m["type"] == "state" and len(m["tyres"]["sets"]) == 2)
        assert removed["tyres"]["current_set_id"] == hard["id"]
        serve.send(cmd="tyres", compound="RS", from_lap=10_000)
        assert "tyres can be fitted from lap" in serve.read(lambda m: m["type"] == "error")["message"]
        serve.send(cmd="tyres_remove", tyre_set_id=999_999)
        assert "not in this session" in serve.read(lambda m: m["type"] == "error")["message"]

        # a tyre life in laps turns into a lap to change by
        serve.send(cmd="tyre_life", compound="RH", laps=4)
        lived = serve.read(lambda m: m["type"] == "state" and m["tyres"]["life_laps"] == 4)
        assert lived["tyres"]["life"] == {"RH": 4}
        assert lived["tyres"]["last_lap"] == 2 + 4 - 1
        assert lived["tyres"]["laps_after_this"] == 5 - lived["tyres"]["lap_in_progress"]
        assert lived["stint"]["tyre_stops"] >= 1 and lived["stint"]["stops_needed"] >= 1
        # the laps either side of the change to hards no longer count for pace
        assert [(l["at_stop"], l["counts_for_pace"]) for l in lived["laps"][:3]] == [
            (True, False), (True, False), (False, True)]
        # that tyre change is a stop, and what it cost is measured from its two laps
        (stop,) = lived["stops"]
        assert (stop["lap"], stop["seen"], stop["compound"]) == (2, False, "RH")
        assert stop["loss_ms"] is not None and lived["stop_loss_ms"] is None
        assert lived["projection"]["stops_included"] == 0
        assert lived["tyres"]["unassigned_change_lap"] is None

        # race time on each set, and the stint on the car now with how its pace has moved
        medium, hard = lived["tyres"]["sets"]
        assert medium["time_ms"] > 0 and hard["time_ms"] > 0
        assert [(s["compound"], s["from_lap"], s["current"]) for s in lived["stints"]] == [
            ("RM", 1, False), ("RH", 2, True)]
        assert [s["time_ms"] for s in lived["stints"]] == [medium["time_ms"], hard["time_ms"]]
        delta = lived["stint_delta"]
        assert (delta["compound"], delta["from_lap"]) == ("RH", 2)
        assert [lap["lap"] for lap in delta["laps"]] == list(range(2, len(lived["laps"]) + 1))
        assert all(len(lap["cells"]) == delta["sectors"] for lap in delta["laps"] if lap["cells"])
        # no calibrated layout was driven, so the sectors are the tracker's own
        assert delta["groups"] == [] and lived["sector_times"] is None
        assert set(lived["tyres"]) >= {"suggested_life"} and lived["live"]["in_pit"] is False
        assert lived["session"]["track_candidates"] == []
        # fuel to the flag: what one more lap would take is never less than what the flag takes
        fuel = lived["fuel"]
        assert fuel["target_per_lap"] is not None and fuel["needed_one_more"] >= fuel["needed_to_flag"]
        # looking for consoles: nothing on this machine answers, and the tracker carries on.
        # a receiver holds the telemetry port, so the game is not asked
        assert lived["link"]["console"] == "127.0.0.1"
        # asked for both packets, the stand-in console sends the one asked for last
        assert (lived["link"]["packet"], lived["link"]["asking"]) == ("C", "C")
        # every lap seen from its start has its trace, and one can be fetched whole
        assert all(l["traced"] for l in lived["laps"])
        asked = lived["laps"][-1]
        serve.send(cmd="trace", lap_id=asked["id"], id="t1")
        trace = serve.read(lambda m: m["type"] == "trace")
        assert (trace["id"], trace["lap"], trace["missed"]) == ("t1", asked["number"], 0)
        assert len(set(map(len, trace["columns"].values()))) == 1
        assert trace["columns"]["ticks"][0] == 0 and len(trace["columns"]["x"]) > 30
        serve.send(cmd="trace", lap_id=10_000)
        assert "there is no lap" in serve.read(lambda m: m["type"] == "error")["message"]
        # the lap in progress is set against the fastest lap that counts
        assert lived["delta"]["reference"]["lap"] >= 2
        # a state sent on the very packet a lap ends has no figure yet
        serve.read(lambda m: m["type"] == "state" and (m["delta"] or {}).get("behind_ms") is not None)
        serve.send(cmd="discover")
        found = serve.read(lambda m: m["type"] == "consoles")
        assert (found["current"], found["asked_for_telemetry"]) == ("127.0.0.1", False)
        assert found["pick"] is None or found["pick"] in [c["address"] for c in found["consoles"]]
        serve.send(cmd="console", ip="not an address")
        assert "four numbers" in serve.read(lambda m: m["type"] == "error")["message"]
        # pointed at an address with no console the link goes quiet; pointed back, it returns
        serve.send(cmd="console", ip="127.0.0.2")
        assert serve.read(lambda m: m["type"] == "notice" and "127.0.0.2" in m["message"])
        quiet = serve.read(lambda m: m["type"] == "state" and m["link"]["console"] == "127.0.0.2"
                           and m["link"]["status"] != "connected")
        assert len(quiet["laps"]) >= len(lived["laps"])
        serve.send(cmd="console", ip="127.0.0.1")
        back = serve.read(lambda m: m["type"] == "state" and m["link"]["console"] == "127.0.0.1"
                          and m["link"]["status"] == "connected")
        recorded = {(lap["run"], lap["number"]) for lap in back["laps"]}
        assert {(lap["run"], lap["number"]) for lap in lived["laps"]} <= recorded
        assert len(recorded) == len(back["laps"])

        serve.send(cmd="track", track_id=999_999)
        assert "no track with id" in serve.read(lambda m: m["type"] == "error")["message"]
        serve.send(cmd="track", track_id=454)
        named = serve.read(lambda m: m["type"] == "state" and m["session"]["track"] is not None)
        assert named["session"]["track"] == "24 Heures du Mans Racing Circuit"

        serve.send(cmd="tyre_life", compound="RH", laps=None)
        serve.read(lambda m: m["type"] == "state" and m["tyres"]["life"] == {})
        serve.send(cmd="tyre_life", compound="RH", laps=0)
        assert "between 1 and 999" in serve.read(lambda m: m["type"] == "error")["message"]

        serve.send(cmd="mark", lap_id=999_999, kind="pit")
        assert "there is no lap 999999" in serve.read(lambda m: m["type"] == "error")["message"]
        serve.send(cmd="launch")
        assert "unknown command" in serve.read(lambda m: m["type"] == "error")["message"]

        assert serve.close() == 0
    finally:
        serve.process.kill()

    # the session was left running: a new process finds it and carries on
    again = Serve(tmp_path)
    try:
        hello = again.read(lambda m: m["type"] == "hello")
        assert hello["running_session"]["car"] == "AMG GT3 '20"
        again.send(cmd="resume", ip="127.0.0.1")
        resumed = again.read(lambda m: m["type"] == "state")
        assert resumed["session"]["status"] == "running"
        assert len(resumed["laps"]) >= 3
        assert resumed["laps"][1]["kind"] == "pit"
        assert [s["compound"] for s in resumed["tyres"]["sets"]] == ["RM", "RH"]

        again.send(cmd="end")
        ended = again.read(lambda m: m["type"] == "state" and m["session"]["status"] == "ended")
        assert ended["session"]["remaining_ms"] is not None
        again.read(lambda m: m["type"] == "notice" and m["message"] == "session ended")
        assert again.close() == 0
    finally:
        again.process.kill()
        console.kill()

    final = Serve(tmp_path)
    try:
        assert final.read(lambda m: m["type"] == "hello")["running_session"] is None
        assert final.close() == 0
    finally:
        final.process.kill()


def test_a_newer_release_is_told_to_open_pages_and_to_later_ones(tmp_path):
    from test_game_modes import rig
    server, said, send, time = rig(tmp_path)
    assert server.hello()["update"] is None
    newer = {"tag": "v0.3.0-b16", "have": "v0.3.0-b15", "published": "2027-01-09T20:00:00+00:00",
             "page": "https://github.com/Nikhil-1421/gt7-endurance-dashboard/releases/tag/v0.3.0-b16",
             "download": None, "file": None}
    server.newer_release(newer)
    assert said[-1] == {"type": "update", "update": newer}
    assert server.hello()["update"] == newer
