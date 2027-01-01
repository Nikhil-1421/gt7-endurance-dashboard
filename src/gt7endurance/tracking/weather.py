"""the weather, the time of day and how fast time passes, as a lobby sets them.

the game reports none of it, so it is entered. the weather values are the
game's own list, read from nikhil's recordings of it on 2026-12-08; he
confirmed on 2026-12-31 that the lists end at c06 and r08, that a dry track
is offered for all of s01 to s18 and c01 to c06, and that the time multiplier
runs from x1 to x30. which values a layout offers (rain or not, the earliest
and latest time of day) is in the car and track database.

three pairs carry the same words in the game: s12 and s14, s17 and s18, r04
and r05. the code is what tells them apart, so a value is always shown as its
code with its words.
"""

SUNNY = {
    "S01": "Dry, Cloudless and Pleasant",
    "S02": "Dry and Pleasant with a Few Clouds",
    "S03": "Dry, Cloudy and Pleasant",
    "S04": "Dry, Cloudy and Sunny",
    "S05": "Misty, Cloudless and Sunny",
    "S06": "Humid, Cloudless and Pleasant",
    "S07": "Humid and Pleasant with a Few Clouds",
    "S08": "Humid, Sunny and Cloudy",
    "S09": "Humid and Sunny with Lots of Clouds",
    "S10": "Misty and Sunny with Lots of Clouds",
    "S11": "Sunny with Alpine Mist",
    "S12": "Sunny with Lots of Monsoon Clouds",
    "S13": "Sunny with a Few Monsoon Clouds",
    "S14": "Sunny with Lots of Monsoon Clouds",
    "S15": "Hazy, Cloudless and Pleasant",
    "S16": "Hazy and Sunny with a Few Clouds",
    "S17": "Hazy, Cloudy and Sunny",
    "S18": "Hazy, Cloudy and Sunny",
}
CLOUDY = {
    "C01": "Cloudy and Bright",
    "C02": "Cloudy and Warm",
    "C03": "Cloudy and Dark",
    "C04": "Cloudy and Chilly",
    "C05": "Cloudy",
    "C06": "Thick Clouds",
}
RAIN = {
    "R01": "Light Drizzle",
    "R02": "Cloudless with Warm Rain",
    "R03": "Light Rain",
    "R04": "Cloudy with Rain",
    "R05": "Cloudy with Rain",
    "R06": "Thick Cloud with Rain",
    "R07": "Cloudy with Torrential Rain",
    "R08": "Thick Cloud with Torrential Rain",
}
WEATHER = {**SUNNY, **CLOUDY, **RAIN}
GROUPS = (("Sunny", SUNNY), ("Cloudy", CLOUDY), ("Rain", RAIN))

# how the weather is chosen: one value for the whole race, or a value for each block of a
# timed race
PRESET, CUSTOM = "preset", "custom"
METHODS = (PRESET, CUSTOM)
# a block of custom weather is five minutes (nikhil, 2026-12-08). a day of them at most
BLOCK_MS = 5 * 60_000
MAX_BLOCKS = 288

# the named times of day, in the order of the day. the ends are borne out by the sheet's
# earliest and latest for each layout; late morning and afternoon, which no layout begins or
# ends on, are as remembered of the game and wait on nikhil's word
TIMES = ("Early Dawn", "Dawn", "Sunrise", "Early Morning", "Late Morning", "Afternoon",
         "Evening", "Sunset", "Twilight", "Night", "Midnight")
MULTIPLIERS = range(1, 31)

# what is under the tyres. rain means a wet track; every sunny and cloudy value is a dry one
DRY, WET = "dry", "wet"
SURFACES = (DRY, WET)


def label(code: str) -> str:
    """a value as it is shown: the code, then the game's words."""
    return f"{code} {WEATHER[code]}"


def surface(code: str) -> str:
    return WET if code in RAIN else DRY


def times_between(earliest: str | None, latest: str | None) -> tuple[str, ...]:
    """the times of day a layout offers, from its earliest to its latest; all of them when
    either end is not known."""
    if earliest not in TIMES or latest not in TIMES:
        return TIMES
    first, last = TIMES.index(earliest), TIMES.index(latest)
    return TIMES[first:last + 1] if first <= last else TIMES


def offered(track=None) -> dict:
    """what a lobby at this layout lets be chosen. track is a catalog.Track, or None when
    the layout is not known: then everything is offered and nothing is said about rain."""
    rain = None if track is None else track.rain
    return {
        "weather": [code for code in WEATHER if rain is not False or code not in RAIN],
        "rain": rain,
        "times": list(times_between(getattr(track, "earliest", None),
                                    getattr(track, "latest", None))),
    }


def block_at(blocks, elapsed_ms: int) -> int | None:
    """which block of custom weather a moment of the race falls in, counted from 0. the last
    block stands for whatever of the race is left after it. None with no blocks."""
    if not blocks:
        return None
    return min(max(int(elapsed_ms), 0) // BLOCK_MS, len(blocks) - 1)


def against(settings, track) -> list[str]:
    """where what was entered is not what the database says this layout offers, in plain
    statements. nothing is refused on it: the database may be the one that is wrong."""
    if track is None:
        return []
    said = []
    codes = [code for code in (settings.weather, *settings.weather_blocks) if code in RAIN]
    if codes and track.rain is False:
        said.append(f"{track.name} is listed as having no rain, and {codes[0]} is rain")
    allowed = times_between(track.earliest, track.latest)
    if settings.time_of_day and settings.time_of_day not in allowed:
        said.append(f"{track.name} is listed from {allowed[0]} to {allowed[-1]}, "
                    f"and {settings.time_of_day} is outside that")
    return said
