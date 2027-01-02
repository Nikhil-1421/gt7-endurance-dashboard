# Sekka

Sekka (石火, the spark struck from a flint) was called GT7 Endurance Tracker until
v0.3.0-b16. Its data folder and the repository keep that first name.

Tracks a Gran Turismo 7 endurance race from the game's live telemetry: laps, pace, pit
stops, and how many more laps fit in the time remaining.

**Status: milestone 4 of 5.** Telemetry reception and decoding, the session clock, lap
recording, storage, car and track recognition, pit stop detection, and the pace, fuel
and remaining-lap calculations work and are tested, including against PS5 recordings.
The dashboard app has tracked a 40-minute race at Le Mans with a pit stop. What the
recordings showed is in [docs/telemetry-protocol.md](docs/telemetry-protocol.md).

Where the project goes from here, and in what order, is in
[docs/roadmap.md](docs/roadmap.md).

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Try it against the PS5

The computer and the PS5 must be on the same network, and the computer must allow
incoming UDP on port 33740. GT7 needs to be running.

```bash
python -m gt7endurance.tools.find       # which PlayStation is on this network
python -m gt7endurance.tools.watch      # live status, one line a second
python -m gt7endurance.tools.record     # save raw packets to a .gt7cap file
```

The tools find the PS5 by themselves. `find` shows what answered: each console's name
and address, whether it is on or in rest mode, and whether it is sending GT7 telemetry.
The search asks the whole network two things: Sony's own console discovery, which a
PS4 or PS5 answers when it is on or in rest mode, and the GT7 heartbeat, which a
console with the game running answers with telemetry. When one console is sending
telemetry, or only one console is there, that one is used.

If nothing is found, or there is more than one console to choose from, give the address
as the first argument (`watch 192.168.1.42`) or in `GT7_IP`. It is on the PS5 under
Settings → Network → Connection Status → View Connection Status. The search does not
cross from one network to another, so a guest Wi-Fi or a router that keeps devices
apart will hide the console. On a Mac, the app running the search must be allowed onto
the local network (System Settings → Privacy & Security → Local Network).

Finding consoles has been tested against stand-ins, not yet against a PS5.

`watch` prints the link status, packet counters, and the lap, lap time, fuel and flag
values from the latest packet. Values are marked "last known" with their age whenever
the link is not live.

## Track a session

```bash
python -m gt7endurance.tools.track 480
```

The argument is the session length in minutes; the PS5's address can go before it
(`track 192.168.1.42 480`) when it should not be searched for. Launch it before the
race starts. From there it runs by itself:

- the car is named from its id in telemetry;
- the session clock starts when the game's lap counter goes from 0 to 1, with the car
  on the road; started with the race already running, it joins when the next lap begins;
- the track is recognised at the first crossing of the finish line;
- each completed lap is printed and stored (lap 1 is a start lap and is kept out of
  pace);
- each lap's tyre surface temperatures are stored with it: the average, lowest and
  highest reading for each of the four tyres;
- every five seconds it prints elapsed and remaining time, an estimated current lap
  time, and the projected number of laps still to come, counting the lap that will be
  in progress when the time runs out, since a GT7 timed race lets you finish it.

If you launch it after the race has started, add `now` to start the clock at once:
`python -m gt7endurance.tools.track 480 now`.

The game does not report which tyre compound is fitted, so that is entered by hand.
From a second terminal, while the session runs:

```bash
python -m gt7endurance.tools.track tyres RM      # racing mediums, from the lap being driven
python -m gt7endurance.tools.track tyres RS 31   # racing softs, from lap 31
```

The codes are CH CM CS, SH SM SS, RH RM RS, IM, W, DIRT and SNOW. A compound applies
from its lap until the next one is entered. It does not carry over if the game session
is restarted, because the tracker cannot know what a restarted session starts on.

Every packet received is also saved to `data/captures/`, about 66 MB an hour. Those
files are what lets a race be examined afterwards, so there is no need to run `record`
separately.

Ctrl-C leaves the session running. `python -m gt7endurance.tools.track 192.168.1.42`
resumes it with its clock and laps intact, and records any lap that finished in
between. `python -m gt7endurance.tools.track end` ends it. Sessions are stored in
`data/sessions.db` under the folder you run the command from.

Without a PS5, a fake console streams made-up packets on localhost:

```bash
PYTHONPATH=src:tests python tests/fake_console.py 5 &   # a "lap" every 5 seconds
python -m gt7endurance.tools.watch 127.0.0.1
```

## Dashboard app

The dashboard shows what the tracker reports: laps to go, time remaining, live tyre
temperatures, the stint delta, fuel to the flag, pit stops, pace, and the lap list.
It is one page, `src/gt7endurance/web/dashboard.html`, and there are two ways to run it.

**As an app of its own.** This is what a release contains, and what anyone else uses.
[QUICKSTART.md](QUICKSTART.md) is the page for them.

```bash
python -m gt7endurance
```

It starts the tracker, serves the page to this computer only, opens it in the browser
and shows a small window to reopen it from and to quit with. Sessions and recordings go
to the user's own data folder (`GT7_DATA_DIR` moves it), not this one. The page talks to
the tracker over local HTTP (`web/local.py`): commands are posted, messages arrive as a
stream.

