"""the user guide and the walkthroughs, held to the page they are about."""

import asyncio
import json
import re
from importlib.resources import files

import pytest

from gt7endurance.tools import serve
from gt7endurance.telemetry.capture import CaptureReader
from test_follow import PS5, Net
from test_game_modes import IN_THE_ROOM

WEB = files("gt7endurance.web")
PAGE = WEB.joinpath("dashboard.html").read_text(encoding="utf-8")
GUIDE = WEB.joinpath("guide.md").read_text(encoding="utf-8")
WALKS = json.loads(WEB.joinpath("walkthroughs.json").read_text(encoding="utf-8"))
MOMENTS = json.loads(WEB.joinpath("walkthrough_states.json").read_text(encoding="utf-8"))
# what is on the page before any script has run
MARKUP = re.sub(r"<script.*?</script>", "", PAGE, flags=re.S)
IDS = set(re.findall(r'\bid="([^"]+)"', MARKUP))
WIDGETS = set(re.findall(r'data-w="([^"]+)"', MARKUP))
ABOUT = [name for line in re.findall(r"<!-- about: (.+?) -->", GUIDE) for name in line.split()]
STEPS = [(walk["id"], number, step) for walk in WALKS for number, step in enumerate(walk["steps"])]


def moment(name):
    kept = MOMENTS[name]
    return {**(moment(kept["after"]) if "after" in kept else {}), **kept["state"]}


def test_every_widget_and_button_has_its_place_in_the_guide():
    buttons = set(re.findall(r'<button[^>]*\bid="([^"]+)"', MARKUP))
    assert buttons and WIDGETS
    assert (buttons | WIDGETS) - set(ABOUT) == set()


def test_the_guide_explains_nothing_that_is_not_there_and_nothing_twice():
    assert set(ABOUT) - IDS - WIDGETS == set()
    assert len(ABOUT) == len(set(ABOUT))


def test_every_note_in_the_guide_is_followed_by_its_heading():
    lines = [line for line in GUIDE.split("\n")]
    for number, line in enumerate(lines):
        if line.startswith("<!--"):
            assert re.fullmatch(r"<!-- (about|show): .+ -->", line), line
            assert re.match(r"(#{2,3} |<!-- )", lines[number + 1]), line


def test_the_phone_reads_a_photograph_of_the_tyres_exactly_as_the_dashboard_does():
    def reader(page):
        text = WEB.joinpath(page).read_text(encoding="utf-8")
        return text[text.index("// tyre reader: begin"):text.index("// tyre reader: end")]

    assert "function readTyres(img)" in reader("dashboard.html")
    assert reader("dashboard.html") == reader("phone.html")


def test_every_walkthrough_is_offered_in_the_guide_and_every_offer_is_one():
    offered = re.findall(r"<!-- show: (.+?) -->", GUIDE)
    assert sorted(offered) == sorted(walk["id"] for walk in WALKS)


@pytest.mark.parametrize("walk, number, step", STEPS, ids=[f"{w}-{n + 1}" for w, n, _ in STEPS])
def test_a_step_points_at_the_page_and_shows_a_moment_there_is(walk, number, step):
    named = [step["at"], *(step.get("needs") or {}).values(),
             *[value for key, value in (step.get("do") or {}).items() if key in ("press", "use", "grab")]]
    for selector in named:
        ids, widgets = re.findall(r"#([\w-]+)", selector), re.findall(r'data-w="(\w+)"', selector)
        assert ids or widgets, selector
        assert set(ids) <= IDS and set(widgets) <= WIDGETS, selector
    shown = [step["show"], *step.get("play", [])]
    for show in shown:
        assert "status" in show["watching"] if isinstance(show, dict) else show in MOMENTS
    if "do" in step:
        # something not asked for is answered with what is
        assert step["do"]["hint"] and ("expect" in step["do"] or "press" in step["do"] or "stored" in step["do"])
        if "expect" in step["do"]:
            assert hasattr(serve.Server, f"cmd_{step['do']['expect']['cmd']}")


def test_the_moments_have_the_shape_of_what_the_tracker_says_now(tmp_path):
    async def scenario():
        net = Net(tmp_path, consoles=[PS5])
        await net.step()
        net.send([data for _, data in CaptureReader(IN_THE_ROOM)])
        return json.loads(json.dumps(net.server.state()))

    now = asyncio.run(scenario())
    again = "run packaging/walkthrough_states.py again: a state has changed"
    for name in MOMENTS:
        kept = moment(name)
        assert kept.keys() == now.keys(), again
        for part in ("session", "link", "settings", "tyres"):
            assert kept[part].keys() == now[part].keys(), f"{again} ({part})"


def test_the_moments_say_nothing_of_the_network_they_were_recorded_on():
    text = json.dumps(MOMENTS)
    assert set(re.findall(r"\b\d+\.\d+\.\d+\.\d+\b", text)) == {"192.168.1.42", "192.168.1.20"}


def test_the_moments_are_where_the_walkthroughs_say_they_are():
    laps, grid, race = moment("laps"), moment("grid"), moment("race")
    assert laps["session"]["warm_up"] and len(laps["laps"]) == 3 and not laps["tyres"]["sets"]
    # the length is still to be given: that is what the step asks for
    assert grid["session"]["on_grid"] and grid["session"]["duration_ms"] is None
    assert race["session"]["duration_ms"] == 40 * 60_000 and len(race["laps"]) == 9
    assert moment("out")["delta"] is None and moment("softs")["delta"]["reference"]["compound"] == "RS"


def test_the_figures_the_pit_stop_walkthrough_names_are_the_recordings():
    fuel = moment("pits")["stop_now"]["fuel"]
    assert (round(fuel["leave_with"]), round(fuel["tank"])) == (57, 43)
    # green at the fourth filling, and eight litres over by the end
    assert [moment(f"fuel_{n}")["stop_now"]["fuel"]["add"] == 0 for n in range(1, 6)] == [False, False, False, True, True]
    softs = next(c for c in moment("practice")["practice"]["compounds"] if c["compound"] == "RS")
    assert softs["suggested"]["laps"] == 7


def test_the_tracker_hands_over_the_guide(tmp_path):
    said = []
    server = serve.Server(tmp_path, send=said.append)
    asyncio.run(server.cmd_guide({"cmd": "guide"}))
    (message,) = said
    assert message["type"] == "guide" and message["text"].startswith("# User guide")
    assert len(message["walkthroughs"]) == len(WALKS) and message["moments"].keys() == MOMENTS.keys()
