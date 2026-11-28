"""find the playstation on this network.

    python -m gt7endurance.tools.find              say what answered
    python -m gt7endurance.tools.find <address>    also ask that address directly
    python -m gt7endurance.tools.find json         the same as one line of json

it asks the whole network two things: which consoles are there (they answer
when on or in rest mode), and which of them is running gt7 (it answers with
telemetry). the mac and the console must be on the same network. this is how
the dashboard app fills in the console's address.
"""

import asyncio
import json
import sys

from gt7endurance.telemetry.discover import search


def main() -> None:
    args = sys.argv[1:]
    as_json = args[:1] == ["json"]
    result = asyncio.run(search(also=tuple(args[1:] if as_json else args)))
    if as_json:
        print(json.dumps(result.as_dict()))
        return
    for note in result.notes:
        print(f"note: {note}")
    for console in result.consoles:
        print(console.describe())
    pick = result.pick
    if not result.consoles:
        print("no console answered. Is the PS5 on, and on the same network as this machine?")
    elif pick is None:
        print("more than one console could be the one: give its address to the other tools")
    else:
        print(f"use {pick.address}")


if __name__ == "__main__":
    main()
