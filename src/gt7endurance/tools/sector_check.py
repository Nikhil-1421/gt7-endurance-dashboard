"""
confirm the sector map against live packets.

the map was derived offline from calibration captures. this points it at the
running game and checks it holds: that the track is recognised from the car's
path, that the splits we compute land where gt7's own splits land, and that
every lap we assemble adds up to the lap time gt7 reports.

    python -m gt7endurance.tools.sector_check 192.168.1.42          against the console
    python -m gt7endurance.tools.sector_check 192.168.1.42 600      the same, for ten minutes
    python -m gt7endurance.tools.sector_check replay capture.csv    against a saved capture

the live run is the real test. the replay exercises the same code path with
no console attached, but a capture csv carries no tyre rotation or radius, so
slip and the tyre panel sit idle there and the tool says so.

what to watch, live: after each lap the tool prints our splits and gt7's lap
time. gt7 shows you its own sector times on screen at the same moment -- if
those match the printed splits, the map is confirmed for that track.
"""

import csv
import sys
import time

from gt7endurance.sectors.live import LiveSession
from gt7endurance.sectors.map import LapDone, Split
from gt7endurance.sectors.packet import Frame

NOMINAL_RADIUS_M = 0.33


def frame_from_row(r):
    """build a Frame from a tools/sector_capture.py csv row.

    the capture stored what the sector work needed, not the whole packet, so
    the tyre fields beyond temperature are absent. rotation is set to exactly
    match road speed, which reads as zero slip and keeps the tyre model quiet
    rather than feeding it invented numbers."""
    g = lambda k, d=0.0: float(r[k]) if r.get(k) else d
    speed = g("speed_kmh")
    rps = speed / 3.6 / NOMINAL_RADIUS_M
    temps = (g("tyre_fl"), g("tyre_fr"), g("tyre_rl"), g("tyre_rr"))
    return Frame(
        packet_id=int(r["packet_id"]), lap=int(r["lap"] or 0),
        total_laps=0, prerace_position=0, prerace_cars=0,
        lap_time_s=g("lap_time_s", None) if r.get("lap_time_s") else None,
        last_lap_s=g("last_lap_s", None) if r.get("last_lap_s") else None,
        best_lap_s=g("best_lap_s", None) if r.get("best_lap_s") else None,
        x=g("x"), y=g("y"), z=g("z"), speed_kmh=speed, rpm=g("rpm"),
        gear=int(g("gear")), suggested_gear=None,
        throttle=g("throttle"), brake=g("brake"), clutch=0.0,
        fuel_l=g("fuel"), fuel_capacity_l=100.0,
        oil_temp_c=0.0, water_temp_c=0.0, turbo_bar=0.0,
        tyre_temp_c=temps,
        tyre_radius_m=(NOMINAL_RADIUS_M,) * 4,
        tyre_rps=(rps,) * 4,
        suspension_m=(0.0,) * 4,
        surface=("", "", "", ""),
        on_track=bool(int(r.get("on_track") or 0)),
        paused=bool(int(r.get("paused") or 0)),
        in_gear=True, rev_limit=False, hand_brake=False, lights=False,
        tcs_active=False, asm_active=False,
        car_id=0, car_category=None, layout="replay",
        # the captures were recorded with the 'C' heartbeat, so the
        # frames they came from were the full layout. saying 0 here
        # makes a replay look like a short packet, which hides the
        # difference between "no clock in this layout" and "gt7 just
        # invalidated the lap".
        raw_len=368,
    )


def show(ev, session):
    if isinstance(ev, Split):
        d = session.delta.sector_deltas("previous")
        tail = ""
        for sd in d:
            if sd.sector == ev.sector and not sd.live:
                tail = f"   {sd.delta_s:+.3f} vs previous lap"
        print(f"   S{ev.sector} {ev.time_s:7.3f}s"
              f"{'  (best)' if ev.best else '        '}{tail}")
    elif isinstance(ev, LapDone):
        splits = " ".join(f"{t:.3f}" for t in ev.sectors)
        gt7 = session.frame.last_lap_s
        mark = "ok" if ev.complete else "incomplete"
        line = f"  lap {ev.lap}: {ev.time_s:8.3f}s  [{splits}]  {mark}"
        if gt7:
            line += f"   gt7 says {gt7:.3f}s  (diff {ev.time_s - gt7:+.3f}s)"
        print(line)


