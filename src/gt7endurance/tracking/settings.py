"""race settings the driver enters before the race.

these are the gran turismo 7 race settings that change what the tracker can
say. the game does not report any of them, so they are entered. settings the
tracker can measure for itself are not asked for: the fuel at the start is
read from the car, and the fuel consumption rate shows in the fuel used per
lap.
"""

from dataclasses import asdict, dataclass

from gt7endurance.tracking import weather as weather_rules
from gt7endurance.tracking.tyres import COMPOUNDS

MAX_RATE = 50
# how the race starts. the game offers more kinds than two, but what matters to the tracker
# is whether the cars stand on a grid or cross the line already moving
STARTS = ("grid", "rolling")


@dataclass(frozen=True)
class RaceSettings:
    # 'usable tyres': the compounds allowed in the race. empty when not given
    usable_tyres: tuple[str, ...] = ()
    # 'required tyre type change': every compound listed has to be used
    required_tyres: tuple[str, ...] = ()
    # 'minimum no. of pit stops'
    min_pit_stops: int = 0
    # 'refuelling speed', litres a second
    refuel_lps: float | None = None
    # what a stop is expected to cost before refuelling; used until one is measured
    stop_loss_ms: int | None = None
    # 'tyre wear rate' and 'fuel consumption rate': 0 is off, otherwise the multiplier.
    # kept with the session, not used in any calculation
    tyre_wear: int | None = None
    fuel_use: int | None = None
    # 'start type': a grid or a rolling start. None when not given
    start: str | None = None
    # 'weather selection method': preset (one value) or custom (a value for each five
    # minutes of a timed race). None when nothing about the weather was given
    weather_method: str | None = None
    # the preset value, by its code: "S01"
    weather: str | None = None
    # custom weather: the value of each block, in order
    weather_blocks: tuple[str, ...] = ()
    # 'equal conditions', which the game offers with preset weather only
    equal_conditions: bool | None = None
    # 'time of day', by the game's name for it
    time_of_day: str | None = None
    # 'variable time speed ratio': how many times faster than the clock the day passes
    time_multiplier: int | None = None

    def as_dict(self) -> dict:
        return {key: list(value) if isinstance(value, tuple) else value
                for key, value in asdict(self).items()}


def _compounds(value, name: str) -> tuple[str, ...]:
    chosen = [str(code) for code in (value or ())]
    unknown = [code for code in chosen if code not in COMPOUNDS]
    if unknown:
        raise ValueError(f"{name}: {', '.join(unknown)} is not one of {', '.join(COMPOUNDS)}")
    # kept in the game's order, without repeats
    return tuple(code for code in COMPOUNDS if code in chosen)


def _number(value, name: str, low, high, whole: bool):
    if value is None or value == "":
        return None
    try:
        number = int(value) if whole else float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None
    if isinstance(value, bool) or (whole and number != float(value)) or not low <= number <= high:
        raise ValueError(f"{name} must be {'a whole number ' if whole else ''}"
                         f"from {low} to {high}")
    return number


def _start(value) -> str | None:
    if value is None or value == "":
        return None
    if value not in STARTS:
        raise ValueError(f"the start must be one of {', '.join(STARTS)}")
    return value


def _weather(data: dict) -> tuple:
    """the method, the preset value and the custom blocks, each checked against the game's
    lists and against each other."""
    method = data.get("weather_method") or None
    code = data.get("weather") or None
    blocks = tuple(str(value) for value in (data.get("weather_blocks") or ()))
    if method is not None and method not in weather_rules.METHODS:
        raise ValueError(f"the weather is chosen as one of {', '.join(weather_rules.METHODS)}")
    unknown = [value for value in (code, *blocks) if value is not None
               and value not in weather_rules.WEATHER]
    if unknown:
        raise ValueError(f"{unknown[0]} is not a weather value: they run S01 to S18, "
                         f"C01 to C06 and R01 to R08")
    if code and blocks:
        raise ValueError("the weather is one preset value or custom blocks, not both")
    if method is None:
        method = weather_rules.PRESET if code else weather_rules.CUSTOM if blocks else None
    if method == weather_rules.PRESET and blocks:
        raise ValueError("preset weather is one value: the blocks belong to custom weather")
    if method == weather_rules.CUSTOM and code:
        raise ValueError("custom weather is given block by block, not as one value")
    if len(blocks) > weather_rules.MAX_BLOCKS:
        raise ValueError(f"custom weather has {weather_rules.MAX_BLOCKS} blocks at most")
    return method, code, blocks


