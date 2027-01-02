# Quick start

Sekka follows a Gran Turismo 7 race from the game's own telemetry and
shows laps to go, fuel, tyres and pit stops on a dashboard in your browser. It runs on
a Mac or a Windows PC on the same network as your PlayStation.

## 1. Download

From the repository's **Releases** page, take the zip for your computer and unzip it.

- **Mac** (Apple silicon): `Sekka-macOS.zip`. Move *Sekka* to Applications.
- **Windows**: `Sekka-Windows.zip`. Keep the folder together and run `Sekka.exe` inside
  it.

Sekka is the new name of GT7 Endurance Tracker. If you have that app, this one takes its
place: your sessions and settings are where they were, and the old app can be deleted.

## 2. Open it

The app is not signed, so the first time your computer will ask.

- **Mac**: if it is blocked, open System Settings, Privacy & Security, and choose
  *Open Anyway*. When asked whether it may find devices on your local network, allow
  it: that is how it reaches the PlayStation.
- **Windows**: on the *Windows protected your PC* screen choose *More info*, then *Run
  anyway*. If the firewall asks, allow it on private networks.

A small window appears and the dashboard opens in your browser. The window is the
app: closing the browser tab does not stop anything, and *Open dashboard* brings it
back.

## 3. Drive

1. Turn on the PS5 and start GT7. The tracker looks for the console by itself and says
   when it has found it. If it does not, type the console's address in the box: on the
   PS5 it is under Settings, Network, Connection Status, View Connection Status. It is
   remembered for next time.
2. Drive. A session starts by itself when your car is on the road. The car, the track and
   the length of a race of laps are read from the game, and a race is told from other
   laps.
3. Tap the tyres you are on, since the game does not say. For a timed race, type how long
   it is when the page asks: the game does not say that either.
4. **Phone** shows an address and a code for following the race on a phone on the same
   Wi-Fi, and for picking tyres in the pits.

There is nothing to end. A night of races is followed one after another, and a session is
closed an hour after the car was last on the road. **End session** closes it sooner.

**Set up by hand**, on the opening page, is the full form: a race with its length, tyres
and settings entered beforehand, or a practice or qualifying session.

## Help is in the app

**Show me around**, on the opening page, is a two-minute walkthrough on a recorded race: the
real pages, with no PlayStation needed and nothing of yours touched. **Help**, at the top, has
the others (the race page, a pit stop, practice, the phone, arranging the dashboard, SimHub)
and the whole [user guide](src/gt7endurance/web/guide.md). In it, press **What is this?** and
then anything on the page to read what that is.

## If you use SimHub, or anything else that reads GT7

The game sends its telemetry to one port, and only one program on a computer can
receive it. If SimHub is running, the tracker gets nothing, and says so at the top of
the page. Both can run together:

1. In SimHub, open the settings for Gran Turismo 7 and turn on **UDP forwarding**, to
   address `127.0.0.1` and port `33741`.
2. Start SimHub first, with Gran Turismo 7 chosen, so that it is the one receiving.
3. In the tracker, press **Listen on port 33741**, which it offers when it finds another
   program receiving the telemetry. It is remembered for next time, and the PS5's address
   is not needed.

The tracker then takes whatever SimHub passes on. If SimHub is closed, the header says
there is no data on that port; it carries on by itself when SimHub is back. If another
program is already using port 33741, choose another number in SimHub, and in the tracker
under **Set up by hand**, **Telemetry comes**. Without SimHub, press **Listen to the PS5
itself** and type the console's address.

## A newer download

When a newer release is out the app says so, at the top of the dashboard and in its small
window, within a day of it being published. **Download** on that bar fetches the zip for
your computer; unzip it and open it as below. **Later** puts the bar away until the release
after.

Each download says which release it is: on the start screen, at the foot of the
dashboard and in the app's small window (`v0.3.0-b3`, say). On Windows, press **Extract
all** on the zip first and run the app from the extracted folder, not from inside the
zip.

Opening a newer download while an older one is still running closes the older one and
takes its place; a session that is running is kept. Releases up to `v0.3.0-b3` cannot
be closed that way: the newer one says so, and the older has to be quit by hand, from
its small window or from Task Manager, before the newer is opened again.

## Good to know

- The computer is kept awake while a session runs. Closing a laptop's lid still puts
  it to sleep.
- Quitting does not end a session. Open the app again within the hour and it carries on;
  a timed race with time left carries on however long it was.
- Sessions and recordings are kept on your computer, in *GT7 Endurance Tracker* (the
  app's first name, kept so that nothing moved) under `~/Library/Application Support` on
  a Mac and under `%APPDATA%` on Windows.
- Once a day the app asks GitHub whether there is a newer list of cars and tracks, and
  whether a newer release of the app is out. It sends nothing about you or your sessions.
  A newer list is taken by itself. A newer release is only said, at the top of the page
  and in the small window, with its download.
- If the track is not recognised after the first lap, pick it from the list that appears
  at the top of the dashboard.
- Only one PlayStation is followed at a time.
- Timed races and races of a set number of laps are both followed.
- Laps with no race on show both what practice needs (how long each compound lasts, with a
  stint length to decide on) and what qualifying needs (your best lap and each run). Press
  **practice** or **qualifying** above them to see one of the two, then or later in
  **Sessions**. The race in the same car at the same track is offered what practice found.
- **Testing cars.** Drive each car in practice, saying which tyres are on. The game sends
  no tyre wear, so after a stint photograph its tyre bars and give the picture to the stint:
  **Add a photo** in the list of stints, or the **Tyre wear after a stint** panel on the
  phone page. **Car testing** in the header then ranks the cars you have driven on their
  average lap, tyre life, feel, fuel and fastest lap, and says what to drive next.
- If a time trial is taken for a race, press **This is not a race**.
- If you restart a race from the pause menu, the app ends the session it was recording
  and waits for the new start with the same settings.

## From source

With Python 3.10 or newer:

```bash
pip install .
python -m gt7endurance
```