**As a Claude artifact**, [GT7 Endurance Tracker](https://claude.ai/artifact/MG47KrMyz2Uq4HzMTcsu43),
installed as a Mac app from the Claude desktop app. Installed, it starts the tracker
itself (`python -m gt7endurance.tools.serve` from this folder's `.venv`) and keeps its
data in this folder's `data/`. This only works on the Mac that has the project.

The same page serves both. It uses the desktop app when there is one, and the tracker
that served it otherwise.

### Building a release

`.github/workflows/release.yml` builds the app for macOS and Windows with PyInstaller
(`packaging/`), starts each built app and has it follow a session
(`packaging/smoke.py`), and attaches the two zips to a release when a tag like `v0.2.0`
is pushed. Run by hand from the Actions tab it only produces the zips. The apps are not
signed.

### Looking at the design with no tracker

`python packaging/preview.py [folder]` writes the design preview: the dashboard page
itself, unchanged but for a line that makes it start with no tracker and a strip along the
foot to choose the screen. Every screen is drawn from the moments of the race of 2026-12-07
that the walkthroughs use, so it is the real page showing what the tracker really said: the
opening page, the form, laps, the grid, the race, a pit stop, practice, and the dialogs
opened from them. **Show with** lays over it the parts that show only sometimes: rain, saved
settings, a newer release. Each screen has its own address (`#race`, `#pit-stop`). Nothing
pressed is kept or sent. The two files it writes are published together as a Claude
artifact, again after each change to the page, which is how a change to the design is
looked at before it is released. Sessions and the phone page are not in it.

The look was settled there with Nikhil on 2027-01-02: lines of light on black, in the
blue of the wordmark, which is his own drawing. `packaging/sekka-wordmark.png` is that
drawing whole; the pages carry a smaller copy of it, and `packaging/sekka-icon.png`,
`sekka.icns` and `sekka.ico` are the app's icon, made from its S.

### Opening it and driving

The app needs nothing pressed (`tools/follow.py`). On opening it listens to the console it
listened to last, kept in `console.json` in the data folder, and says on the opening page
what it is waiting for: a console to be found, woken, or GT7 to be opened.

- **A session begins when the game first shows your car on the road**, so opening the app
  and not driving leaves nothing behind. The menus' demonstration laps do not count. Its
  recording begins with the ten seconds before.
- **A race is a race when the game shows one**, by the rules below. Everything else is
  **laps**: one page with what practice shows (stints, how long a compound lasts) and what
  qualifying shows (runs, the best lap). Pressing **practice** or **qualifying** above it
  settles which page is shown and nothing about what is recorded; it can be said, or
  changed, afterwards in Sessions.
- **What the game does not send is asked for while it runs**: a timed race's length, the
  tyres. Race settings entered before are offered to a new session and not taken unasked.
- **Nobody has to end a session.** One whose car has not been on the road for an hour is
  ended as of when it last was, except a timed race with time left. The same holds for one
  left running when the app was closed. After **End session** the next begins with the next
  time out, not with the lap in progress.
- **Opened with a race under way**, it joins at the next lap. A race of laps says that it is
  one. A timed race whose start was not seen looks like any other laps: give its length, or
  press **These laps are the race**, and the clock is put on by the laps before, as an
  estimate.
- **This is not a race** is for a car the game puts on the road already moving, which is
  taken to be starting a race: a time trial may begin that way too. None has been recorded.

**Set up by hand** is the start form as it was, for a race prepared beforehand. `GT7_BY_HAND=1`
opens the app on it and turns all of the above off. The tracker driven by commands
(`tools/serve.py`) does nothing by itself.

Tried on two recorded evenings played into an app that had only been opened: the eleven
lobby races of 2026-12-04 and the three of 2026-12-07, each found as a race of its own.

### Finding the PS5

With no console known the app searches the network for one every fifteen seconds. The only
one there is used; with more than one it asks which. A console that is known but silent is
asked after the same way: if it answers in rest mode the page says so, and if it answers
at another address it is followed there. The address can also be typed.

While tracking, if no data has arrived for ten seconds the app searches again by
itself, at most once a minute. If the same console answers at a different address,
as happens when the router hands it a new one, the tracker is pointed at it and a line
at the top says so. A different console is offered, not followed. **Find the PS5**
appears in the header whenever data is not arriving, and says what it found: the
address is right and the console is on or in rest mode, or nothing answered.

### Beside SimHub or another program that reads the game

The game sends telemetry to port 33740 of whichever computer asked for it, and one
program on a computer can hold that port. When another program has it the tracker
cannot open it; the dashboard says so, with a button, and does not sit silent.

The way round is for the other program to pass each packet on. SimHub does: its Gran
Turismo 7 settings have UDP forwarding, to an address and port (`127.0.0.1`, `33741`).
The opening page offers **Listen on port 33741** when it finds the game's port taken, and
keeps the choice; by hand, **Telemetry comes** is set to **through another program**, with
that port. Every command that takes `"ip"` takes `"relay_port"` in its place. In that
mode the tracker sends no heartbeat and looks for no console; it listens on the port
and takes a packet from whoever sends it, since it is the decryption and the packet's
magic that say what is the game's and what is not. The recording keeps each packet as
it arrived.

Two things follow. The tracker gets whichever packet the other program asked the game
for: with the short one there is no lap clock (the race clock is put right at the end
of lap 1 and not from the start) and no steering. And the other program has to pass
packets on unchanged; if it does not, they are counted as refused and the dashboard
says that something other than the game's telemetry is arriving. Neither has been seen
with SimHub itself yet: the tests and a trial run used a stand-in that holds the port
and forwards.

### The race page

A race longer than 15 laps or 20 minutes opens on a page laid out for running it, with
what a driver asks during a race above the fold of a laptop screen:

- **The race, start to flag**: the whole race as one line, measured in laps. What has
  been driven is filled in, in the colour of the tyres it was driven on (grey where
  none were entered), with a notch at each stop made. A mark shows where the car is, a
  dashed amber mark the lap the next stop is due by and what for, and the right-hand
  end is the flag. In a timed race the flag's lap is where the projection puts it, and
  is amber like every projection; in a race of a set number of laps it is the game's
  and is plain. Nothing is drawn before the start, in a warm-up, or until a lap has
  been timed.
- Then four figures: **laps to go**, **time remaining**, the **next stop** (the lap,
  what for, how far fuel and tyres each go, the stops still to make and what a stop
  costs) and the **last lap** (against the best, with the averages, the lap in
  progress and the laps done).
- Then fuel and tyres: **fuel to the flag**, **tyre life**, the **tyre surface**
  temperatures and the **tyres on the car** buttons.
- Below those: the live delta, the stint delta beside the lap list, tyre stints and
  pit stops.

How a figure is worked out is still said under it, kept to two lines: point at a note
to read all of it, or click it to open that widget's notes in full.

### Arranging the dashboard

The dashboard is a grid of widgets, 12 columns across. **A widget is moved by
dragging it**: pick it up by its title and drop it on another, to the left of that
one's middle to go before it, to the right to go after. The page scrolls when the
pointer nears its top or foot, Esc puts the widget back, and on a touch screen the
title is held for a moment first, so that a swipe still scrolls. **Layout** in the
header lists every widget with a tick to show or hide it, arrows to move it earlier or
later, − and + for its width, and for the tyre buttons and the lap list a **Condensed**
tick. The choice is kept on the device, so the Mac app and a browser each have their
own, and **Back to the default** undoes it.

Races, practice and qualifying each have their own arrangement, with what matters to
that kind of session leading the page, and **Layout** edits the one in use. Each row is
stretched to fill the width: whatever a row has to spare is shared among its widgets,
so hiding one never leaves a hole.

**Tyre colours.** Each tyre tile is coloured by how far that tyre is from its own
average on the set now fitted: no colour within 5 °C, blue when colder, red when
hotter, full colour 20 °C away. A fixed scale put every tyre in the same reddish part
of it for a whole race. There is no colour until a lap has been seen whole.

On the race page the single tiles for laps completed, last lap, overall average,
fastest lap, fuel and fuel in the tank start out hidden, since the last lap, next
stop and fuel tiles carry those figures; so do the place (it is in the header), stops
to the flag, current lap, rolling average, the pace calculator, the tyre sets table
and the race rules tile. Whatever is hidden is still worked out and is one tick away.
The race page was laid out afresh on 2026-12-06 and starts everyone on the new
arrangement once: an arrangement of the race page saved before then is not carried
over. The short-race, practice and qualifying pages keep theirs.

Tyres are coloured as the game marks them: soft red, medium yellow, hard white,
intermediate green, heavy wet blue, the same for racing, sports and comfort tyres.

The game does not report the tyre compound, so it is the one thing that may have to be
said by hand. The tracker asks only when it cannot tell:

- **One compound allowed** (the usable tyres in Race settings): the tyres are that
  compound from the start and after every stop. Nothing is tapped and nothing is asked.
- **Two allowed**, with the car on one of them: new tyres at a stop are taken to be the
  other, and shown as assumed. Tap the tyres if it was the same again.
- **Anything else**: when new tyres are seen to go on, a bar across the top of the
  dashboard asks **Which are they?** with one large button per compound. Until one is
  pressed the tyres are taken to be what came off, so tyre life and the rest carry on.
  **Leave it unconfirmed** keeps that and stops asking. If nothing is known of what
  came off either, the tyres are taken to be nothing and the bar stays for that lap and
  the next. The phone page asks the same in its tyre row.

The tracker sees that tyres were changed, at a stop, from the game's data; it never
reads which. Tyres it took to be a compound are marked wherever they are named: "by the
rules", "assumed" or "not confirmed". A press over an assumption settles it from the
lap the tyres went on.

The **Tyres on the car** row has one large button per compound: tap the one going on
while you are in the pits, or the one on the car at the start. Five are shown, the
hard, medium and soft of the family you last used plus intermediate and wet; **All
tyres** shows the rest.

A tap needs no lap number. The tracker adds up speed over the lap to tell how far round
the car is: past halfway, the lap in progress is the one coming into the pits and the
new tyres count from the next lap; before halfway they count from the lap in progress.
That holds whether the pit box is before or after the finish line. The row says which
lap a tap would count from before you tap, and afterwards offers **Lap N instead** and
**Undo**. Tapping a different compound before that lap is under way changes the pick
instead of adding a second set. After the tracker has been restarted, how far round the
car is stays unknown until the next lap begins, and a tap counts from the lap in
progress.

Each lap then shows the compound it was run on. **Tyre stints** lists each set with its
laps, the race time spent on it, its average lap and the stint lap its pace began to
fade on, under a bar that splits the race so far by tyre. The fuller **Tyre sets, as
entered** table, with fastest laps and average temperatures, is hidden by default.

### Stint delta

The game sends no sector times, so the tracker makes its own from the car's position.
The first lap it sees whole becomes the racing line, and gates are placed along it so
that each sector took the same time on that lap: about 30 seconds each, 8 sectors at
Le Mans. Every later lap is timed through the same gates.

Each row is a lap on the tyres now fitted and each cell a sector. The second lap of a
stint is set against the first, and later laps against the average of up to three laps
before them. A cell is green when time was gained, yellow when it is within 0.5% of the
reference, red when time was lost, and holds the difference in seconds; the last
column does the same for the lap with a 0.3% band. Sectors touched by the pit lane, the
race start, or a slow excursion off the racing line are marked and left out, on both
sides of the comparison, so an out lap is judged only on the sectors after the pits.

The stint is called **fading** when three laps in a row have lost time, or when the
average of the last three clean laps is more than 0.8% off the best three of the stint.
From that the app suggests a stint length for the compound, as a **Use N** button in
the tyre life tile: the laps before the fade began, or two more than you entered when
the entered length was reached with no fade. It is never applied unasked. Damage is not
in telemetry and cannot be left out; a lap you mark **Leave out** is.

### Timed races and lap races

A race is either timed, with a clock counting down, or a set number of laps. The app
follows both and is not told which: the game's telemetry carries the race's lap count
from the grid onward, and it is 0 in a timed race.

| | Timed race | Lap race |
| --- | --- | --- |
| Entered | the race time | nothing; the lap count is read from the game |
| Laps to go | projected from the time left and the pace, counting the lap in progress when the time runs out | counted: the race's laps less the laps done |
| Time | the time remaining, counted down | the time to the flag, projected from the pace (amber) |
| The race is over | when a lap is completed after the time has run out | when the last lap is completed |
| Fuel to the flag, stops still needed, the lap the race ends on | from the laps to go | the same, from the laps left |

The what-if calculator is for timed races only: in a lap race the laps do not depend on
the pace. Leave the race time at zero on the start form for a lap race. A time entered
anyway is ignored once the game reports a lap count. A session given no time, in a race
the game reports no lap count for, is still recorded in full, with no laps to go.

Checked against a five-lap race recorded on the PS5 (the Nürburgring GP, 2026-12-04),
replayed as a test and through the app in a browser.

### Starting, joining and starting again

The clock starts on the packet where the lap counter goes from 0 to 1, with one
exception: a lobby's rolling start. There the game begins timing the race some seconds
before the cars reach the line and only then moves the lap counter, so the session
clock is started where the game's own lap clock started, and lap 1 ends on it when the
game says it did. (With the short packet, which has no lap clock, the session clock is
put back at the end of lap 1, by how much longer the game says that lap took than the
packets since the counter moved.) Around that:

- **Only the driver's car on the road counts.** Before a race the game shows the car
  driving itself round behind the menu, with the lap counter running. Those packets say
  so by a flag, and nothing is read from them: no start, no lap, no pit stop.
- **Started with the race already running**, a race session joins it when the next lap
  begins. The lap that ended there is kept with the time the game gave it, and every
  lap after it is timed in full. Nothing in telemetry says how long the race had been
  running, so the session clock is set from the laps before the join, each taken to be
  as long as that one: an estimate, marked as one on the time tile, to be lined up with
  the game's clock using the −1 s and +1 s buttons. In a lap race nothing is estimated:
  the laps to go are counted. Ticking "start the clock this instant" on the start form
  starts it at once instead.
- **A race begun again.** When a running race finds the game back on a grid, the race
  was restarted or another has begun. With no lap recorded, the session goes back to
  waiting for the start. With laps recorded it is ended, and a new session with the same
  settings, tyre life, track and starting tyres waits for the start in its place. If the
  race was already over, the session is just ended.
- **Race after race.** When a race has run its course and the game moves on to another
  grid, the session is ended and a new one waits for the next start, keeping only the
  race settings: the next race may be in another car at another track, and the game
  says how long it is. A night of races is followed with the tracker started once.
- **Warm-up laps**, shown as **Laps**. In a session set up for races, what a start is decides what the
  laps are. They are a race when the game shows one: it gives a distance, lap 1 begins
  from a standstill on a grid, the game's lap clock is already running when the car
  reaches the line (a lobby's rolling start), or the car has been moving ever since the
  game put it on the road (a single-player rolling start). Laps that begin **out of the
  pits**, the car having stood and then driven off with no race clock running, are a
  **warm-up** whatever length you typed: recorded like any laps, with nothing counted
  down. Where the game shows neither, a length you gave means a race. The warm-up ends
  by itself when a grid forms or a race starts, and the race is a session of its own
  that starts out knowing the track; a warm-up with no lap finished simply becomes that
  session, and one that goes back to the pits before a lap is done starts again when
  the car next goes out. A button under the headline, **These laps are the race**,
  is there for what cannot be told: with the short packet, which has no lap clock, a
  lobby's rolling start looks like a car leaving the pits.
- **A grid forming, timed race or not.** A race of a set number of laps gives its
  distance as soon as its grid forms. A timed one gives nothing, and is told by where the
  game puts the car down: on the road the warm-up's laps were on, not in a pit box beside
  it. The warm-up then ends there and then, and the page says **On the grid** and asks for
  the race's length, which can be given before the start. It takes one lap of the warm-up
  driven past the line at speed; before that, the page goes on saying it is waiting. A
  start called off is waited out, and nothing has to be pressed.
- **Out of the race.** When the game takes the car off the track with the race still
  running (called off, started again by the room, or left), the page says so within a few
  seconds. The next start is followed by itself.
- **Another car.** A session is one car's. When the car changes with laps recorded,
  the session ends under the car they were driven in and a new one of the same kind
  takes what follows, in a race night, a warm-up or practice alike.
- **Another track.** Laps with no race on belong to the road they were driven on. When
  the room moves and the car has been well away from the session's racing line for
  five seconds, the session ends with its track and its laps, and a new one takes the
  laps driven there. A race is never ended this way.
- **A race with no length.** If the game gives no distance and you typed none, the
  headline asks how long the race is, in laps or minutes, and counts down from then
  on. A length you gave holds for every race of the night without making races of the
  laps between them.
- **The place in the race** is shown where the game reports it: a pill in the header
  (P5 / 12), a tile on the short-race page, and beside each lap as it ended. It
  follows the race in single-player races and in a lobby. In a lobby's room with no
  race on it is the order in the room.
- **Short races.** A race of 15 laps or fewer, or 20 minutes or less, gets a page of
  its own: laps to go, the place, the time to the flag, the live delta, sectors and
  laps, and none of the fuel and tyre planning. Everything else can be switched back on
  in **Layout**.

Checked against recordings from the PS5 of 2026-12-04: the minute before a race, a
session begun on lap 2, a race restarted from the pause menu, and a night of eleven
lobby races, replayed whole: every race gets its own session with the game's lap count
and lap times, and the laps between them are warm-ups under the car they were driven in.
And against the evening of 2026-12-07, a timed lobby race called off on its way to the
line, begun, stopped on lap 2 and begun again: four sessions with nothing pressed.

### Laps that left the track

The game does not send penalties or track limits. Its longest packet does say what is
under each wheel, so a lap on which all four wheels were off the tarmac and the kerbs at
once, for a tenth of a second or more, is tagged **off track**. It is not taken as the
fastest lap, the best of a run or the lap to beat, and its sectors are not the best of
theirs; it still counts towards the averages, because it was driven. **Allow as best**
beside the lap, on the dashboard or in Sessions, lets it stand, and **Not as best** takes
that back. The lap's time is never changed, and each choice is kept in the session's events.

What it does not see: a cut across tarmac outside the lines, a penalty for contact, and
any session with a shorter packet, where the lap is left as not known. For those there is
**Leave out**, beside every lap on the dashboard and in Sessions, for any session however
old: the lap is kept and counts towards nothing until **Count it**.

Laps recorded before this are told from the recordings beside them, once, when the app
starts (`tracking/offroad.py`).

### Practice

Drive with no race on and say which tyres are on, or choose **Practice** under **Set up
by hand**. There is no race length. Recording starts when the car leaves the pits, or at once if it is already
lapping.

- **A stint** is a run (out of the pits and back), or the laps between tyre changes.
  A new run is taken to be on the compound the last one ended on; tap the tyre buttons
  when they were changed. Tapped in the pits between runs, the tyres are for the run
  about to begin ("Racing Hard for the next run") and the run just driven keeps its
  own; tapped on the lap out, they are that run's.
- **A fade** is what the stint delta already looks for: three laps in a row losing time,
  or the last three laps more than 0.8% off the stint's best three. It is put at the lap
  it began on.
- **The suggestion**, per compound: the laps before the fade, from the stints that
  faded (the middle of them, the lower of two). Where no stint has faded, the longest
  stint as a least figure ("9+ laps"). Stints of three laps or fewer say nothing.
- **You decide.** Each compound has a box for your stint length and a button that puts
  the suggestion in it. Nothing is applied until you press or type. What you set is the
  tyre life the race uses.
- Beside it: the best and the typical lap on each compound, the fuel a lap, and every
  stint with where it faded.

**What a run was driven under.** Stints are only comparable when the conditions were
the same, so practice keeps them apart by two things. The lobby's tyre wear and fuel
rates come from **Race settings**; change them there when the lobby changes them. The
car's own settings go in the row at the foot of the widget: traction control, brake
balance, ABS and a note for anything else. Each counts from the lap in progress, or
from the next run when the car is in the pits. A compound then has a row for each set
of conditions it was driven under; the suggestion to act on is the row under what is
in force now, the others are marked "not now", and a stint during which something was
changed counts towards neither. A race is offered the stints driven under its own wear
and fuel rates.

**Into the race.** When a race is next driven in the same car at the same track, a strip at the top offers what practice found: the stint length per compound,
the fuel a lap and a lap time to expect (on the compound the race starts on, if it was
practised). **Start the race from these** takes them: the tyre life is set, and the lap
time and fuel figure stand in until the race has measured its own. **No** leaves the
race as it is. The offer is not made twice. Laps that were never called practice are
offered from only when they were enough to say how long a compound lasts.

### Help: the guide and the walkthroughs

**Help** in the header opens the [user guide](src/gt7endurance/web/guide.md): how-tos first,
then every page, widget and button. It is searched as you type, comes from the tracker and
needs no internet.

- **Walkthroughs** (`web/walkthroughs.json`) are given on the real page. Each step points at
  one thing, says what it is, and where there is something to press waits for it to be pressed.
  What the page draws are the tracker's own messages at moments of the evening of 2026-12-07,
  kept in `web/walkthrough_states.json` by `packaging/walkthrough_states.py`.
- **Nothing pressed in one is kept.** No command leaves the page and nothing is written to the
  device. A session being followed goes on being recorded behind it, and when a car goes out,
  a grid forms or a stop begins the walkthrough closes itself.
- **What is this?** explains the next thing pressed, without pressing it.

The guide is one file, read here and in the app. `tests/test_guide.py` fails when a widget or a
button of the page has no place in it, when it explains something that is not there, when a
step points at nothing, and when a state has changed since the moments were kept.

### Feedback

**Feedback** in the header takes a note in your own words and keeps it with the
session, run and lap you were on, beside the recording of what the game sent. **Copy
everything to Downloads** puts the sessions, the recordings and the notes in
`Downloads/gt7-test-data`, which is the folder to hand over when something needs
looking at. Neither needs a session to be running.

### Qualifying

Choose **Qualifying** and, if you like, its length in minutes.

- Each run is a lap out of the pits, which does not count, and then timed laps. The
  widget shows the best lap, the lap and run it came on, each run's best, and where the
  game's sectors are known, what the best sectors add up to.
- With a length given, the time counts down and **Laps you can still begin** says how
  many more will fit, a lap begun before the time runs out counting as it does at the
  flag of a race.
- Tyres carry from run to run as in practice.

**Track the race**, at the foot of the practice and qualifying widgets, ends the
session and starts a race session on the same console with the same settings, tyre
life, track and tyres. Only the race length is typed, and not even that for a lap race.
That session waits for the race start, however the car is lapping in the meantime.

Not known yet: what the game's lap counter and flags do when a lobby goes from
qualifying to the race. Until that has been recorded the hand-over is the button, and
the qualifying clock starts with the first lap out of the pits, not with the lobby's
timer; the −1 s and +1 s buttons line it up.

### What has been driven

Beside the start form, where the app opens, is everything driven so far: the sessions,
laps, laps that count towards pace and time driven, over the last 7 days, 30 days, a
year or everything; and a row for each track and car, the most recently driven first,
with the best lap (the tyres it was on, where entered, and the day), the average of
every lap that counts there, the fuel a lap, the laps and sessions, and the day it was
last driven. A row opens the session its best lap was driven in. A lap brought in from
a file is someone else's driving and is left out; a session whose track was never
known is in the totals and has no row, and the page says how many there are. The
average and the fuel a lap are over every session at that track in that car, whatever
tyres and fuel rate each was driven under. With nothing recorded the start form stands
alone.

### Looking back: Sessions

**Sessions**, in the header, lists everything recorded on this computer, newest first:
races, warm-ups (laps a race followed on from), other laps, practice and qualifying, each with its car, track, laps, best lap and,
for a race, where you finished. It works with or without a session running.

Choosing one shows its laps: time, the gap to the best, each sector (the game's where
the layout is mapped, the tracker's own equal parts where not, with the best of each
picked out and the sum they add up to), the place as each lap ended, the tyres, and
whether it was the start, a lap out, a stop or off the track, and with a button to leave
it out. Under a dashed line are laps at the same
track from other sessions: the three fastest in the same car to begin with, and on
asking every lap there is at that track, in any car, that was timed whole, counts
towards pace and was kept packet by packet. Any of them can be lap A or lap B; a lap
in another car says so, and the lap's table says "another car".

Above the laps is the session in figures: the time driven (every lap with a time), the
average of the laps that count towards pace, their spread (the standard deviation),
how many of them are within 1% of the best, and the fuel a lap. Under it is one row for
each run on one set of tyres: which laps, the compound, how many count, the best, the
average, the fuel a lap, and the lap times in order as a small line (quicker is lower;
laps that do not count are the dim dots off the line). Fuel is measured lap by lap,
from the level as the lap before ended to the level as this one ended, so a lap with
fuel put in during it, and the first lap of a run, have no figure and are left out
of the average. **Save the laps as CSV** writes the lap table as a file a spreadsheet
opens: run, lap, time, whether it counts, what kind of lap, place, tyres, fuel as it
ended and each sector.

Under those, **A race of** so many minutes or laps **driven like this session** gives
the laps the race comes to and the fuel they take, from that session's average lap
and fuel a lap: a way to know the fuel before the race is on the road. A timed race
is every lap begun before the time is up, with no time spent in the pits, since time
in the pits can only make it fewer laps. For a timed race it also says the average
that would fit one lap more in, and the fuel that would take. The length typed is kept
from one session to the next, so two sessions at a track can be set side by side. It
is worked out by the tracker (`race_fuel` in `calc/stops.py`), with the same sum that
counts the laps of a race in progress. For a session
recorded since the size of the tank was kept, it also says how many fuel stops that is at
least, from a full tank.

While a session is being followed, **Make lap A the lap to beat** sets the live delta
on the dashboard against that lap.

**Save lap A as a file** writes the lap out whole, as a `.gt7lap` file to send to
another driver: its time, car, track, tyres, the name typed at the top of the screen,
and its trace exactly as the tracker keeps it. **Bring in a lap file** takes one in. It
is kept beside your own sessions as "Brought in from" whoever it says, and from then
on is one of the laps at that track: it can be lap A or B against any of yours, and
can be made the lap to beat. It is never taken as the lap to beat unasked: only laps of
the session being driven are. A file is checked before anything of it is kept,
and the same lap brought in twice is kept once.

Pick one lap under **A** and one under **B** and they are laid over each other: the
time B has lost or gained round the lap, then whichever of these are switched on under
**Show**: speed, throttle, brake, gear, engine speed, steering, fuel on board and the
four tyre temperatures, with a map of the lap beside them. On the speed chart each low
and high of lap A carries its figure, with lap B's own beside it. Moving over any chart
reads both laps at that place and marks it on the map. B is set against A by where the
car was on the track, not by distance driven, so two laps on different lines, or a lap
that began part-way round, line up where they really were. Only laps seen from their
start can be laid over.

Above the charts lap A is cut into its **corners**, each a button with the seconds B
lost or gained to A in it, and the three where B lost most numbered. A corner is where
lap A slows by 10 km/h or more; it runs from the last moment at full speed to where the
car slows for the next one, so the straight after a corner is counted with it, and a
poor exit shows up where it costs. No map of the track is used: a bend taken without
slowing is not a corner, and a chicane is usually one. Clicking a corner shows every
chart over that stretch alone, with the stretch drawn heavy on the map; the time
between the laps is still counted from the start of the lap. The figures are counted
over the road both laps' packets cover, so they can add up to a packet or two (about
0.03 s) away from the difference between the two lap times.

Under the corners is a table of **what each lap did**, lap A's figure, lap B's, and B
against A: for the whole lap (lap time; the car, the tyres, the laps those tyres had
done and the fuel on board as the lap began, so that two laps not driven like for like
are seen to be so; share at full throttle, seconds on the brakes and on neither pedal,
fastest and slowest speed), and for the corner being looked at:
the time through it, where the brakes went on and came off, the slowest speed and
where, the gear there, where the throttle was held full from, seconds on neither
pedal, where the wheel passed 15°, how far to one side of lap A's line lap B was where
A is slowest, and the fastest speed before the next corner. Every row is read from the
two laps' packets. It gives no cause and no advice, and where two figures are closer
than the packets can tell apart (two packets' travel, a tenth of a second, half a
metre of line) it says "the same".

**Play** runs the two laps back from their starts, at a quarter of real speed up to
four times it, and the slider moves through them by hand. Each lap is shown where it
was that long into its own lap: a dot each on the map, a line each on every chart, and
under the slider what each was doing at that moment and how many metres of road
separate them. It works over a single corner too. Pointing at a chart still reads both
laps at one place; moving off it goes back to the replay.

Steering is the angle at the wheel as the game sends it, to the left above the line.
It is in laps recorded with the long packet, which the tracker has asked for since
4 December 2026; a lap without it has that choice greyed, and says why.

### Live delta and lap traces

Every packet of every lap seen from its start is kept: position, speed, engine speed,
throttle, brake, gear, fuel on board, the four tyre temperatures and, from the long
packet, the steering wheel's angle, each with its count of packets since the lap began. Nothing
is smoothed, thinned or filled in; a packet that never arrived leaves a gap. A lap is
stored in the session database as one compressed block, bit for bit as the game sent
it, at about 120 kB for a two-and-a-half-minute lap (17 bytes a packet; 60 kB before
fuel, tyres and steering were kept, on 5 December 2026). `{"cmd": "trace", "lap_id": ...}`
returns one lap's trace whole.

The **Live delta** tile sets the lap in progress against the lap to beat. Left alone
that is this session's fastest lap on the compound now on the car, of the laps that
count towards pace and were seen whole. The tile names the lap and the compound.

- After a change to another compound the laps on the last one are not compared with it.
  The tile shows no delta, and says so, until a whole lap on the new compound is done;
  the lap out of the pits does not count.
- Go back to a compound, or start a new run on it, and its best lap of the session is the
  one to beat again.
- Until another compound is entered, the car is taken to be on the last one that was. With
  no tyres entered at all, the session's laps are all taken together.
- Laps from earlier sessions are not used, so there is nothing to beat on lap 1.

A lap chosen in Sessions takes its place, whichever session, car or compound it is from,
until **Back to the fastest lap** is pressed on the tile. The choice is kept with the
session, and let go, with a line saying so, if the first whole lap here shows the chosen
lap was driven on another road.

A lap is timed from where it began, and that is not always the line: a grid puts the
front of the field past it, a rolling start lets the cars go further round, and a lap
out of the pits begins where the pit lane ends. Such a lap is read over the road it
has driven, against what the reference lap took from the same place to here, and the
tile says so.

The comparison is by place, not by time:
the car's position is dropped onto the reference lap's path and the time that lap had
taken to reach that point is set against the time this one has. It needs no map of the
track, so it works on every layout. Red and a bar to the right is behind, green and a
bar to the left is ahead; the bar is two seconds either side. The figure moves ten
times a second.

Under it are this lap's finished sectors against the reference lap's, and the lap
before, sector by sector, so where the time went is on the screen as soon as the lap
ends. The sectors are the game's where the layout is calibrated. A faster lap takes
over as the reference when it is recorded; a lap you mark **Leave out** stops being
one. There is no delta in the pit lane, or on a lap the tracker did not see begin.

### Against the lap to beat, at this place

In a practice session a widget reads the lap to beat beside the lap being driven, ten
times a second, at the place the car is:

- **Braking.** How many metres to where the lap to beat's brakes go on for the corner
  coming, counting down, then how far past it; the corner's slowest speed and gear on
  that lap; and, once this lap's brakes have gone on, how many metres earlier or later
  than the lap to beat's that was.
- **The line.** How far to the left or right of the lap to beat's line the car is.
- **Side by side.** Speed, throttle, brake, gear and steering: the car's own, and the
  lap to beat's at this place.

The lap to beat is the live delta's: this session's fastest lap on the tyres fitted, or
the lap chosen in Sessions. Its corners are cut as in Sessions. Everything shown is a
figure read from that lap's packets or from the game this instant; nothing says what
to do. There is nothing to show off that lap's road or in the pit lane. Steering needs
the long packet, on both laps.

### What to do at a stop

In a race, a panel comes up over the dashboard and on the phone page when the car leaves
the track for the pits, and goes when it is driven off at speed. It says two things:

- **Leave the pits with** so many litres: what the rest of the race takes at the fuel
  used a lap, rounded up to a whole litre and with no other margin. Under it are how much
  that is to add, how long it takes at the refuelling speed, and the figure if the race
  runs a lap longer. It turns green once that much is on board. Where a full tank does not
  reach the flag it says a full tank and how many fuel stops are still to come. The use a
  lap is held from the way in, so the figure does not jump as the car crosses the line.
- **The tyres to fit**: a compound the race requires and that has not been used. Failing
  that, whether the set on the car lasts to the flag by the laps you gave it. With no rule
  and no life given it says the choice is yours. The buttons are the compounds the race
  allows; tap what goes on.

**What to do at a stop**, in the next stop tile, opens the same panel on the track, for a
stop at the end of the lap in progress. **Hide** puts it away for that stop.

On the 40-minute race of 2026-12-07 it says 57 litres on the way in. The car left with
65.2 and finished with 8.3, so the race took 56.9.

### Fuel to the flag

Fuel needed to finish against fuel in the tank: the litres spare or short at the flag,
the use per lap that would just make it with no more fuel when that is close, how much
to add at a stop and how long that takes at the refuelling speed, and the same margin
if the race runs one lap longer than projected.

Once tyres are entered, three more things follow from them and from the fuel level.
All of them are estimates and are shown as such.

- **Pace on the tyres fitted.** The laps-to-go projection uses the average of the last
  laps on the compound now on the car, and says so. Until that compound has a counted
  lap it uses recent laps on any tyres. The comparison table gets a row per compound.
  The two laps either side of a tyre change, one of which holds the stop, are left out
  of pace and marked "tyre change".
- **Fuel.** Fuel used per lap is averaged from the level at the end of each lap. From
  that: laps left in the tank, the last lap the tank reaches, and how much short of the
  flag it is.
- **Tyre life.** The game reports no wear, so you give each compound a life in laps
  (**A set lasts**, with − and +, or a button that copies how long your last set of
  that compound ran). The app counts down from it and shows how far the last three laps
  on the set are off its best three.

**Next stop** is the earlier of the lap the fuel reaches and the lap the tyres are meant
to reach. **Stops to the flag** is the least number of stops for fuel or tyres.

**Pit stops** are picked up from the game's data: with the car at a standstill, the
fuel level climbing is a refuel, and all four tyre temperatures jumping to one identical
value is a tyre change. The pit lane itself is found from the car's position: the game
taking the car over (it halts in one packet, or jumps to its box), or the car following
a road more than 12 m from the racing line at pit-limiter speed for 150 m. The header
shows **IN THE PIT LANE** meanwhile. A pass with nothing done to the car counts as a
stop only if it went past the finish line, so a slow trip through a run-off does not.
Each stop is listed with the time in the pit lane, the time in the box, the fuel added,
whether tyres were changed, and the time it cost: the two laps it touched less a normal
lap each. Those two laps are left out of pace. If tyres are seen to change and no
compound has been tapped for them, the tyre row asks which, and the tap goes on the lap
the change was seen on.

The stops still needed are taken off the laps to go, and the headline says how many and
how much time. A stop is costed as a fixed part plus the refuelling: the fuel still to
go in, divided by the refuelling speed. Both come from the stops already made in the
session once there is one; before that they come from the race settings, and if those
are empty nothing is taken off.

### Race settings

**Enter the race's settings** on the start screen, or **Race settings** in the header
during a race, opens a form for the settings of the race in the game. The game reports
none of them, so they are copied in. All are optional.

| Setting in the game | What the app does with it |
| --- | --- |
| Usable tyres | the tyre buttons show only these |
| Required Tyre Type Change | marks each required tyre's button "must use" or "used", says under the buttons which are still to use, and counts a stop for each |
| Minimum No. of Pit Stops | counts stops made against it, and the ones still owed towards the stops needed |
| Refuelling Speed | costs the refuelling at stops still to come, until a stop has been measured |
| Tyre Wear Rate, Fuel Consumption Rate | kept with the session; they change no figure |
| Start Type, as grid or rolling | kept with the session; it changes no figure yet (see the roadmap, step 5) |
| Weather Selection Method, the weather, Equal Conditions | rain makes the track wet and anything else dry, from the lap it is entered on; wet laps are kept apart from dry ones |
| Time of Day, Variable Time Speed Ratio | kept with the session; they change no figure |

Two more fields are not game settings: the time a stop costs before refuelling, used
until a stop has been measured, and the laps a set of each tyre lasts, which is the same
tyre life that can be set during the race.

**Weather.** Preset weather is one of the game's values, S01 to S18, C01 to C06 and R01 to
R08, always shown with its code because three pairs share their words. Custom weather is a
value for each five minutes of a timed race; the page says which block the race is in and
what comes next. At a track that has been named only what its layout offers is listed: the
car and track database says for each layout whether it can rain and its earliest and latest
time of day (`tools/every_track.csv`, from Nikhil's sheet).

**Dry and wet.** A line above the dashboard says which the track is. The weather entered
sets it: a rain value is wet, anything else dry, from the lap in progress, and with custom
weather from the first lap begun in a block that changes it. **dry** and **wet** on that
line say otherwise, for a drying track say, and what is said stands until the weather
entered next goes from dry to rain or back. Once either has been said, the lap to beat is
one driven on a track like it, the projection's pace is of laps on a track like it when
there are any, practice keeps a row for each, and a race is offered practice stints from a
track like its own. The game says nothing about how wet the track is, so a lap is wet or dry
by what was entered and no other way.

**Saved settings.** At the top of the form, settings are kept under a name with the laps a
set lasts, the race's length and, from a session, its track and car. They are in the
session database, not in the browser. Picking a name fills the form on the start screen;
a session being followed is given them at once, and the race's length with them where
the game has said none and none was typed. A warm-up given saved settings stays a warm-up:
the length is kept for the race that follows. A session that began by itself offers them
by name.

**The race's length without a keyboard.** The start screen has the usual lengths a tap
each, and a minus and a plus on hours, minutes and laps. Where a running race asks how long
it is, the lengths are offered there too, in minutes: a race of laps gets its length from
the game.

Initial Fuel is not asked for, because the fuel in the tank is read from the car. The
fuel consumption rate needs no entry either: it shows in the fuel used per lap. Tyre
wear cannot be measured at all, so the rate is only a note; the laps a set lasts is the
figure the app uses.
Its source is `src/gt7endurance/web/dashboard.html`.

It needs this project folder with its `.venv` set up as above, and it only works as the
installed app: a web page cannot reach the tracker. Closing the app stops the tracker
process but not the session, which carries on when the app is opened again.

`tools/serve.py` is the same tracker as `tools/track.py`, driven by JSON commands on
stdin and reporting JSON on stdout. The commands are listed at the top of that file.

### On a phone

While the app is tracking, the tracker also serves a page on the Mac's network
address, port 8377 (the next free port if that one is taken). Press **Phone** in the
app for the address and a QR code, and open it in the phone's browser. The phone must
be on the same Wi-Fi as the Mac. The page shows laps to go, time remaining, the tyre
buttons, the stint delta for the last five laps, the next stop, fuel to the flag, tyre
life, tyre temperatures and the latest laps, refreshed every second.

It also has the tyre buttons, so the new tyres can be tapped on the phone in the pits.
That is the only thing the phone can change: it cannot end the session, move the clock
or touch a lap. The page is plain HTTP on the local network with no password, so anyone
on that Wi-Fi who has the address can see it and can change the entered tyres. Every
change is in the audit log.

## Long races

A session is meant to run for eight hours without attention.

- **The computer is kept awake** while a session is attached (`caffeinate` on a Mac, a
  system call on Windows, `systemd-inhibit` on Linux). Closing a laptop's lid still
  puts it to sleep.
- **If it sleeps anyway**, the session clock is moved on by the time asleep. The wall
  clock and the game's own packet count both have to say so. The audit log records it
  as `computer_slept`.
- **Closing the app does not end the session.** Reopening it carries on from what is
  stored. Laps that ended while it was closed are recorded with no time, apart from the
  last one, which the game still reports.
- **A pit stop that was not watched from start to finish** is found from the fuel
  level, which only ever goes up in the pits. It is recorded as partly seen: the fuel is
  shown as a least figure (≥), the tyres as not seen unless they were seen to change,
  and the stop is left out of the measured stop time and refuelling rate.

`tests/test_endurance.py` simulates a whole race packet by packet with all of the above
happening and sets the stored record against what the simulated car did. A forty-minute
race runs with the other tests. The eight-hour one takes about three minutes:

```bash
python -m pytest -m soak
```

## Car and track database

`src/gt7endurance/data/catalog.json` holds every car in the game, 597 of them,
with maker, country and group, and every layout, 133 of them, with venue, country, length,
corners and sector count. SUGO and Autumn Ring are not in the source yet (2026-12-31) and
are written out in `tools/catalog_build.py`, under ids of this repository's own; the build
says so when the source has caught up. The tracker names the car from it, and when a track is not recognised
from where the car drives, the dashboard offers the list to pick from.

**A track picked once is known from then on.** Twenty layouts have no outline to be
recognised by, and those without a sector map either (Eiger Nordwand, Yas Marina,
Gilles-Villeneuve among them) can only be named by hand. Once one has been, any later
session whose first whole lap runs along the same road, the same way round, is named
by itself, and so are earlier sessions on that road that never got a name. A track
carried from a warm-up into its race is borne out, or dropped, the same way at the end
of lap 1. Layouts that share all but a twentieth of their road, a chicane taken or
not, cannot be told apart like this; if two fit, nothing is named.

**During the first lap**, before any of that can be said, the tracker looks for the
road the car is on among those whose shape and height it knows: the layouts with a
sector map, and roads driven before under a name. When one, and only one, has been
under the car for twenty seconds at its own height, the track is named from it. The end of the lap bears
the name out or takes it back. Two things hold it back on purpose. On the map alone,
tracks lie over each other: one recorded lap at Sardegna ran along Laguna Seca's line
for fourteen seconds, 21 m below it, which is why the height has to agree. And at a
venue with a layout whose road is not known, a stretch of road could be that
layout's, so nothing is named there until the lap is done.

**After a game update that adds cars or tracks**, from the project folder:

```bash
python -m gt7endurance.tools.catalog_build
```

It fetches the public gt7info tables, rebuilds the file, gives it the next revision
number and says what changed. If nothing changed it writes nothing. Commit the file to
publish it.

**How a new list reaches people.** The app asks GitHub once a day whether the published
file is newer than the one it has, and keeps a newer one in its data folder
(`updates.py`). It sends nothing about the user, and `GT7_NO_UPDATE=1` turns it off.
What comes back is used only if it is a sound database of the same format, newer, and
not missing a tenth or more of its cars or tracks.

This works because the repository is public: the file on `main` can be fetched without
signing in. A sector map is part of the program and comes with a release.

**How a new release reaches people.** A download asks GitHub, the same once a day, for the
repository's list of releases (`release_check` in `updates.py`), and when one was published
after the release it was built as, says so: a bar at the top of the page with the download
for this computer and the release's page, a line in the small window, and a line beside the
version at the foot of the page. Nothing is installed by the app. Opening the newer
download closes the running one and takes its place, as before.

- Newer means published later. Tags do not sort: `beta2` came between `b3` and `b4`.
- A release counts once the download for this kind of computer is attached, so one still
  being built, or whose build failed, is not offered.
- What was learned is kept in the data folder (`releases.json`), so the notice is there on
  every start until the newer release is the one running, with or without a network.
- Links are passed to the page only when they lead to this repository on GitHub.
- The bar keeps away while a race is running. **Later** puts it away until a still newer
  release.
- An app run from source, or built by hand from a branch, is no release and is told nothing.

## The game's sectors

GT7 sends no sector times and no distance round the lap. `src/gt7endurance/sectors/`
supplies both for the 45 layouts that have been calibrated, each from a lap recorded on
a PS5 with the sector times the game showed for it typed in afterwards. Replaying those
laps gives back the game's own sector times to within 4 ms.

- `sector_map.json`: for each layout, a reference line at 5 m spacing and where each
  sector ends. Two to six sectors a layout.
- `map.py`: where the car is on the lap, which layout it is on from the shape of its
  path, and a sector timer.
- `delta.py`: the live delta against a reference lap, by distance.
- `tyres.py`: wheel slip, and the stress put on the tyres over a stint.
- `packet.py`: the game's packet in all four lengths. The longest, asked for with
  heartbeat `C`, carries a live lap clock.
- `calibration/`: the recordings the map was built from.

To calibrate another layout, from the project folder:

```bash
python -m gt7endurance.tools.sector_capture      # drive a lap, then type the sector times the game shows
python -m gt7endurance.tools.sector_build        # rebuild sector_map.json from calibration/
python -m gt7endurance.tools.sector_check <ip>   # watch the splits land where the game's do
```

Or without driving a lap for the purpose. Every session the tracker follows is saved
packet for packet, so any clean lap of a race will do, given the sector times the game
showed for it:

```bash
python -m gt7endurance.tools.sector_from_recording <recording.gt7cap> <lap> "<track>" <s1> <s2> ...
python -m gt7endurance.tools.sector_build
```

The recordings are in the app's data folder, under `data/captures/`. The lap is checked
first: every packet of it has to be there, and the sector times have to add up to the
lap time the game reported, which catches a wrong lap number as well as a mistyped
time. Where a recording has several laps of that number, the one the game timed at that is
taken. SUGO and the ten layouts of Autumn Ring were mapped from one recording of an
afternoon, on 2026-12-31. The Red Bull Ring was mapped this way, from lap 2 of a five-minute race on
2026-12-04, and a recording of an online lobby there a week earlier is then recognised
as that layout throughout.

### In the tracker

The first lap seen whole is laid over every calibrated layout. If it follows one of
them all the way round, the right way, and no other, the tracker:

- names the track from it, correcting a layout picked wrongly by hand or by the older
  track-bounds check. The lap does not have to be a lap's length: the first lap of a race
  starts on the grid, behind the line, and is still placed.
- puts gates at the game's own sector boundaries. Sectors longer than about 30 s are
  split into equal parts, so the stint delta still shows where in a sector time went
  and a pit stop still spoils only a small part of a lap. The columns read S1, S2.1,
  S2.2, S3.
- shows each lap's times through the game's sectors, the best of each, and the lap
  those bests add up to. A sector the start, the pit lane or an excursion touched is
  timed but is not a best.

Replaying all 45 recordings through the tracker as telemetry, with nothing told to it,
names every layout correctly and gives the game's sector times to within 4 ms.

A layout that is not calibrated keeps the tracker's own equal-time gates, as before.
Where two calibrated layouts fit a lap equally well the tracker does not guess: it uses
the one already named, and otherwise falls back to its own gates.

### The longest packet

The tools ask the game for its 368-byte packet (heartbeat `C`), with the 296-byte one
as the fallback for a game that does not answer `C`. Only one is asked for at a time.
While nothing is arriving the long one is asked for alone for three seconds, then the
short one for three, and so on. The search for the console asks in the same order, so
that the stream the tracker finds running when it takes over is already the long one.

If the short packet is what arrives, the tracker asks for the long one for three more
heartbeats, once, in case the game changes over. If the stream falters it goes straight
back to asking for the short one, and if it carries on unchanged it settles for that.
The dashboard's packet count says which kind is arriving, `(C)` or `(A)`, and which is
being asked for when that differs. Each change is written to the session's event log.

From the long packet the tracker takes one thing: the game's clock for the lap in
progress, which gives the time into the lap after the app is restarted partway round.
In the calibration recordings that clock counts one packet at a time and stops within a
packet of the lap time the game then reports. The surface under each wheel is used for
laps that left the track (above). The car's category is not used until it has been
checked on the PS5.

On the PS5 on 2026-12-04 the tracker first received only the short packet: when it
asked for both kinds together, and again when it asked for one at a time but the console
search had already started a stream of the short kind. With the search asking for the
long one first, the tracker received the long packet. `GT7_PACKET=A` in the environment
asks for the 296-byte packet only.

## Layout

```
src/gt7endurance/telemetry/
    protocol.py     ports, key, magic, packet kinds
    crypto.py       Salsa20 decryption
    packet.py       packet layout and decoder
    validation.py   sanity checks on a decoded packet
    state.py        latest valid packet, sequencing, counters
    pipeline.py     decrypt → decode → validate → sequence
    monitor.py      link status from packet arrival times
    receiver.py     UDP socket and heartbeat
    discover.py     find the console on the network
    capture.py      record and replay raw datagrams
src/gt7endurance/tracking/
    against.py      one lap put on another's road, packet by packet, and the time between them
    corners.py      a lap cut into corners, from where its own trace slows
    beside.py       the lap to beat read at the place the car is, while driving
    clock.py        session clock, with recovery after a restart
    laps.py         lap detection
    session.py      clock + laps + storage for one session
    track.py        track recognition from position
    findings.py     what two laps did side by side, corner by corner: figures, no advice
    lapfile.py      one lap as a file: written out, and checked on the way in
    line.py         the racing line of one lap: sector gates, distance from the line
    offroad.py      laps on which all four wheels left the road, live and from recordings
    refill.py       laps kept before fuel, tyres and steering were, given them from recordings
    roads.py        which known road the car is on, while its first lap is being driven
    layout.py       which calibrated layout a whole lap was driven on, and where it crossed its sectors
    trace.py        every packet of a lap, and how it is packed for storage
    delta.py        ahead of or behind a reference lap at the place the car is
    tyres.py        tyre temperatures over a lap; entered compounds and tyre sets
    practice.py     practice stints by compound, a stint length to suggest; qualifying runs
    review.py       looking back: the sessions recorded, and one session's laps and sectors
    progress.py     how far round the lap the car is, from speed
    pits.py         pit stops, from what happens while the car stands still, and the pit lane
    settings.py     the game's race settings, as entered
    weather.py      the game's weather values and times of day, and what a layout offers
    cartest.py      car testing: runs in, the cars ranked out; tyre wear from what was left
    testing.py      car testing over what is stored: practice stints as runs, marks, the report
src/gt7endurance/calc/
    pace.py         averages, fastest, which laps count
    prediction.py   remaining laps, required pace
    stops.py        fuel range, tyre life, next stop, the fuel to leave a stop with
    stint.py        stint delta: sectors against earlier in the stint, fade, stint length,
                    and the length practice points to
    scenarios.py    comparisons and what-ifs
src/gt7endurance/storage/
    store.py        SQLite: sessions, laps, pit stops, tyre sets, saved settings, audit log
src/gt7endurance/sectors/     the game's sectors: map, positioning, delta, slip (not yet wired in)
src/gt7endurance/catalog.py   the car and track database
src/gt7endurance/updates.py   fetch a newer database when one is published
src/gt7endurance/power.py     keep the computer awake while tracking
src/gt7endurance/data/        the car and track database, and track-bounds data
src/gt7endurance/tools/
    find.py         which consoles are on the network
    watch.py        live status in the terminal
    record.py       capture to a file
    track.py        track a session in the terminal
    serve.py        the tracker driven by the dashboard, over a pipe or over http
    catalog_build.py    rebuild the car and track database after a game update
    every_track.csv     nikhil's sheet, a row a layout: rain, times of day, sectors
    sector_capture.py   record a calibration lap and the sector times the game showed
    sector_build.py     build the sector map from the calibration laps
    sector_from_recording.py  a calibration lap taken from a race the tracker recorded
    sector_check.py     check the sector map against the game, live or from a recording
    app.py          the app of its own: tracker, page and a small window
    follow.py       the console found and followed, and sessions made, with nothing pressed
src/gt7endurance/web/
    dashboard.html  the dashboard page
    guide.md        the user guide, read here and under Help in the app
    walkthroughs.json        the walkthroughs, step by step
    walkthrough_states.json  the moments of a recorded race they are given on
    local.py        web server for the dashboard on this computer
    share.py        web server for the phone view
    phone.html      the phone page
calibration/        the 45 laps the sector map was built from
packaging/          pyinstaller recipe, a check for built apps, and what records the
                    walkthroughs' moments
tests/              1006 tests and an eight-hour simulated race, fixtures (including a
                    PS5 capture), and a fake console
docs/
    roadmap.md              what is being built, in what order, and why
    assessment.md           architecture, feature mapping, gaps, plan
    calculations.md         pace and remaining-lap method, worked examples
    telemetry-protocol.md   packet format, sources, open questions
```

## Next

1. A stop in an online lobby at Le Mans. There the car is expected to be driven down
   the pit lane, which the tracker looks for by position but has never seen in a
   recording.
2. A race with two or more stops, to see the measured stop time carried into the
   projection, and a stint long enough for the tyres to fade.
3. A lobby qualifying session recorded through to the race start, so that the hand-over
   can be followed without a button; a timed race from a rolling start; a Sport mode
   race; a time trial; a whole lobby race, and what the lobby does between two races.
4. `python -m gt7endurance.tools.find` on the PS5 with GT7 open, with GT7 closed, and
   with the console in rest mode.
5. The first release: merge to `main`, run the release build once by hand to see the
   macOS and Windows apps build and pass their check, then tag `v0.2.0`.

The order of everything after that is in [docs/roadmap.md](docs/roadmap.md). The
original plan is in [docs/assessment.md](docs/assessment.md).
