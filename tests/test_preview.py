"""the design preview is the dashboard page itself, started with no tracker."""

import json
import sys
from importlib.resources import files
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))

import preview  # noqa: E402


def test_the_preview_is_the_page_with_its_screens_named(tmp_path):
    page_at, data_at = preview.build(tmp_path)
    page, data = page_at.read_text("utf-8"), json.loads(data_at.read_text("utf-8"))
    app = files("gt7endurance.web").joinpath("dashboard.html").read_text(encoding="utf-8")
    # the app's page is all there but for the line that asks for the whole computer
    assert "claude-artifacts-manifest" in app and "claude-artifacts-manifest" not in page
    body = app.split("<body>")[1].split("</body>")[0]
    assert body in page
    # the looks are laid over it and are not in the app
    assert all(f'html[data-look="{look}"]' in page and f'data-look="{look}"' not in app
               for look, _ in preview.LOOKS if look)
    # and each way of drawing the name has its rule
    assert all(f'html[data-word="{word}"]' in page for word, _ in preview.WORDS)
    # the first accent is the look's own; each other one has its rule
    assert all(f'[data-accent="{accent}"]' in page for accent, _ in preview.ACCENTS[1:])
    assert '<script>window.GT7_PREVIEW = "preview-data.json";</script>' in page
    assert f"<title>{preview.TITLE}</title>" in page and 'name="claude:search"' in page
    assert len(preview.SEARCH) < 600
    # every screen has a name fit for an address, and a moment that was recorded
    names = [name for name, _, _ in preview.SCREENS]
    assert len(set(names)) == len(names) and all(name.replace("-", "").isalnum() for name in names)
    moments = data["guide"]["moments"]
    assert all(how["moment"] in moments for _, _, how in preview.SCREENS if "moment" in how)
    assert data["guide"]["text"].startswith("#") and data["guide"]["walkthroughs"]


def test_what_the_preview_lays_over_a_screen_is_what_the_tracker_would_say(tmp_path):
    from gt7endurance.tracking.settings import parse
    state = json.loads(preview.build(tmp_path)[1].read_text("utf-8"))["guide"]["moments"]["laps"]["state"]
    # the rain laid over a screen has the keys the tracker's own weather has
    assert preview.RAIN.keys() == state["weather"].keys()
    for kept in preview.SAVED:
        parse(kept["settings"])
    from gt7endurance import updates
    assert preview.UPDATE.keys() == updates.newer_release(
        [{"tag": "a", "published": "2027-01-01T00:00:00+00:00", "page": "p", "downloads": {}},
         {"tag": "b", "published": "2027-01-02T00:00:00+00:00", "page": "p", "downloads": {}}],
        "a", "linux").keys()
