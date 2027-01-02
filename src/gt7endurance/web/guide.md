# User guide

Sekka follows Gran Turismo 7 from the game's own telemetry and shows what
a driver needs during a race: laps to go, fuel, tyres and pit stops. This guide is also in
the app, under **Help**. There, the parts marked *walkthrough* can be tried on the real
pages, on a recorded race, with no PlayStation on and nothing of yours touched.

## How to

<!-- show: first-drive -->
### Track your first drive

1. Turn on the PS5, start Gran Turismo 7 and open the tracker, in any order. It looks for
   the console by itself.
2. Drive. A session starts when your car is on the road.
3. Tap the tyres you are on. The game does not say which they are.
4. When a race is about to start the page says **On the grid**. If it is a timed race, type
   how long it is and press **Set**: the game does not say that either. The length of a race
   of laps is read from the game.
5. When you are done, close it or leave it. There is nothing to save and nothing to end.

<!-- show: race-page -->
### Read the race page

The top row answers what you ask on a straight: how many laps are left, how much time, when
to stop next, and how the last lap was. The row under it is fuel and tyres. Anything in
amber is worked out ahead of time and can still change; anything plain has been measured.

![The race page, on lap 10 of a 40-minute race](../../../docs/pictures/race.png)

<!-- show: pit-stop -->
### Make a pit stop

1. Before the stop, press **What to do at a stop** in the next stop tile to see what is
   coming.
2. As you enter the pits the panel comes up by itself. Refuel until the car has the litres
   it names. The figure turns green when there is enough.
3. Tap the tyres you are fitting, here or on your phone.
4. Drive off. The panel goes by itself.

The litres are what the rest of the race takes, rounded up to a whole litre and with nothing
added. If you want a margin, use the figure for one lap longer, which is under it.

![The pit stop panel](../../../docs/pictures/stop.png)

<!-- show: practice -->
### Find how long a set of tyres lasts

1. Drive with no race on, and tap the tyres you are on.
2. Stay out until the lap times fall away. Then do the same on the next compound.
3. The practice table suggests a stint length for each compound: the laps before the times
   began to fade. Press **Use** to take it, or type your own.

The next race in the same car at the same track is offered what you found.

![Practice, with a fade on the softs](../../../docs/pictures/practice.png)

<!-- show: phone -->
### Follow the race on your phone

Press **Phone** and scan the code with the phone on the same Wi-Fi as the computer. The
phone shows the race, and has the tyre buttons for the pits. In practice it can also take the
photograph of the tyres after a stint. It cannot change anything else.

<!-- show: arrange -->
### Arrange the dashboard

Pick a widget up by its title and drop it on another. **Layout** shows and hides widgets and
sets their widths. Long races, short races, practice, qualifying and laps with no race on
each keep an arrangement of their own.

<!-- show: simhub -->
### Run it beside SimHub

Only one program on a computer can receive the game's telemetry. SimHub can pass it on:

1. In SimHub, open the settings for Gran Turismo 7 and turn on **UDP forwarding**, to address
   `127.0.0.1` and port `33741`.
2. Start SimHub first.
3. In the tracker press **Listen on port 33741**, which it offers when it finds the telemetry
   taken. It is remembered for next time.

### Set a lap to beat

Left alone, the live delta is against your best lap of this session on the tyres now fitted.
To race another lap, open **Sessions**, choose the session it is in, pick it under **A**, and
press **Make lap A the lap to beat**. **Back to the fastest lap**, on the live delta tile,
undoes it.

### Put right what it got wrong

| What you see | What to do |
| --- | --- |
| The wrong tyres, or from the wrong lap | **Undo** or **Lap N instead** beside the tyre buttons |
| A lap that should not count: traffic, a spin, a penalty | **Leave out** beside the lap |
| A clean lap tagged off track | **Allow as best** beside the lap |
| Your race is shown as laps | **These laps are the race**, or type its length |
| A time trial is shown as a race | **This is not a race** |
| The clock is a second or two off the game's | **Clock −1 s** and **Clock +1 s** under the time remaining |
| No track named after the first lap | Pick it from the list at the top. It is known from then on |

### Report a problem

Press **Feedback**, say what you saw in your own words, and press **Keep this note**. Then
press **Copy everything to Downloads** and send the `gt7-test-data` folder. It holds your
sessions, recordings and notes.

## The opening page

<!-- about: watch w-use w-by-hand w-actions link-pill find-ps5 -->
### What it is waiting for

