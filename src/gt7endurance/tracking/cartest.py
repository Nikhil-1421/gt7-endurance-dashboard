"""car testing: several cars set against each other, and ranked.

the rules are those of nikhil's own testing site for tnf season 6 (tnf6-testing, january
2027), which this takes the place of. there a run was typed in; here a run is a stint as
practice finds it, so the laps, the fuel a lap and how long a set lasts are measured.

- a run is one car, by one driver, at one track, on one compound, under one set of
  conditions. a full run has four laps that count; a shorter one is shown and not scored.
- cars are set against each other only where the driver, track, compound and conditions
  are the same, and only once two cars have a full run there.
- a score runs from 0 to 100 and is made of five parts: the average lap, how long the
  tyres last, how the car felt, the fuel a lap and the fastest lap. a part a car has
  nothing for is left out, and the rest count for more. the weights are the driver's to
  change; they start as they were on his site.
- wet-weather tyres are shown on a track's board and are not scored.
- how long the tyres last is read off a photograph of the game's tyre bars after a run,
  as on his site: the most worn corner, over the laps the set did, is the wear a lap.
  where no photograph was taken it is the laps a set lasted before time was lost lap
  after lap, which practice finds. cars are marked on one or the other, never a mix.

nothing here reads a clock or a file: runs go in, a ranking comes out, and every figure
in it can be worked out again by hand from the runs.
"""

from dataclasses import dataclass, field
from fractions import Fraction

PARTS = ("pace", "tyres", "feel", "fuel", "best")
WEIGHTS = {"pace": 40, "tyres": 30, "feel": 15, "fuel": 10, "best": 5}
FEEL = ("cornering", "braking", "traction", "stability", "kerbs")
FEEL_LOW, FEEL_HIGH = 1, 5
# laps that count before a run is a full one
FULL_RUN = 4
# a lap one percent slower than the quickest costs this much of the hundred
PER_PERCENT = 25
UNSCORED = frozenset({"IM", "W"})
CORNERS = ("fl", "fr", "rl", "rr")
# a set is taken to be finished with this much of its most worn tyre left
WORN_OUT = 10
LAPS_AT_MOST = 999

RULED_OUT = "ruled out"
NO_LAPS = "no lap times yet"
TOO_SHORT = "too short"
ALONE = "needs a second car"


@dataclass(frozen=True)
class Run:
    car: str
    track: str
    compound: str
    driver: str = ""
    # what the laps were driven under, as a tuple that two runs share only when it was the same
    conditions: tuple = ()
    # laps that count: timed, whole, not at a stop
    clean: int = 0
    best_ms: int | None = None
    average_ms: Fraction | int | None = None
    # laps a set lasts before time is lost lap after lap
    life: int | None = None
    # percent of the most worn tyre used up a lap, where the tyres were photographed
    wear_rate: Fraction | None = None
    fuel_per_lap: float | None = None
    # 1 to 5 for any of FEEL
    feel: dict = field(default_factory=dict)
    ruled_out: bool = False

    @property
    def timed(self) -> bool:
        return self.clean > 0 and self.average_ms is not None

    @property
    def short(self) -> bool:
        return self.timed and self.clean < FULL_RUN

    @property
    def place(self) -> tuple:
        """where a run can be set against another: same driver, track, compound, conditions."""
        return self.driver, self.track, self.compound, self.conditions


@dataclass(frozen=True)
class Wear:
    # the corner with the least left
    worst: str
    # percent of it used up a lap
    rate: Fraction
    # laps a set lasts at that rate, down to WORN_OUT; none where nothing was worn
    life: int | None


def wear_given(left: dict, laps) -> tuple[dict, int]:
    """what was left of the four tyres and the laps they had done, as they may be kept."""
    if set(left) != set(CORNERS):
        raise ValueError("what is left is given for the four tyres: fl, fr, rl, rr")
    for corner, share in left.items():
        if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 <= share <= 100:
            raise ValueError(f"what is left of the {corner} tyre is from 0 to 100 percent")
    if isinstance(laps, bool) or not isinstance(laps, int) or not 1 <= laps <= LAPS_AT_MOST:
        raise ValueError(f"the laps on the tyres are a whole number from 1 to {LAPS_AT_MOST}")
    return {corner: left[corner] for corner in CORNERS}, laps


