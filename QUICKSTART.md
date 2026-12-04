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