With no session on, the page says what the tracker is doing: looking for a PlayStation,
waiting for one to wake, or ready. If it cannot find yours, type the console's address: on
the PS5 it is under Settings, Network, Connection Status, View Connection Status. The
computer and the console have to be on the same network.

The pill in the header says whether telemetry is arriving. **Find the PS5** appears there
when it stops.

<!-- about: setup setup-back find-button settings-open start-button length-picks saved-start -->
### Set up by hand

The full form, for a race prepared beforehand: its length, starting tyres and settings, or a
practice or qualifying session of its own. You do not need it to start driving.

The race's length needs no keyboard: tap one of the usual lengths under the form, or use the
**−** and **+** beside hours, minutes and laps. Typing still works. Where you have kept a
race's settings under a name, **Use saved settings** beside the settings button fills in the
settings and the length in one go.

<!-- about: home -->
### What has been driven

Everything recorded so far, over the period you choose: how much you have driven, and for
each track and car your best lap, average and fuel a lap. A row opens the session its best
lap is in.

## In the header

<!-- about: car track place-pill -->
### Car, track and place

All three are read from the game. The track is named during lap 1 when only one road fits, or
at the end of it.

<!-- about: clock-pill sleep-pill -->
### Clock and sleep

The clock pill says which clock the game is timing the session on. The computer is kept awake
while a session runs; **may go to sleep** appears if it could not be asked to, and then you
should turn its sleep timer off.

<!-- about: settings-button settings-cancel settings-dialog last-settings -->
### Race settings

What the race's settings are in the game, copied in by hand because the game reports none of
them. All are optional. The ones that change most are the **usable tyres**, which leaves only
those buttons and lets the tracker work out more by itself; the **required tyres**; the
**minimum pit stops**; and the **refuelling speed**, which costs a stop before you have made
one. The last ones you entered are offered to each new session.

<!-- about: set-block-add set-block-less -->
### Weather, time of day and time speed

Under **Weather and time** in Race settings, as the lobby has them. **Preset weather** is one
value for the whole race; each is shown with the game's code, because three pairs of values
share their words. **Custom weather** is a value for each five minutes of a timed race: **Add
five minutes** adds a block like the one before it, and **Take the last away** removes one.
**Equal conditions** goes with preset weather only. The **time of day** and the **variable
time speed ratio** (x1 to x30) are kept with the session.

At a track the tracker has named, only what that layout offers is listed: no rain values where
it cannot rain, and the times of day between its earliest and its latest.

<!-- about: saved-pick saved-keep saved-drop -->
### Saved settings

At the top of Race settings. Type a name and press **Keep under this name**: the settings
below it, the laps a set lasts and the race's length are kept by the tracker, for practice,
qualifying and the race alike. Picking a name later fills everything in from it; with a
session being followed it is given those settings at once, and the race's length too where the
game has not said one. Keeping under a name you have used replaces what was there.
**Forget** removes the one picked. A session that began by itself offers your saved settings
by name, and takes none unasked.

<!-- about: phone-button phone-panel -->
### Phone

The address and code for following the race on a phone. Anyone on the same Wi-Fi who has the
address can see the page, tap the tyres, and send a reading of the tyres after a stint.

<!-- about: layout-button layout-reset layout-dialog -->
### Layout

What is on the dashboard, in what order and how wide. **Back to the default** undoes your
changes to the kind of page you are on.

<!-- about: review-button -->
### Sessions

Opens everything recorded on this computer. See *Looking back* below.

<!-- about: test-button test-dialog test-close test-weights-reset -->
### Car testing

Sets the cars you have driven in practice against each other. Each practice stint with the
tyres said is a run; cars are compared only on the same track and tyres, under the same
settings, once two of them have a full run of four clean laps there.

A car's score runs from 0 to 100 and is made of five parts: its average lap, how long its
tyres last, how it felt, the fuel it uses and its fastest lap. Each part is shown beside the
score, so the order can be checked against what it rests on. **How scores work** says what
counts for how much, and the weights there are yours to change; **Back to the usual weights**
puts them back. Tyre life is the wear a lap where the tyres were photographed after the
stint (see *Tyre wear from a photo*), and otherwise the laps before the times fade.

Below the scores: the cars that cannot be scored yet and why, what to drive next to tell more
of them apart, each car's best average lap at each track, and a board for one track. At the
foot, for each car at each track, mark how it felt from 1 to 5 and choose a verdict: keep,
test again or rule out. Choose the cars at the top: all of them, or one group such as Gr.3.

<!-- about: feedback-button fb-save fb-export feedback-dialog -->
### Feedback

