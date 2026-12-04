"""
gt7 sector calibration capture.

listens to gt7's udp telemetry, records every lap to csv, then asks you for
the sector times gt7 showed you at the end of the session.

no dependencies. python 3.10+.

run from the project folder:

    python -m gt7endurance.tools.sector_capture

ctrl+c ends the session and starts the questions.
"""

import csv
import json
import os
import re
import shutil
import socket
import struct
import sys
import time
from datetime import datetime
from pathlib import Path

SEND_PORT = 33739
RECV_PORT = 33740
HEARTBEAT = b"C"
HEARTBEATS = [b"C", b"A", b"B", b"~"]
KEY = b"Simulator Interface Packet GT7 ver 0.0"[:32]
MAGIC = 0x47375330
# the console address and track last used, kept out of the repository
CONFIG = Path("data") / "sector_capture.json"

FIELDS = [
    "packet_id", "lap", "lap_time_s", "x", "y", "z", "speed_kmh", "rpm",
    "gear", "suggested_gear", "throttle", "brake", "fuel",
    "tyre_fl", "tyre_fr", "tyre_rl", "tyre_rr",
    "best_lap_s", "last_lap_s", "on_track", "paused",
]


def slugify(s):
    s = s.lower().replace("\u00fc", "u").replace("\u00f3", "o").replace("+", " ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


# sector counts, keyed to the official track names below. only layouts that
# differ from the usual 3 are listed; anything else defaults to 3 and the tool
# asks you to confirm. deduped and typo-corrected from the supplied table.
#
# six entries were added from the calibration sessions themselves, where the
# number of sector times gt7 actually displayed disagreed with the default of
# 3: both blue moon bay oval directions and both horse thief mile directions
# are 2, and both streets of willow directions are 4. a wrong default here
# costs real time, because gt7capture.py asks you to confirm it mid-session.
SECTORS = {
    2: ["Alsace - Test Course", "Alsace - Test Course Reverse",
        "Circuit de Barcelona-Catalunya National",
        "Circuit de Barcelona-Catalunya Rallycross",
        "Blue Moon Bay Speedway", "Blue Moon Bay Speedway Reverse",
        "Blue Moon Bay Speedway - Infield B",
        "Blue Moon Bay Speedway - Infield B Reverse",
        "Broad Bean Raceway", "Broad Bean Raceway Reverse",
        "Willow Springs International Raceway: Horse Thief Mile",
        "Willow Springs International Raceway: Horse Thief Mile Reverse",
        "Autodrome Lago Maggiore - Centre",
        "Autodrome Lago Maggiore - Centre Reverse",
        "Autodrome Lago Maggiore - East End",
        "Autodrome Lago Maggiore - East End Reverse",
        "Autodrome Lago Maggiore - West End",
        "Autodrome Lago Maggiore - West End Reverse",
        "Lake Louise Short Track", "Lake Louise Short Track Reverse",
        "Northern Isle Speedway", "Red Bull Ring Short Track",
        "Sardegna - Road Track - C", "Sardegna - Road Track - C Reverse"],
    4: ["Eiger Nordwand", "Eiger Nordwand Reverse",
        "Willow Springs International Raceway: Streets of Willow Springs",
        "Willow Springs International Raceway: Streets of Willow Springs Reverse",
        "Kyoto Driving Park - Yamagiwa", "Kyoto Driving Park - Yamagiwa Reverse",
        "Autodrome Lago Maggiore - Full Course",
        "Autodrome Lago Maggiore - Full Course Reverse",
        "Nurburgring GP", "Sardegna - Windmills", "Sardegna - Windmills Reverse",
        "Tokyo Expressway - Central Clockwise",
        "Tokyo Expressway - Central Counterclockwise",
        "Watkins Glen Long Course", "Mount Panorama Motor Racing Circuit",
        "Suzuka Circuit"],
    5: ["Brands Hatch Grand Prix Circuit", "Daytona Road Course",
        "Fishermans Ranch", "Fishermans Ranch Reverse",
        "Circuit de Sainte-Croix - B", "Circuit de Sainte-Croix - B Reverse",
        "Tokyo Expressway - East Clockwise",
        "Tokyo Expressway - East Counterclockwise"],
    6: ["Circuit de Sainte-Croix - A", "Circuit de Sainte-Croix - A Reverse",
        "Circuit de Sainte-Croix - C", "Circuit de Sainte-Croix - C Reverse",
        "Special Stage Route X"],
    7: ["Kyoto Driving Park - Yamagiwa+Miyabi",
        "Kyoto Driving Park - Yamagiwa+Miyabi Reverse",
        "24 Heures du Mans Racing Circuit",
        "24 Heures du Mans Racing Circuit No Chicane"],
    12: ["Nurburgring Nordschleife", "Nurburgring Nordschleife Tourist Layout"],
    15: ["Nurburgring Endurance", "Nurburgring Endurance II"],
    16: ["Nurburgring 24h"],
}

TRACKS = {slugify(n): c for c, names in SECTORS.items() for n in names}
DEFAULT_SECTORS = 3

# shorthand you might type instead of the official name
ALIASES = {
    "suzuka": "suzuka circuit",
    "mount panorama": "mount panorama motor racing circuit",
    "northern isle": "northern isle speedway",
    "eiger norwood": "eiger nordwand",
    "eiger norwood reverse": "eiger nordwand reverse",
    "red bull ring short": "red bull ring short track",
    "brands hatch gp": "brands hatch grand prix circuit",
    "le mans": "24 heures du mans racing circuit",
    "le mans no chicane": "24 heures du mans racing circuit no chicane",
    "24 heures du mans": "24 heures du mans racing circuit",
    "alsace test course reverse": "alsace test course reverse",
    "alsace test source reverse": "alsace test course reverse",
    "barcelona catalunya national": "circuit de barcelona catalunya national",
    "barcelona catalunya rallycross": "circuit de barcelona catalunya rallycross",
    "blue moon infield b": "blue moon bay speedway infield b",
    "blue moon infield b reverse": "blue moon bay speedway infield b reverse",
    "lago maggiore centre": "autodrome lago maggiore centre",
    "lago maggiore centre reverse": "autodrome lago maggiore centre reverse",
    "lago maggiore east end": "autodrome lago maggiore east end",
    "lago maggiore east end reverse": "autodrome lago maggiore east end reverse",
    "lago maggiore west end": "autodrome lago maggiore west end",
    "lago maggiore west end reverse": "autodrome lago maggiore west end reverse",
    "lago maggiore full course": "autodrome lago maggiore full course",
    "lago maggiore full course reverse": "autodrome lago maggiore full course reverse",
    "sardegna road c": "sardegna road track c",
    "sardegna road c reverse": "sardegna road track c reverse",
    "kyoto yamagiwa": "kyoto driving park yamagiwa",
    "kyoto yamagiwa reverse": "kyoto driving park yamagiwa reverse",
    "kyoto yamagiwa miyabi": "kyoto driving park yamagiwa miyabi",
    "kyoto yamagiwa miyabi reverse": "kyoto driving park yamagiwa miyabi reverse",
    "tokyo express central clockwise": "tokyo expressway central clockwise",
    "tokyo express central clockwise reverse": "tokyo expressway central counterclockwise",
    "tokyo express east clockwise": "tokyo expressway east clockwise",
    "tokyo express east counterclockwise": "tokyo expressway east counterclockwise",
    "fishermans rance reverse": "fishermans ranch reverse",
    "sainte croix a": "circuit de sainte croix a",
    "sainte croix a reverse": "circuit de sainte croix a reverse",
    "sainte croix b": "circuit de sainte croix b",
    "sainte croix b reverse": "circuit de sainte croix b reverse",
    "sainte croix c": "circuit de sainte croix c",
    "sainte croix c reverse": "circuit de sainte croix c reverse",
    "24 heures du mans no chicane": "24 heures du mans racing circuit no chicane",
    "nurburgring nordschleife tourist": "nurburgring nordschleife tourist layout",
    "watkins glen long": "watkins glen long course",
    "broad bean": "broad bean raceway",
    "broad bean reverse": "broad bean raceway reverse",
    "bb raceway": "broad bean raceway",
    "bb raceway reverse": "broad bean raceway reverse",
    # some lists spell these two with a trailing "Layout"
    "circuit de barcelona catalunya national layout":
        "circuit de barcelona catalunya national",
    "circuit de barcelona catalunya rallycross layout":
        "circuit de barcelona catalunya rallycross",
}


def sector_count(track):
    """(count, source) - source says whether it's known or assumed"""
    key = slugify(track)
    key = slugify(ALIASES.get(key, key))
    if key in TRACKS:
        return TRACKS[key], "from the table"
    return DEFAULT_SECTORS, "assumed - not in the table"


TRACK_NAMES = [
    '24 Heures du Mans Racing Circuit',
    '24 Heures du Mans Racing Circuit No Chicane',
    'Alsace - Test Course',
    'Alsace - Test Course Reverse',
    'Alsace - Village',
    'Alsace - Village Reverse',
    'Autodrome Lago Maggiore - Centre',
    'Autodrome Lago Maggiore - Centre Reverse',
    'Autodrome Lago Maggiore - East',
    'Autodrome Lago Maggiore - East End',
    'Autodrome Lago Maggiore - East End Reverse',
    'Autodrome Lago Maggiore - East Reverse',
    'Autodrome Lago Maggiore - Full Course',
    'Autodrome Lago Maggiore - Full Course Reverse',
    'Autodrome Lago Maggiore - West',
    'Autodrome Lago Maggiore - West End',
    'Autodrome Lago Maggiore - West End Reverse',
    'Autodrome Lago Maggiore - West Reverse',
    'Autodromo Nazionale Monza',
    'Autodromo Nazionale Monza No Chicane',
    'Autodromo de Interlagos',
    'Autopolis International Racing Course',
    'Autopolis International Racing Course - Short Course',
    'BB Raceway',
    'BB Raceway Reverse',
    'Blue Moon Bay Speedway',
    'Blue Moon Bay Speedway - Infield A',
    'Blue Moon Bay Speedway - Infield A Reverse',
    'Blue Moon Bay Speedway - Infield B',
    'Blue Moon Bay Speedway - Infield B Reverse',
    'Blue Moon Bay Speedway Reverse',
    'Brands Hatch Grand Prix Circuit',
    'Brands Hatch Indy Circuit',
    'Broad Bean Raceway',
    'Broad Bean Raceway Reverse',
    'Circuit Gilles-Villeneuve',
    'Circuit de Barcelona-Catalunya GP Layout No Chicane',
    'Circuit de Barcelona-Catalunya Grand Prix Layout',
    'Circuit de Barcelona-Catalunya National',
    'Circuit de Barcelona-Catalunya Rallycross',
    'Circuit de Sainte-Croix - A',
    'Circuit de Sainte-Croix - A Reverse',
    'Circuit de Sainte-Croix - B',
    'Circuit de Sainte-Croix - B Reverse',
    'Circuit de Sainte-Croix - C',
    'Circuit de Sainte-Croix - C Reverse',
    'Circuit de Spa-Francorchamps',
    'Colorado Springs - Lake',
    'Colorado Springs - Lake Reverse',
    'Daytona Road Course',
    'Daytona Tri-Oval',
    'Deep Forest Raceway',
    'Deep Forest Raceway Reverse',
    'Dragon Trail - Gardens',
    'Dragon Trail - Gardens Reverse',
    'Dragon Trail - Seaside',
    'Dragon Trail - Seaside Reverse',
    'Eiger Nordwand',
    'Eiger Nordwand Reverse',
    'Fishermans Ranch',
    'Fishermans Ranch Reverse',
    'Fuji International Speedway',
    'Fuji International Speedway (Short)',
    'Goodwood Motor Circuit',
    'Grand Valley - Highway 1',
    'Grand Valley - Highway 1 Reverse',
    'Grand Valley - South',
    'Grand Valley - South Reverse',
    'High Speed Ring',
    'High Speed Ring Reverse',
    'Kyoto Driving Park - Miyabi',
    'Kyoto Driving Park - Yamagiwa',
    'Kyoto Driving Park - Yamagiwa Reverse',
    'Kyoto Driving Park - Yamagiwa+Miyabi',
    'Kyoto Driving Park - Yamagiwa+Miyabi Reverse',
    'Lake Louise Long Track',
    'Lake Louise Long Track Reverse',
    'Lake Louise Short Track',
    'Lake Louise Short Track Reverse',
    'Lake Louise Tri-Oval',
    'Lake Louise Tri-Oval Reverse',
    'Michelin Raceway Road Atlanta',
    'Mount Panorama Motor Racing Circuit',
    'Northern Isle Speedway',
    'Nurburgring 24h',
    'Nurburgring Endurance',
    'Nurburgring Endurance II',
    'Nurburgring GP',
    'Nurburgring Nordschleife',
    'Nurburgring Nordschleife Tourist Layout',
    'Nurburgring Sprint',
    'Red Bull Ring',
    'Red Bull Ring Short Track',
    'Sardegna - Road Track - A',
    'Sardegna - Road Track - A Reverse',
    'Sardegna - Road Track - B',
    'Sardegna - Road Track - B Reverse',
    'Sardegna - Road Track - C',
    'Sardegna - Road Track - C Reverse',
    'Sardegna - Windmills',
    'Sardegna - Windmills Reverse',
    'Spa 24h Layout',
    'Special Stage Route X',
    'Special Stage Route X 1000',
    'Special Stage Route X 400',
    'Suzuka Circuit',
    'Suzuka Circuit East Course',
    'Tokyo Expressway - Central Clockwise',
    'Tokyo Expressway - Central Counterclockwise',
    'Tokyo Expressway - East Clockwise',
    'Tokyo Expressway - East Counterclockwise',
    'Tokyo Expressway - South Clockwise',
    'Tokyo Expressway - South Counterclockwise',
    'Trial Mountain Circuit',
    'Trial Mountain Circuit - Reverse',
    'Tsukuba Circuit',
    'Watkins Glen Long Course',
    'Watkins Glen Short Course',
    'WeatherTech Raceway Laguna Seca',
    'Willow Springs International Raceway: Big Willow',
    'Willow Springs International Raceway: Horse Thief Mile',
    'Willow Springs International Raceway: Horse Thief Mile Reverse',
    'Willow Springs International Raceway: Streets of Willow Springs',
    'Willow Springs International Raceway: Streets of Willow Springs Reverse',
    'Yas Marina Circuit',
]


# ------------------------------------------------------------ file handling
STORE = Path("calibration")


def track_dir(track):
    return STORE / slugify(track).replace(" ", "_")


def completed_tracks():
    """slugs of tracks that already have a session with sector times recorded"""
    done = set()
    if not STORE.exists():
        return done
    for meta in STORE.glob("*/*.json"):
        try:
            d = json.loads(meta.read_text())
        except (ValueError, OSError):
            continue
        if d.get("sector_times"):
            done.add(slugify(d.get("track") or meta.parent.name.replace("_", " ")))
    return done


def file_session(track, *paths):
    """move this session's files into calibration/<track>/"""
    dest = track_dir(track)
    dest.mkdir(parents=True, exist_ok=True)
    moved = []
    for src in paths:
        src = Path(src)
        if not src.exists():
            continue
        target = dest / src.name
        if target.exists():
            target = dest / f"{src.stem}-{int(time.time())}{src.suffix}"
        try:
            shutil.move(str(src), str(target))
            moved.append(target)
        except OSError as e:
            print(f"  couldn't move {src.name}: {e}")
    return dest, moved


# ---------------------------------------------------------------- key input
def _win_key():
    import msvcrt
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        return {"H": "up", "P": "down"}.get(msvcrt.getwch(), "")
    if ch == "\r":
        return "enter"
    if ch == "\x08":
        return "backspace"
    if ch == "\x1b":
        return "esc"
    if ch == "\x03":
        raise KeyboardInterrupt
    return ch


def _posix_key():
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            nxt = sys.stdin.read(2)
            return {"[A": "up", "[B": "down"}.get(nxt, "esc")
        if ch in ("\r", "\n"):
            return "enter"
        if ch in ("\x7f", "\x08"):
            return "backspace"
        if ch == "\x03":
            raise KeyboardInterrupt
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _key_reader():
    """returns a key function, or None if this terminal can't do raw input"""
    if not sys.stdin.isatty():
        return None
    try:
        import msvcrt  # noqa: F401
        os.system("")  # enables ansi escapes in older windows consoles
        return _win_key
    except ImportError:
        pass
    try:
        import termios  # noqa: F401
        import tty  # noqa: F401
        return _posix_key
    except ImportError:
        return None


ROWS = 8


def choose(options, label, note=lambda o: "", key_fn=None, out=None,
           fallback=()):
    """type to filter, up/down to move, enter to pick. esc keeps what you typed."""
    out = out or sys.stdout
    key_fn = key_fn or _key_reader()
    if key_fn is None:
        return None

    query, idx, drawn = "", 0, 0
    while True:
        # an empty query shows only the outstanding tracks; typing also surfaces
        # ones already captured, listed after the rest and marked
        spare = []
        if query:
            hits = [o for o in options if slugify(query) in slugify(o)]
            spare = [o for o in fallback if slugify(query) in slugify(o)]
            hits = hits + spare
        else:
            hits = list(options)
        idx = max(0, min(idx, len(hits) - 1))
        top = max(0, min(idx - ROWS + 2, len(hits) - ROWS))
        view = hits[top:top + ROWS]

        if drawn:
            out.write(f"\x1b[{drawn}A\x1b[J")
        lines = [f"  {label}: {query}\x1b[7m \x1b[0m"]
        for i, o in enumerate(view):
            sel = top + i == idx
            mark = "\x1b[7m>" if sel else " "
            end = "\x1b[0m" if sel else ""
            tag = "  (already captured)" if o in spare else ""
            lines.append(f"  {mark} {o}  {note(o)}{tag}{end}")
        if not hits:
            lines.append("    no match - esc to use what you typed")
        elif len(hits) > len(view):
            lines.append(f"    ...{len(hits) - len(view)} more")
        lines.append("    up/down to move, enter to select, esc to type freely")
        out.write("\n".join(lines) + "\n")
        out.flush()
        drawn = len(lines)

        k = key_fn()
        if k == "enter":
            if hits:
                out.write(f"\x1b[{drawn}A\x1b[J")
                return hits[idx]
        elif k == "up":
            idx -= 1
        elif k == "down":
            idx += 1
        elif k == "backspace":
            query, idx = query[:-1], 0
        elif k == "esc":
            out.write(f"\x1b[{drawn}A\x1b[J")
            return query or None
        elif k and len(k) == 1 and k.isprintable():
            query, idx = query + k, 0


def ask_track(default=""):
    done = completed_tracks()
    remaining = [t for t in TRACK_NAMES if slugify(t) not in done]
    if not remaining:
        print("  every track in the list already has sector times.")
        remaining = list(TRACK_NAMES)
        done = set()
    elif done:
        print(f"  {len(done)} track(s) already captured, hidden from the list"
              " - type the name to redo one")

    picked = choose(remaining, "track",
                    note=lambda o: f"({sector_count(o)[0]} sectors)",
                    fallback=[t for t in TRACK_NAMES if slugify(t) in done])
    if picked:
        print(f"  track: {picked}")
        return picked
    if picked == "":
        return ask("  track", default)

    # no raw terminal - type and filter instead
    txt = ask("  track (type part of the name)", default)
    if not txt:
        return txt
    key = slugify(txt)
    exact = [t for t in TRACK_NAMES if slugify(t) == key]
    if exact:
        return exact[0]
    hits = [t for t in remaining if key in slugify(t)]
    hits += [t for t in TRACK_NAMES if key in slugify(t) and t not in hits]
    if len(hits) == 1:
        print(f"  -> {hits[0]}")
        return hits[0]
    if not hits:
        print(f"  not in the list, using '{txt}' as typed")
        return txt
    for i, t in enumerate(hits[:15], 1):
        mark = "  (already captured)" if slugify(t) in done else ""
        print(f"   {i:>2}. {t}  ({sector_count(t)[0]} sectors){mark}")
    pick = ask("  number, or enter to search again")
    if pick.isdigit() and 1 <= int(pick) <= min(len(hits), 15):
        return hits[int(pick) - 1]
    return ask_track(default)


# ---------------------------------------------------------------- salsa20
def _rotl(v, c):
    return ((v << c) & 0xFFFFFFFF) | (v >> (32 - c))


def _block(state):
    x = list(state)
    for _ in range(10):
        for a, b, c, d in ((0, 4, 8, 12), (5, 9, 13, 1), (10, 14, 2, 6), (15, 3, 7, 11),
                           (0, 1, 2, 3), (5, 6, 7, 4), (10, 11, 8, 9), (15, 12, 13, 14)):
            x[b] ^= _rotl((x[a] + x[d]) & 0xFFFFFFFF, 7)
            x[c] ^= _rotl((x[b] + x[a]) & 0xFFFFFFFF, 9)
            x[d] ^= _rotl((x[c] + x[b]) & 0xFFFFFFFF, 13)
            x[a] ^= _rotl((x[d] + x[c]) & 0xFFFFFFFF, 18)
    return struct.pack("<16I", *[(x[i] + state[i]) & 0xFFFFFFFF for i in range(16)])


def salsa20(data, key, nonce):
    c = struct.unpack("<4I", b"expand 32-byte k"[0:4] + b"expand 32-byte k"[4:8]
                      + b"expand 32-byte k"[8:12] + b"expand 32-byte k"[12:16])
    k = struct.unpack("<8I", key)
    n = struct.unpack("<2I", nonce)
    out = bytearray()
    counter = 0
    while len(out) < len(data):
        state = [c[0], k[0], k[1], k[2], k[3], c[1], n[0], n[1],
                 counter & 0xFFFFFFFF, counter >> 32, c[2], k[4],
                 k[5], k[6], k[7], c[3]]
        out += _block(state)
        counter += 1
    return bytes(a ^ b for a, b in zip(data, out[:len(data)]))


def decrypt(data):
    if len(data) < 0x44:
        return None
    seed = int.from_bytes(data[0x40:0x44], "little")
    if len(data) == 344:
        xor = 0x55FABB4F
    elif len(data) == 296:
        xor = 0xDEADBEAF
    else:
        xor = 0xDEADBEEF
    iv = (seed ^ xor).to_bytes(4, "little") + seed.to_bytes(4, "little")
    out = salsa20(data, KEY, iv)
    if int.from_bytes(out[0:4], "little") != MAGIC:
        return None
    return out


# ------------------------------------------------------------------ parse
def parse(d):
    f = lambda o: struct.unpack_from("<f", d, o)[0]
    i = lambda o: struct.unpack_from("<i", d, o)[0]
    h = lambda o: struct.unpack_from("<h", d, o)[0]
    b = lambda o: struct.unpack_from("<B", d, o)[0]

    gear_byte = b(0x90)
    sug = gear_byte >> 4
    flags = b(0x8E) | (b(0x8F) << 8)
    best, last = i(0x78), i(0x7C)
    cur = i(0x15C) if len(d) >= 0x160 else -1

    return {
        "packet_id": i(0x70),
        "lap": h(0x74),
        "lap_time_s": round(cur / 1000, 3) if cur > 0 else "",
        "x": round(f(0x04), 3), "y": round(f(0x08), 3), "z": round(f(0x0C), 3),
        "speed_kmh": round(f(0x4C) * 3.6, 2),
        "rpm": round(f(0x3C), 1),
        "gear": gear_byte & 0x0F,
        "suggested_gear": "" if sug == 0x0F else sug,
        "throttle": round(b(0x91) / 255, 4),
        "brake": round(b(0x92) / 255, 4),
        "fuel": round(f(0x44), 3),
        "tyre_fl": round(f(0x60), 2), "tyre_fr": round(f(0x64), 2),
        "tyre_rl": round(f(0x68), 2), "tyre_rr": round(f(0x6C), 2),
        "best_lap_s": round(best / 1000, 3) if best > 0 else "",
        "last_lap_s": round(last / 1000, 3) if last > 0 else "",
        "on_track": int(bool(flags & 1)),
        "paused": int(bool(flags & 2)),
    }


# ------------------------------------------------------------------ helpers
def to_seconds(txt):
    txt = txt.strip()
    if not txt:
        return None
    try:
        if ":" in txt:
            m, s = txt.split(":", 1)
            return int(m) * 60 + float(s)
        return float(txt)
    except ValueError:
        return None


def fmt(x):
    if x is None:
        return "-"
    m = int(x // 60)
    return f"{m}:{x - m * 60:06.3f}" if m else f"{x:.3f}"


def ask(prompt, default=""):
    v = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    return v or default


# ------------------------------------------------------------------ capture
def capture(ip, out_csv):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", RECV_PORT))
    except OSError as e:
        sys.exit(f"\ncan't listen on port {RECV_PORT}: {e}\n"
                 "something else has it - close simhub or any other gt7 tool.")
    sock.settimeout(0.5)

    fh = open(out_csv, "w", newline="")
    w = csv.DictWriter(fh, fieldnames=FIELDS)
    w.writeheader()

    stat = {"beats": 0, "beat_err": None, "raw": 0, "bad": 0, "paused": 0, "rows": 0}
    sizes = set()
    laps = {}
    prev_lap = None
    last_beat = 0.0
    beat_idx = 0
    started = time.time()
    seen = False

    print(f"\nlistening on udp {RECV_PORT}, heartbeat to {ip}:{SEND_PORT}")
    print("get on track. ctrl+c when the session is done.\n")

    try:
        while True:
            now = time.time()
            if now - last_beat > 1.0:
                # cycle the request byte until something answers - older gt7
                # builds don't reply to 'C'
                beat = HEARTBEATS[beat_idx % len(HEARTBEATS)] if not seen else HEARTBEAT
                if not seen and stat["beats"] and stat["beats"] % 4 == 0:
                    beat_idx += 1
                try:
                    sock.sendto(beat, (ip, SEND_PORT))
                    stat["beats"] += 1
                except OSError as e:
                    stat["beat_err"] = str(e)
                last_beat = now

            try:
                raw, _ = sock.recvfrom(4096)
            except socket.timeout:
                if not seen:
                    dots = "." * (int(now - started) % 4)
                    print(f"\r  waiting for packets{dots:<4} "
                          f"sent {stat['beats']} heartbeats, got nothing back", end="")
                continue

            stat["raw"] += 1
            sizes.add(len(raw))
            d = decrypt(raw)
            if d is None:
                stat["bad"] += 1
                continue

            p = parse(d)
            if not seen:
                seen = True
                print(f"\r  connected - {len(raw)} byte packets"
                      f"{' (gt7 lap clock available)' if len(raw) >= 0x160 else ''}"
                      f"{' ':20}")

            if p["paused"]:
                stat["paused"] += 1
                continue

            w.writerow(p)
            stat["rows"] += 1

            if prev_lap is not None and p["lap"] != prev_lap and p["last_lap_s"]:
                laps[prev_lap] = p["last_lap_s"]
                print(f"\r  lap {prev_lap:>2}  {fmt(p['last_lap_s'])}"
                      f"{'   <- best' if p['last_lap_s'] == p['best_lap_s'] else ''}{' ':20}")
            prev_lap = p["lap"]

            if stat["rows"] % 20 == 0:
                print(f"\r  lap {p['lap']:>2}  {fmt(p['lap_time_s'] or None):>9}  "
                      f"{p['speed_kmh']:>6.1f} km/h  {stat['rows']} samples", end="")
    except KeyboardInterrupt:
        print("\n\nstopped.")
    finally:
        fh.close()
        sock.close()

    if not stat["rows"]:
        diagnose(ip, stat, sizes)
    return laps, stat["rows"]


def diagnose(ip, stat, sizes):
    mac = sys.platform == "darwin"
    print("\nnothing was recorded. what the run saw:")
    print(f"  heartbeats sent      {stat['beats']}")
    print(f"  packets received     {stat['raw']}"
          + (f"  (sizes: {sorted(sizes)})" if sizes else ""))
    print(f"  failed to decrypt    {stat['bad']}")
    print(f"  skipped as paused    {stat['paused']}")

    if stat["beat_err"]:
        print(f"\ncouldn't send at all: {stat['beat_err']}")
        if mac and ("unreach" in stat["beat_err"].lower()
                    or "no route" in stat["beat_err"].lower()):
            print("that error on macos usually means local network permission,")
            print("not a network fault. see below.")
        else:
            print(f"check that {ip} is right and the ps5 is on the same network.")
        if mac:
            _mac_help()
    elif stat["raw"] == 0:
        print("\nheartbeats went out, nothing came back.")
        if mac:
            _mac_help()
        else:
            print("  1. windows firewall is dropping inbound udp to python. as admin:")
            print('     New-NetFirewallRule -DisplayName "GT7 telemetry" '
                  "-Direction Inbound -Protocol UDP -LocalPort 33740 -Action Allow")
            print("  2. wrong ps5 ip - check ps5 settings > network > connection status.")
            print("  3. gt7 wasn't in a session - menus send nothing.")
            print("  4. pc and ps5 on different subnets, or ap isolation on the router.")
    elif stat["bad"] == stat["raw"]:
        print("\npackets arrived but none decrypted - the format may have changed")
        print("in a gt7 update. send me the packet sizes listed above.")
    elif stat["paused"]:
        print("\nevery packet said the game was paused. unpause and run it again.")


def _mac_help():
    print("  1. local network permission. macos 15+ blocks lan traffic per app, and")
    print("     the app that counts is your terminal, not python.")
    print("     - apple's Terminal.app is exempt, so try running it from there first.")
    print("     - iterm2 / warp / vs code: System Settings > Privacy & Security >")
    print("       Local Network, switch it on for that app.")
    print("     - if it's already on, toggle it off and back on. the grant is known")
    print("       to go stale after a reboot.")
    print("  2. firewall. System Settings > Network > Firewall - if it's on, it may")
    print("     block python from accepting incoming udp. test with it off.")
    print("  3. wrong ps5 ip - check ps5 settings > network > connection status.")
    print("  4. gt7 wasn't in a session - menus and the world map send nothing.")
    print("  5. mac on wi-fi and ps5 on ethernet is fine, but a guest network or")
    print("     ap isolation will block it.")

# -------------------------------------------------------------------- main
def main():
    cfg = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}

    print("gt7 sector calibration capture\n")
    ip = ask("ps5 ip", cfg.get("ip", ""))
    if not ip:
        sys.exit("need the ps5's ip address.")
    track = ask_track(cfg.get("track", ""))
    CONFIG.parent.mkdir(exist_ok=True)
    CONFIG.write_text(json.dumps({"ip": ip, "track": track}, indent=2))

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = "".join(c if c.isalnum() else "-" for c in track.lower()).strip("-") or "session"
    out_csv = Path(f"{slug}_{stamp}.csv")

    laps, rows = capture(ip, out_csv)

    if not rows:
        print("no telemetry captured, nothing saved.")
        out_csv.unlink(missing_ok=True)
        return

    print(f"saved {rows} samples to {out_csv}\n")

    best = min(laps.values()) if laps else None
    if laps:
        print("laps this session:")
        for n, t in sorted(laps.items()):
            print(f"  lap {n:>2}  {fmt(t)}{'   <- best' if t == best else ''}")
        print()
    else:
        print("no completed laps detected.\n")

    n, why = sector_count(track)
    print(f"{track}: {n} sectors ({why})")
    override = ask("  press enter to accept, or type the real number")
    if override.isdigit() and int(override) > 0:
        n, why = int(override), "you entered it"

    print("\nnow read the sector times off gt7 and type them in.")
    print("format 1:28.412 or 28.412. blank to stop early.\n")

    sectors = []
    for k in range(1, n + 1):
        v = to_seconds(ask(f"  s{k}"))
        if v is None:
            break
        sectors.append(v)

    entered_best = to_seconds(ask("  best lap as shown by gt7", fmt(best) if best else ""))
    if entered_best is None:
        entered_best = best

    verdict = "no sector times entered"
    if sectors and entered_best:
        total = sum(sectors)
        diff = total - entered_best
        print(f"\n  sectors total {total:.3f}  vs best lap {entered_best:.3f}"
              f"  ({diff:+.3f})")
        if abs(diff) <= 0.05:
            verdict = "single lap - these all came from your best lap"
        elif diff < 0:
            verdict = "composite - gt7 stitched these from different laps"
        else:
            verdict = "check the numbers - sectors exceed the lap time"
        print(f"  {verdict}")

    which = {}
    if verdict.startswith("composite"):
        print("\n  which lap set each sector best? (blank if you don't know)")
        for n in range(1, len(sectors) + 1):
            v = ask(f"    s{n} best was on lap")
            if v:
                which[f"s{n}"] = v

    meta = {
        "track": track,
        "recorded": stamp,
        "csv": out_csv.name,
        "samples": rows,
        "laps": {str(k): v for k, v in sorted(laps.items())},
        "best_lap_from_telemetry": best,
        "best_lap_as_shown": entered_best,
        "sector_times": sectors,
        "sector_count": n,
        "sector_count_source": why,
        "sector_best_laps": which,
        "verdict": verdict,
    }
    out_json = out_csv.with_suffix(".json")
    out_json.write_text(json.dumps(meta, indent=2))

    dest, moved = file_session(track, out_csv, out_json)
    if moved:
        print(f"\nfiled under {dest}{os.sep}")
        for m in moved:
            print(f"  {m.name}")
    else:
        print(f"\nsaved {out_csv.name} and {out_json.name} in the current folder")
    print("send me both files.")


if __name__ == "__main__":
    main()