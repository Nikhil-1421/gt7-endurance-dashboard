"""build the design preview: the dashboard page itself, with no tracker behind it.

    python packaging/preview.py [folder]

writes index.html and preview-data.json to the folder (preview/ beside the repository by
default). the page is src/gt7endurance/web/dashboard.html unchanged but for two things put
in: a line that names the data file, which makes the page start as a preview, and a strip
along the foot to choose the screen. every screen is drawn from the moments of the race of
2026-12-07 that the walkthroughs use (web/walkthrough_states.json), so what is looked at is
the real page showing what the tracker really said. it is for looking at the design and
deciding on it: nothing pressed is kept or sent. the two files are published together as a
claude artifact, again after each change to the page.
"""

import json
import sys
from importlib.resources import files
from pathlib import Path

from gt7endurance.tracking import weather

TITLE = "Sekka design preview"
SEARCH = ("A preview of Sekka, a race tracker for Gran Turismo 7, for deciding on its design. It "
          "shows the real pages of the app, filled from a recorded race, with a strip at the foot "
          "to move between screens and to switch between the look it has now and the new one, "
          "blue lines of light on black, and the name as a racing name. "
          "Nothing pressed is kept or sent.")

# the screens, in the order a driver meets them: its name in the address, what it is called,
# and how the page is asked for it. a moment is one of web/walkthrough_states.json
SCREENS = [
    ("opening", "Opening page: ready", {"watching": "ready"}),
    ("opening-looking", "Opening page: no PlayStation found", {"watching": "none"}),
    ("opening-silent", "Opening page: PS5 found, game not running", {"watching": "silent"}),
    ("by-hand", "Set up by hand", {"by_hand": True}),
    ("laps", "Laps, no race on", {"moment": "laps"}),
    ("laps-tyres", "Laps, tyres chosen", {"moment": "laps_tyres"}),
    ("grid", "On the grid", {"moment": "grid"}),
    ("race", "Race, lap 10", {"moment": "race"}),
    ("before-stop", "Race, the lap before the stop", {"moment": "before_stop"}),
    ("pit-stop", "Pit stop: entering the pits", {"moment": "pits"}),
    ("pit-stop-fuel", "Pit stop: refuelling", {"moment": "fuel_3"}),
    ("after-stop", "Race, after the stop", {"moment": "softs"}),
    ("practice", "Practice", {"moment": "practice"}),
    ("practice-life", "Practice, a stint length set", {"moment": "practice_life"}),
]

# the look being settled (packaging/looks.css) beside the app as it is, the faces it is set
# in, and the name as it is drawn
LOOKS = [("", "As it is now"), ("lightning", "Lightning")]
NAME = "Sekka"
FONTS = ("https://fonts.googleapis.com/css2?family=Michroma&family=Oxanium:wght@400;500;600;700;800"
         "&family=Exo+2:wght@400;500;600&family=Reggae+One&display=swap")


# the name is one drawing: the word in reggae one, leaned, lowered and widened, with streaks
# trailing off the s. the streaks come in two sheaves, off the shoulder of the s and off its
# foot. a sheaf is the points on the s's own outline where its streaks part (height, then
# how far in the outline is there, in hundredths of the letter height, measured from the
# glyph) and how far back each streak's tip trails. neighbouring streaks meet exactly on the
# outline, so the gap between them closes to a point there and the s keeps its shape
SHEAVES = [([(80, 30.5), (72.25, 15.2), (62.75, 8.7), (53.25, 7.9), (45.5, 13.6)], [-28, -74, -108, -77]),
           ([(18.5, 5.6), (10.5, 11.6), (4.8, 18.3), (0, 27.5)], [-45, -63, -25])]
WORD_BOX = (-114, -80, 524, 84)


def streak(upper, lower, tip):
    """one streak as a path: from its tip it swells until it meets its neighbours on the s"""
    (top, top_in), (foot, foot_in) = upper, lower
    middle, inside = -(top + foot) / 2, max(top_in, foot_in) + 5
    top_in, foot_in = top_in + 1, foot_in + 1

    def edge(height, end):
        reach = end - tip
        return f"{tip + 0.5 * reach:g} {middle:g} {end - 0.25 * reach:g} {-height:g} {end:g} {-height:g}"

    back = edge(foot, foot_in).split(" ")
    back = f"{back[2]} {back[3]} {back[0]} {back[1]} {tip:g} {middle:g}"
    return f"M{tip:g} {middle:g}C{edge(top, top_in)}L{inside:g} {middle:g}L{foot_in:g} {-foot:g}C{back}Z"