Keeps a note with the lap you are on, and copies the recordings to Downloads.

<!-- about: end-button -->
### End session

Closes the session now. You do not have to: one closes by itself an hour after the car was
last on the road, unless it is a timed race with time left. After you press it, the next
session begins the next time you go out.

<!-- about: help-button guide-what guide-close w-walk walk-leave -->
### Help

This guide, the walkthroughs, and **What is this?**: press that, then anything on the page.

## The race page

A race of 15 laps or 20 minutes, or less, has a shorter page: laps to go, place, time, live
delta, sectors and laps. Everything below can be shown on either with **Layout**.

<!-- about: race_line -->
### The race, start to flag

The whole race as one line, in laps. What you have driven is in the colour of the tyres it was
driven on, with a notch at each stop. The dashed amber mark is the lap you have to stop by,
and the right-hand end is the flag.

<!-- about: laps_to_go length-save length-row length-quick -->
### Laps to go

How many more times you will cross the line, counting the lap you are on. In a race of laps it
is counted. In a timed race it is worked out from the time left and your pace, less the time
the stops still to come will cost, and is amber. If the page asks how long the race is, tap
one of the lengths under the question, or type it.

With no race on, the tile counts the laps you have done.

<!-- about: time_remaining -->
### Time remaining

The race's clock, or in a race of laps the time to the flag at your pace. The two buttons
shift it by a second when it does not agree with the game's.

<!-- about: next_stop s-stop-open -->
### Next stop

The last lap you can stop on, and why: whichever comes first of the fuel running out and the
tyres reaching the life you gave them. **What to do at a stop** opens the pit stop panel early,
for a stop at the end of this lap.

<!-- about: stop-now sn-close -->
### The pit stop panel

Comes up as you enter the pits. **Leave the pits with** is the litres the rest of the race
takes. **Tyres** is what to fit: a compound the race requires and you have not used, or whether
the set on the car lasts to the flag. With neither to go on it says the choice is yours.
**Hide** puts it away for this stop.

<!-- about: pace last_lap overall_average fastest_lap rolling_average current_lap laps_completed -->
### Last lap and pace

Your last lap against your best, with the average of the last few laps, which is what the
projections use, and the average of all that count. The single tiles with the same figures can
be shown with **Layout**.

<!-- about: fuel_to_flag fuel_level fuel_range -->
### Fuel to the flag

The litres you will have spare, or be short, at the end, with the fuel used a lap and how many
laps the tank has left. If you are a little short it also says the use a lap that would just
make it.

<!-- about: tyre_life life-down life-up -->
### Tyre life

The game does not report wear. You say how many laps a set of each compound lasts, with − and
+, and the tile counts down from it. It also shows how far your last three laps on the set are
off its best three, and offers a figure when your own laps suggest one.

<!-- about: stops_to_flag s-stops-use race_rules pace_calculator -->
### Stops, rules and the calculator

Hidden to begin with. **Stops to the flag** is the least number of stops fuel or tyres need.
**Race rules** lists what the race requires and what is still owed. The **pace calculator**
answers what a different lap time or number of stops would come to.

<!-- about: position -->
### Place in the race

As the game reports it. It is in the header too.

## Tyres

<!-- about: tyre_pad tyre-ask -->
### Tyres on the car

Tap the compound going on while you are in the pits, or the one on the car at the start. The
note under the buttons says which lap a tap counts from. If the race's rules leave only one
answer the tracker fills it in and marks it as assumed; otherwise a bar across the top asks
after a tyre change. **All** shows every compound.

<!-- about: tyre_surface -->
### Tyre surface

The surface temperature of each tyre. Blue is colder than that tyre's own average on this set,
red is hotter, and no colour is within 5 °C of it.

<!-- about: tyre_stints tyre_sets -->
### Tyre stints

Each set you have used: its laps, the race time on it, its average lap, and the lap its pace
began to fade. A *stint* here is the laps on one set of tyres.

<!-- about: pit_stops -->
### Pit stops

Each stop as it was seen: time in the pit lane and in the box, fuel added, whether tyres were
changed, and what it cost against two normal laps.

## Lap times

<!-- about: live_delta ld-unpin -->
### Live delta

How far ahead (green) or behind (red) you are at this point of the lap, against your best lap
of this session on the tyres now fitted. After a change of compound it is blank until you have
done a whole lap on the new one; the lap out of the pits does not count. There is no delta on
the first lap of a session.

<!-- about: stint_delta -->
### Stint delta