def _equal(value, method: str | None) -> bool | None:
    if value is None or value == "":
        return None
    if not isinstance(value, bool):
        raise ValueError("equal conditions is on or off")
    if method == weather_rules.CUSTOM:
        raise ValueError("equal conditions is offered with preset weather only")
    return value


def _time_of_day(value) -> str | None:
    if value is None or value == "":
        return None
    if value not in weather_rules.TIMES:
        raise ValueError(f"the time of day is one of {', '.join(weather_rules.TIMES)}")
    return value


# the car's own settings that a driver changes between runs or from the cockpit. none of
# them is in the telemetry, so they are entered; all are optional
ABS = ("default", "weak", "off")
# the two of the lobby's settings that decide how long tyres and fuel last
LOBBY_CONDITIONS = ("tyre_wear", "fuel_use")
# whether the track is dry or wet: what the weather entered makes it, or what the driver says.
# one sunny value against another is not taken to matter, so the value itself is not a condition
SURFACE = "surface"


def parse_setup(data: dict | None) -> dict:
    """the car's settings as entered, with what was left blank left out."""
    data = data or {}
    unknown = set(data) - {"tcs", "brake_balance", "abs", "note"}
    if unknown:
        raise ValueError(f"unknown car setting: {', '.join(sorted(unknown))}")
    setup = {}
    tcs = _number(data.get("tcs"), "traction control", 0, 5, True)
    balance = _number(data.get("brake_balance"), "brake balance", -5, 5, True)
    if tcs is not None:
        setup["tcs"] = tcs
    if balance is not None:
        setup["brake_balance"] = balance
    if data.get("abs") not in (None, ""):
        if data["abs"] not in ABS:
            raise ValueError(f"abs is one of {', '.join(ABS)}")
        setup["abs"] = data["abs"]
    note = str(data.get("note") or "").strip()
    if len(note) > 80:
        raise ValueError("keep the note to 80 characters")
    if note:
        setup["note"] = note
    return setup


def describe(conditions: dict) -> str:
    """conditions in a few words, for a table: 'wet, wear 5x, TC 2, BB +1'."""
    parts = []
    if conditions.get(SURFACE):
        parts.append(conditions[SURFACE])
    for key, label in (("tyre_wear", "wear"), ("fuel_use", "fuel")):
        if conditions.get(key) is not None:
            parts.append(f"{label} off" if conditions[key] == 0 else f"{label} {conditions[key]}x")
    if conditions.get("tcs") is not None:
        parts.append(f"TC {conditions['tcs']}")
    if conditions.get("brake_balance") is not None:
        parts.append(f"BB {conditions['brake_balance']:+d}")
    if conditions.get("abs"):
        parts.append(f"ABS {conditions['abs']}")
    if conditions.get("note"):
        parts.append(conditions["note"])
    return ", ".join(parts)


def parse(data: dict | None) -> RaceSettings:
    """settings from what was entered or stored. raises ValueError on anything out of range."""
    data = data or {}
    unknown = set(data) - set(RaceSettings.__dataclass_fields__)
    if unknown:
        raise ValueError(f"unknown race setting: {', '.join(sorted(unknown))}")
    usable = _compounds(data.get("usable_tyres"), "usable tyres")
    required = _compounds(data.get("required_tyres"), "required tyres")
    banned = [code for code in required if usable and code not in usable]
    if banned:
        raise ValueError(f"required tyres {', '.join(banned)} are not among the usable tyres")
    stop_loss = _number(data.get("stop_loss_ms"), "time lost at a stop", 1_000, 600_000, True)
    method, code, blocks = _weather(data)
    return RaceSettings(
        usable_tyres=usable,
        required_tyres=required,
        min_pit_stops=_number(data.get("min_pit_stops"), "minimum pit stops", 0, 99, True) or 0,
        refuel_lps=_number(data.get("refuel_lps"), "refuelling speed", 0.1, 100.0, False),
        stop_loss_ms=stop_loss,
        tyre_wear=_number(data.get("tyre_wear"), "tyre wear rate", 0, MAX_RATE, True),
        fuel_use=_number(data.get("fuel_use"), "fuel consumption rate", 0, MAX_RATE, True),
        start=_start(data.get("start")),
        weather_method=method,
        weather=code,
        weather_blocks=blocks,
        equal_conditions=_equal(data.get("equal_conditions"), method),
        time_of_day=_time_of_day(data.get("time_of_day")),
        time_multiplier=_number(data.get("time_multiplier"), "the time multiplier",
                                weather_rules.MULTIPLIERS[0], weather_rules.MULTIPLIERS[-1], True),
    )
