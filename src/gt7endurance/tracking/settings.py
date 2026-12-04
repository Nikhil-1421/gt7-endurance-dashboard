"""race settings the driver enters before the race.

these are the gran turismo 7 race settings that change what the tracker can
say. the game does not report any of them, so they are entered. settings the
tracker can measure for itself are not asked for: the fuel at the start is
read from the car, and the fuel consumption rate shows in the fuel used per
lap.
"""

from dataclasses import asdict, dataclass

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
    return RaceSettings(
        usable_tyres=usable,
        required_tyres=required,
        min_pit_stops=_number(data.get("min_pit_stops"), "minimum pit stops", 0, 99, True) or 0,
        refuel_lps=_number(data.get("refuel_lps"), "refuelling speed", 0.1, 100.0, False),
        stop_loss_ms=stop_loss,
        tyre_wear=_number(data.get("tyre_wear"), "tyre wear rate", 0, MAX_RATE, True),
        fuel_use=_number(data.get("fuel_use"), "fuel consumption rate", 0, MAX_RATE, True),
        start=_start(data.get("start")),
    )