Each lap on this set of tyres, sector by sector, against the laps just before it. Green
gained time, yellow is about the same, red lost time. It says **fading** when three laps in a
row have lost time, or the last three are more than 0.8% off the best three.

<!-- about: laps -->
### Laps

Every lap with its time, tyres and place, and tags for laps that do not count. **Leave out**
keeps a lap and stops it counting towards anything. A lap with all four wheels off the road is
tagged **off track**: it stays in the averages and is not taken as your best, unless you press
**Allow as best**.

## A newer release

<!-- about: update-bar update-get update-notes update-later -->
### A newer release is out

Once a day the app asks GitHub whether a newer release has been published, and says so in a
bar at the top of the page, in its small window and beside the version at the foot of the
page. It installs nothing itself. **Download** fetches the download for your computer: unzip
it and open it, and it takes the place of the one that is running, with your sessions, your
settings and a session under way all kept. **What changed** opens the release's page.
**Later** puts the bar away until a still newer release; the line at the foot stays. The bar
keeps out of the way while a race is running. Nothing about you or your sessions is sent:
it is one request for the public list of releases.

## Dry and wet

<!-- about: track-row -->
### The track is dry or wet

A line above the dashboard, once weather has been entered or wherever the track is one that
can have rain. It shows the weather in force as you entered it and, with custom weather, which
block the race is in and what comes next. Rain makes the track **wet** and anything else
**dry**, from the lap it is entered on. Tap **dry** or **wet** when the track is not what the
weather makes it, a drying track after rain for one: what you say stands until the weather
entered next goes from dry to rain or back.

Wet laps are kept apart from dry ones. The lap to beat is one on the same tyres on a track
like this one; the pace the laps to go are worked out from is of laps on a track like this
one, once there is one; practice has a row for each; and a wet lap is marked **wet** in the
lap list. The game does not say how wet the track is, so this is as good as what is entered.

## Laps with no race on

<!-- about: kind-row -->
### Just laps, practice or qualifying

Laps with no race on show what practice and qualifying both need. Press **practice** or
**qualifying** to see one of the two. Only the page changes, and you can change your mind
later in **Sessions**. A race that follows is picked up by itself.

<!-- about: practice su-save -->
### Practice

For each compound: how long it held before the times fell away, your best and typical lap, and
the fuel a lap. **Use** takes the suggested stint length. The row at the foot is for the car's
own settings: stints driven with different ones are kept apart.

<!-- about: wear-dialog wear-save wear-drop -->
### Tyre wear from a photo

The game does not send tyre wear, so it is read off a picture. After a stint, photograph the
tyre bars the game shows, where red is worn and white is what is left. In the list of stints
press **Add a photo** on that stint's row and choose the picture. The four figures are read
off it and shown beside the part of the picture with the bars, for you to check and put right.
With the laps the set had done, that gives the wear a lap of the most worn tyre and how many
laps a set lasts down to a tenth left. **Keep this reading** keeps it with the stint; **Forget
it** takes it away. The figures can be typed with no picture at all. The picture is read on
this computer and is not sent anywhere.

The phone page does the same, which saves moving the picture: in practice it has a **Tyre
wear after a stint** panel. Choose the stint, take the picture, check the figures, keep. The
picture is read on the phone; the figures and the part of it with the bars go to the tracker.

<!-- about: qualifying -->
### Qualifying

Your best lap, each run's laps, and what your best sectors add up to. The first lap out of the
pits does not count.

<!-- about: beside -->
### Against the lap to beat, at this place

Where the lap to beat braked for the corner coming, how far you are from its line, and its
speed, gear and pedals beside yours. Figures only: it does not say what to do.

## Looking back

<!-- about: review-dialog review-close rv-import -->
### The sessions screen

Choose a session on the left to see its laps, sectors, places and tyres, and its figures: time
driven, average, spread and fuel a lap. **A race of** so many minutes or laps works out the fuel
a race driven like that session would take. **Save the laps as CSV** writes them for a
spreadsheet. **Bring in a lap file** takes a lap another driver saved with **Save lap A as a
file**.

<!-- about: rv-compare rv-play -->
### Two laps side by side

Pick one lap under **A** and one under **B**. The charts show where one gained on the other, and
**Play** runs both. This screen is to be redone, so the guide says no more about it yet.

## What the game does not tell

The tracker shows only what the game sends or you enter. The game does not send:

- which tyre compound is fitted, or how worn it is;
- tyre pressures;
- how long a timed race is, or any of the race's settings;
- the weather, the time of day, or whether the track is wet;
- penalties and flags.
