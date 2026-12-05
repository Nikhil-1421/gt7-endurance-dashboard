# Quick start

GT7 Endurance Tracker follows a Gran Turismo 7 race from the game's own telemetry and
shows laps to go, fuel, tyres and pit stops on a dashboard in your browser. It runs on
a Mac or a Windows PC on the same network as your PlayStation.

## 1. Download

From the repository's **Releases** page, take the zip for your computer and unzip it.

- **Mac** (Apple silicon): `GT7-Endurance-Tracker-macOS.zip`. Move *GT7 Endurance
  Tracker* to Applications.
- **Windows**: `GT7-Endurance-Tracker-Windows.zip`. Keep the folder together and run
  `GT7EnduranceTracker.exe` inside it.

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

## 3. Track a race

1. Start GT7 and go to your race.
2. On the dashboard press **Find my PS5**. If it is not found, type the console's
   address: on the PS5 it is under Settings, Network, Connection Status, View
   Connection Status.
3. Enter the race length in hours and minutes for a timed race. For a race of a set
   number of laps, leave it at zero: the game tells the app how many laps the race is.
   The race's settings (required tyres, refuelling speed, pit stops) are optional and
   sharpen the projections.
4. Press **Start tracking** before the race starts. The clock starts itself when the
   race does, and the car and track are read from the game. If the race is already
   running, the app joins it when the next lap begins.
5. **Phone** shows an address and a code for following the race on a phone on the same
   Wi-Fi, and for picking tyres in the pits.

## If you use SimHub, or anything else that reads GT7

The game sends its telemetry to one port, and only one program on a computer can
receive it. If SimHub is running, the tracker gets nothing, and says so at the top of
the dashboard. Both can run together:

1. In SimHub, open the settings for Gran Turismo 7 and turn on **UDP forwarding**, to
   address `127.0.0.1` and port `33741`.
2. Start SimHub first, with Gran Turismo 7 chosen, so that it is the one receiving.
3. In the tracker, press **Listen on port 33741** in the message at the top; or, on the
   start screen, set **Telemetry comes** to **through another program (SimHub)** before
   pressing **Start tracking**. The PS5's address is not needed.

The tracker then takes whatever SimHub passes on. If SimHub is closed, the header says
there is no data on that port; it carries on by itself when SimHub is back. If another
program is already using port 33741, choose another number in both places. Without
SimHub, set **Telemetry comes** back to **straight from the PS5**.

## A newer download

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
- Quitting does not end a session. Open the app again and it carries on.
- Sessions and recordings are kept on your computer, in *GT7 Endurance Tracker* under
  `~/Library/Application Support` on a Mac and under `%APPDATA%` on Windows.
- Once a day the app asks GitHub whether there is a newer list of cars and tracks. It
  sends nothing about you or your sessions.
- If the track is not recognised after the first lap, pick it from the list that appears
  at the top of the dashboard.
- Only one PlayStation is followed at a time.
- Timed races and races of a set number of laps are both followed.
- **Practice** and **Qualifying**, chosen at the top of the start screen, are sessions
  of their own. Practice suggests a stint length for each tyre compound and you decide
  it; the race in the same car at the same track is then offered what practice found.
  Qualifying shows your best lap and each run. Both end with **Track the race**, which
  starts the race session without anything being typed again.
- If you restart a race from the pause menu, the app ends the session it was recording
  and waits for the new start with the same settings.

## From source

With Python 3.10 or newer:

```bash
pip install .
python -m gt7endurance
```