WORD = ('<svg id="pv-word" viewBox="{} {} {} {}" role="img" aria-label="Sekka">'.format(*WORD_BOX)
        + '<defs><linearGradient id="pv-fade"><stop offset="0" stop-color="currentColor" stop-opacity="0"/>'
        '<stop offset="0.55" stop-color="currentColor"/></linearGradient></defs>'
        '<g transform="skewX(-20) scale(1.2 0.9)"><g fill="url(#pv-fade)">'
        + "".join(f'<path d="{streak(outline[i], outline[i + 1], tip)}"/>'
                  for outline, tips in SHEAVES for i, tip in enumerate(tips))
        + '</g><text font-size="100" letter-spacing="-2" fill="currentColor">Sekka</text></g></svg>')

# things laid over a screen to see the parts that show only sometimes
RAIN = {"now": {"code": "R03", "words": weather.WEATHER["R03"], "surface": weather.WET},
        "block": None, "blocks": 0, "next": None, "surface": weather.WET, "rain": True,
        "offered": list(weather.WEATHER), "times": list(weather.TIMES), "against": []}
SAVED = [{"name": "Friday sprint", "race_laps": 5, "duration_ms": None, "track": None,
          "tyre_life": {}, "settings": {"usable_tyres": ["RM", "RS"], "tyre_wear": 5}},
         {"name": "League forty", "race_laps": None, "duration_ms": 2_400_000,
          "track": "Autodromo de Interlagos", "tyre_life": {"RM": 18},
          "settings": {"usable_tyres": ["RM", "RS"], "required_tyres": ["RM", "RS"],
                       "min_pit_stops": 1, "weather": "S01", "time_multiplier": 6}}]
UPDATE = {"tag": "v0.3.0-b17", "have": "v0.3.0-b16", "published": "2027-01-09T20:00:00+00:00",
          "page": "https://github.com/Nikhil-1421/gt7-endurance-dashboard/releases",
          "download": "https://github.com/Nikhil-1421/gt7-endurance-dashboard/releases",
          "file": "GT7-Endurance-Tracker-macOS.zip"}

STRIP = """
<style>
  body { padding-bottom: 64px; }
  #pv { position: fixed; left: 0; right: 0; bottom: 0; z-index: 2147483000; display: flex; flex-wrap: wrap;
    gap: 8px 14px; align-items: center; padding: 8px 14px; background: #f4f1ea; color: #1b1c1f;
    border-top: 2px solid #1b1c1f; font: 500 13px/1.3 system-ui, sans-serif; }
  #pv b { font-weight: 700; letter-spacing: .04em; text-transform: uppercase; font-size: 11px; }
  #pv select, #pv button { font: inherit; color: inherit; background: #fff; border: 1px solid #1b1c1f;
    border-radius: 6px; padding: 5px 9px; width: auto; min-height: 0; }
  #pv button[aria-pressed="true"] { background: #1b1c1f; color: #f4f1ea; }
  #pv .pv-note { color: #55575e; font-weight: 400; margin-left: auto; }
  dialog { margin-bottom: 64px; }
  @media (max-width: 1560px) { #pv .pv-note { display: none; } }
  @media (max-width: 760px) {
    #pv { flex-wrap: nowrap; overflow-x: auto; white-space: nowrap; gap: 8px; }
    #pv .pv-note, #pv b, #pv > span { display: none; }
    #pv select { max-width: 46vw; }
  }
</style>
__WORD__
<div id="pv" role="region" aria-label="Design preview">
  <b>Design preview</b>
  <button type="button" id="pv-back" aria-label="The screen before">&larr;</button>
  <select id="pv-screen" aria-label="Screen"></select>
  <button type="button" id="pv-next" aria-label="The next screen">&rarr;</button>
  <span>Look</span>
  <select id="pv-look" aria-label="Look"></select>
  <span>With</span>
  <button type="button" id="pv-rain" aria-pressed="false">rain</button>
  <button type="button" id="pv-saved" aria-pressed="false">saved settings</button>
  <button type="button" id="pv-update" aria-pressed="false">a newer release</button>
  <span class="pv-note">A recorded race. Nothing pressed is kept.</span>
</div>
<script>
(() => {
  const SCREENS = __SCREENS__, RAIN = __RAIN__, SAVED = __SAVED__, UPDATE = __UPDATE__;
  const LOOKS = __LOOKS__, NAME = __NAME__, WAS = "GT7 Endurance Tracker";
  // a look, and with it the new name wherever the page says the old one. at the head of the
  // page the drawn name stands in its place
  const look = document.getElementById("pv-look"), root = document.documentElement;
  const keep = (key, value) => { try { localStorage.setItem("gt7.preview-" + key, value); } catch {} };
  const kept = (key) => { try { return localStorage.getItem("gt7.preview-" + key) || ""; } catch { return ""; } };
  for (const [id, label] of LOOKS) look.append(new Option(label, id));
  const head = document.getElementById("car");
  const named = ["w-build", "build-note", "w-title"].map((id) => document.getElementById(id)).filter(Boolean);
  function rename() {
    const on = Boolean(root.dataset.look), from = on ? WAS : NAME, to = on ? NAME : WAS;
    for (const node of named) if (node.textContent.includes(from)) node.textContent = node.textContent.replace(from, to);
    if (on && head.textContent === WAS) head.textContent = "";
    if (!on && head.textContent === "") head.textContent = WAS;
    document.title = (on ? NAME : WAS) + " design preview";
  }
  function wear(id) {
    if (id) root.dataset.look = id; else delete root.dataset.look;
    look.value = id;
    keep("look", id);
    rename();
  }
  new MutationObserver(rename).observe(head, { childList: true, characterData: true, subtree: true });
  for (const node of named) new MutationObserver(rename).observe(node, { childList: true, characterData: true, subtree: true });
  look.onchange = () => wear(look.value);
  document.querySelector("header .subject").before(document.getElementById("pv-word"));
  // the look he chose is what the preview opens in, until he picks otherwise
  wear(LOOKS.some(([id]) => id === kept("look")) && kept("look-set") ? kept("look") : "lightning");
  look.addEventListener("change", () => keep("look-set", "1"));
  const pick = document.getElementById("pv-screen");
  const on = { rain: false, saved: false, update: false };
  for (const [id, label] of SCREENS) pick.append(new Option(label, id));
  let shown = null;
  function show() {
    const [id, , how] = SCREENS.find(([name]) => name === location.hash.slice(1)) || SCREENS[0];
    const page = window.gt7preview;
    // a new screen is looked at from its top; the same one with something added stays put
    if (id !== shown) scrollTo(0, 0);
    shown = id;
    pick.value = id;
    page.having({ saved: on.saved ? SAVED : [], update: on.update ? UPDATE : null });
    if (how.moment) page.moment(how.moment, on.rain ? { weather: RAIN } : {});
    else if (how.by_hand) page.byHand();
    else page.watching(how.watching);
    page.having({ saved: on.saved ? SAVED : [], update: on.update ? UPDATE : null });
  }
  function step(by) {
    const at = SCREENS.findIndex(([name]) => name === pick.value);
    location.hash = SCREENS[(at + by + SCREENS.length) % SCREENS.length][0];
  }
  pick.onchange = () => { location.hash = pick.value; };
  document.getElementById("pv-back").onclick = () => step(-1);
  document.getElementById("pv-next").onclick = () => step(1);
  for (const name of Object.keys(on)) {
    const button = document.getElementById("pv-" + name);
    button.onclick = () => { on[name] = !on[name]; button.setAttribute("aria-pressed", String(on[name])); show(); };
  }
  addEventListener("hashchange", show);
  if (window.gt7preview) show(); else addEventListener("gt7preview", show);
})();
</script>
"""