def run_replay(path):
    session = LiveSession("0.0.0.0")
    print(f"replaying {path}\n")
    rows = [r for r in csv.DictReader(open(path))]
    rows.sort(key=lambda r: int(r["packet_id"]))
    named = False
    t = 0.0
    for r in rows:
        if not r.get("x"):
            continue
        t += 1 / 60.0
        for ev in session.feed(frame_from_row(r), now=t):
            if not named and session.track:
                named = True
            show(ev, session)
        if session.track and not named:
            named = True
            print(f"  track: {session.match}")
            if not session.match.certain:
                print(f"    shares tarmac with: "
                      f"{', '.join(session.match.tied[1:])}")
            print()

    snap = session.snapshot()
    print(f"\n  identified: {snap['track']}")
    print(f"  packets:    {snap['packets']}")
    print(f"  best sectors: "
          f"{' '.join('-' if s is None else f'{s:.3f}' for s in snap.get('best_sectors', []))}")
    print(f"  theoretical best: {snap.get('theoretical_best_s')}")
    print("\n  tyre slip is idle in replay: a capture csv has temperature but "
          "no\n  wheel rotation or radius, so there is nothing to compute it from.")
    return 0 if session.track else 1


def run_live(ip, seconds):
    session = LiveSession(ip)
    session.start()
    print(f"listening for gt7 on {ip}; drive a few laps. ctrl+c to stop.\n")
    seen = 0
    named = False
    deadline = time.time() + seconds if seconds else None
    try:
        while deadline is None or time.time() < deadline:
            time.sleep(0.25)
            if session.error:
                print(f"\r{session.error}", end="", flush=True)
                continue
            if not session.connected:
                print("\rwaiting for packets...", end="", flush=True)
                continue
            if session.track and not named:
                named = True
                f = session.frame
                print(f"\rpacket layout {f.layout} ({f.raw_len} bytes)      ")
                print(f"track: {session.match}")
                if not session.match.certain:
                    print(f"  shares tarmac with: "
                          f"{', '.join(session.match.tied[1:])}")
                # judge the LAYOUT, not whatever the clock happens to read
                # right now: it is legitimately absent in the pits and while a
                # lap is invalidated.
                if f.raw_len < 0x160:
                    print(f"  WARNING: this {f.raw_len}-byte layout carries no "
                          f"live lap clock, so sector timing cannot run. the "
                          f"console did not answer the 'C' request.")
                print()
            while len(session.recent_events) > seen:
                evs = list(session.recent_events)
                for ev in evs[seen:]:
                    show(ev, session)
                seen = len(evs)
            if session.track and session.position:
                s = session.snapshot()
                d = s.get("delta_best")
                print(f"\r  S{s['sector']}  {s['dist_m']:6.0f} m "
                      f"({s['lap_frac']*100:4.1f}%)  "
                      f"off line {s['off_line_m']:4.1f} m  "
                      f"delta {'-' if d is None else f'{d:+.3f}'}   ",
                      end="", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        session.stop()

    print("\n")
    snap = session.snapshot()
    if not snap["packets"]:
        print("no packets arrived. check the console ip, that gt7 is running, "
              "and that\nnothing else on this machine is already bound to "
              "port 33740.")
        return 1
    print(f"  {snap['packets']} packets, layout {snap['layout']}")
    print(f"  track: {snap['track'] or 'not identified'}")
    if snap.get("best_sectors"):
        print(f"  best sectors: "
              f"{' '.join('-' if s is None else f'{s:.3f}' for s in snap['best_sectors'])}")
    pl = snap.get("pace_loss")
    if pl:
        print(f"  pace loss after {pl['laps_on_tyres']} laps: "
              f"{pl['total_s']:+.3f}s")
    return 0


def main():
    args = sys.argv[1:]
    if args[:1] == ["replay"] and len(args) == 2:
        return run_replay(args[1])
    if not args or args[0] == "replay":
        print(__doc__.strip())
        return 2
    return run_live(args[0], int(args[1]) if len(args) > 1 else 0)


if __name__ == "__main__":
    sys.exit(main())