def wear(left: dict, laps: int) -> Wear:
    """how fast a set wears, from what was left of it after so many laps."""
    left, laps = wear_given(left, laps)
    worst = min(CORNERS, key=lambda corner: (left[corner], CORNERS.index(corner)))
    rate = (100 - Fraction(left[worst])) / laps
    return Wear(worst, rate, (100 - WORN_OUT) // rate if rate > 0 else None)


@dataclass(frozen=True)
class Scored:
    car: str
    score: Fraction
    # each part there is something for, 0 to 100
    parts: dict
    # how many times its pace was set against another car's
    tests: int
    tracks: int
    ruled_out: bool


@dataclass(frozen=True)
class Waiting:
    car: str
    why: str
    # the most laps that count in any of its runs, for a car whose runs are all too short
    clean: int = 0


@dataclass(frozen=True)
class Ranking:
    scored: tuple[Scored, ...]
    waiting: tuple[Waiting, ...]
    weights: dict


@dataclass(frozen=True)
class BoardRow:
    run: Run
    # behind the first row, in what the board is sorted by; none for the first
    gap_ms: Fraction | None


def _mean(values) -> Fraction:
    values = [Fraction(v) for v in values]
    return sum(values, Fraction(0)) / len(values)


def _clamp(value: Fraction) -> Fraction:
    return max(Fraction(0), min(Fraction(100), value))


def weights_given(weights: dict | None) -> dict:
    """the weights to rank by: the usual ones, with any the driver has changed."""
    if weights is None:
        return dict(WEIGHTS)
    unknown = set(weights) - set(PARTS)
    if unknown:
        raise ValueError(f"not a part of the score: {', '.join(sorted(unknown))}")
    given = {part: weights.get(part, WEIGHTS[part]) for part in PARTS}
    for part, weight in given.items():
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or weight < 0 or weight > 100:
            raise ValueError(f"the weight of {part} must be from 0 to 100")
    if not any(given.values()):
        raise ValueError("at least one part of the score must count")
    return given


def feel_given(feel: dict) -> dict:
    """how a car felt, as it may be kept: whole marks from 1 to 5 for the things in FEEL."""
    unknown = set(feel) - set(FEEL)
    if unknown:
        raise ValueError(f"not something a car is marked on: {', '.join(sorted(unknown))}")
    for what, mark in feel.items():
        if isinstance(mark, bool) or not isinstance(mark, int) or not FEEL_LOW <= mark <= FEEL_HIGH:
            raise ValueError(f"{what} is marked from {FEEL_LOW} to {FEEL_HIGH}")
    return {what: feel[what] for what in FEEL if what in feel}


def best_runs(runs) -> list[Run]:
    """one run for each car at each place: a full one before a short one, then the quicker."""
    kept: dict[tuple, Run] = {}
    for run in runs:
        if not run.timed:
            continue
        key = (run.car, *run.place)
        old = kept.get(key)
        if old is None or (old.short, Fraction(old.average_ms)) > (run.short, Fraction(run.average_ms)):
            kept[key] = run
    return list(kept.values())


def rank(runs, weights: dict | None = None) -> Ranking:
    """the cars in order of score, and the cars that cannot be scored yet, with why."""
    weights = weights_given(weights)
    runs = [run for run in runs if run.compound not in UNSCORED]
    places: dict[tuple, list[Run]] = {}
    for run in best_runs(runs):
        if not run.short:
            places.setdefault(run.place, []).append(run)

    marks: dict[str, dict[str, list[Fraction]]] = {}

    def mark(car: str, part: str, value: Fraction) -> None:
        marks.setdefault(car, {}).setdefault(part, []).append(_clamp(value))

    for there in places.values():
        if len(there) < 2:
            continue
        average = min(Fraction(run.average_ms) for run in there)
        best = min(run.best_ms for run in there)
        rates = [run.wear_rate for run in there if run.wear_rate]
        lives = [run.life for run in there if run.life]
        fuels = [Fraction(run.fuel_per_lap) for run in there if run.fuel_per_lap]
        for run in there:
            mark(run.car, "pace", 100 - (Fraction(run.average_ms) / average - 1) * 100 * PER_PERCENT)
            mark(run.car, "best", 100 - (Fraction(run.best_ms, best) - 1) * 100 * PER_PERCENT)
            # a part is marked only where two cars have it, so that one car is not set against itself
            if len(rates) > 1:
                if run.wear_rate:
                    mark(run.car, "tyres", min(rates) / run.wear_rate * 100)
            elif run.life and len(lives) > 1:
                mark(run.car, "tyres", Fraction(run.life, max(lives)) * 100)
            if run.fuel_per_lap and len(fuels) > 1:
                mark(run.car, "fuel", min(fuels) / Fraction(run.fuel_per_lap) * 100)

    scored, waiting = [], []
    for car in sorted({run.car for run in runs}):
        mine = [run for run in runs if run.car == car]
        out = any(run.ruled_out for run in mine)
        if car not in marks:
            timed = [run for run in mine if run.timed]
            if all(run.ruled_out for run in mine):
                waiting.append(Waiting(car, RULED_OUT))
            elif not timed:
                waiting.append(Waiting(car, NO_LAPS))
            elif all(run.short for run in timed):
                waiting.append(Waiting(car, TOO_SHORT, max(run.clean for run in timed)))
            else:
                waiting.append(Waiting(car, ALONE))
            continue
        parts = {part: _mean(values) for part, values in marks[car].items()}
        felt = [_mean(run.feel.values()) for run in mine if run.feel]
        if felt:
            parts["feel"] = (_mean(felt) - FEEL_LOW) * Fraction(100, FEEL_HIGH - FEEL_LOW)
        counted = {part: value for part, value in parts.items() if weights[part]}
        total = sum(weights[part] for part in counted)
        # every part it has may have been given no weight: then there is nothing to rank it by
        score = sum(value * weights[part] for part, value in counted.items()) / total if total else Fraction(0)
        scored.append(Scored(car=car, score=score, parts={part: parts[part] for part in PARTS if part in parts},
                             tests=len(marks[car]["pace"]),
                             tracks=len({run.track for run in mine if run.timed}), ruled_out=out))
    scored.sort(key=lambda one: (one.ruled_out, -one.score, one.car))
    waiting.sort(key=lambda one: (one.why == RULED_OUT, one.car))
    return Ranking(tuple(scored), tuple(waiting), weights)


def board(runs, track: str, compound: str | None = None, driver: str | None = None,
          by: str = "average") -> list[BoardRow]:
    """one track's runs, quickest first, by the average lap or by the fastest."""
    if by not in ("average", "best"):
        raise ValueError("a board is in order of the average lap or of the fastest")
    figure = (lambda run: Fraction(run.average_ms)) if by == "average" else (lambda run: Fraction(run.best_ms))
    here = [run for run in best_runs(runs) if run.track == track
            and (compound is None or run.compound == compound) and (driver is None or run.driver == driver)]
    here.sort(key=lambda run: (figure(run), run.car, run.compound, run.driver))
    return [BoardRow(run, figure(run) - figure(here[0]) if index else None) for index, run in enumerate(here)]


def by_track(runs, tracks) -> dict:
    """each car's best average lap at each track, on whichever compound it was: car, then track."""
    found: dict[str, dict[str, Run]] = {}
    for run in best_runs(runs):
        if run.track not in tracks:
            continue
        at = found.setdefault(run.car, {})
        if run.track not in at or Fraction(run.average_ms) < Fraction(at[run.track].average_ms):
            at[run.track] = run
    return found


@dataclass(frozen=True)
class Next:
    """something worth testing next. what: 'finish' a run that is too short, a 'second'
    compound for the leading car, a 'rival' for a car with nothing beside it."""
    what: str
    car: str
    track: str
    compound: str


def worth_testing(runs, ranking: Ranking, at_most: int = 5) -> list[Next]:
    """what to drive next so that more of the cars can be told apart."""
    best, found = best_runs([run for run in runs if run.compound not in UNSCORED]), []
    for run in sorted((run for run in best if run.short), key=lambda run: (run.car, run.track, run.compound)):
        found.append(Next("finish", run.car, run.track, run.compound))
    lead = next((one for one in ranking.scored if not one.ruled_out), None)
    if lead:
        mine = [run for run in best if run.car == lead.car]
        for run in sorted(mine, key=lambda run: (run.track, run.compound)):
            if not any(other.track == run.track and other.compound != run.compound for other in mine):
                found.append(Next("second", run.car, run.track, run.compound))
                break
    alone = next((one for one in ranking.waiting if one.why == ALONE), None)
    if alone:
        run = min((run for run in best if run.car == alone.car and not run.short),
                  key=lambda run: (run.track, run.compound), default=None)
        if run:
            found.append(Next("rival", run.car, run.track, run.compound))
    return found[:at_most]