def build(folder: Path) -> list[Path]:
    web = files("gt7endurance.web")
    page = web.joinpath("dashboard.html").read_text(encoding="utf-8")
    moments = json.loads(web.joinpath("walkthrough_states.json").read_text(encoding="utf-8"))
    missing = [how["moment"] for _, _, how in SCREENS if "moment" in how and how["moment"] not in moments]
    if missing:
        raise SystemExit(f"no such moment: {', '.join(missing)}")
    data = {"guide": {"type": "guide", "text": web.joinpath("guide.md").read_text(encoding="utf-8"),
                      "walkthroughs": json.loads(web.joinpath("walkthroughs.json").read_text(encoding="utf-8")),
                      "moments": moments}}

    def put(old: str, new: str) -> None:
        nonlocal page
        if page.count(old) != 1:
            raise SystemExit(f"the page no longer has exactly one of: {old[:60]}")
        page = page.replace(old, new)

    # the app's own page asks the claude desktop app for the whole computer; a preview asks nothing
    put('<script type="application/json" id="claude-artifacts-manifest">{"permissions": ["full-access"]}</script>\n', "")
    put("<title>GT7 Endurance Tracker</title>",
        f'<title>{TITLE}</title>\n<meta name="claude:search" content="{SEARCH}">\n'
        '<script>window.GT7_PREVIEW = "preview-data.json";</script>')
    strip = STRIP.replace("__WORD__", WORD)
    for name, value in (("SCREENS", SCREENS), ("RAIN", RAIN), ("SAVED", SAVED), ("UPDATE", UPDATE),
                        ("LOOKS", LOOKS), ("NAME", NAME)):
        strip = strip.replace(f"__{name}__", json.dumps(value))
    looks = Path(__file__).with_name("looks.css").read_text(encoding="utf-8")
    put("</body>", f'<link href="{FONTS}" rel="stylesheet">\n<style>\n{looks}</style>' + strip + "</body>")

    folder.mkdir(parents=True, exist_ok=True)
    written = [folder / "index.html", folder / "preview-data.json"]
    written[0].write_text(page, encoding="utf-8")
    written[1].write_text(json.dumps(data), encoding="utf-8")
    return written


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "preview"
    for path in build(out):
        print(f"{path}  {path.stat().st_size:,} bytes")
