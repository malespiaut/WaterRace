#!/usr/bin/env python3
"""Acceptance test of a gamepad in the Practice race (#80). In a build with WATERRACE_TESTING.

Usage: test-race-pad.py [--brake] GAME

Plays scripts (see playscript.py) with a virtual gamepad of SDL, and checks in the state files that:
- a pad at rest does nothing. The right trigger drives the ship by how far it is pressed, and the left stick turns it by how far it
  is moved, to both sides, but not when it is as far off its centre as a worn stick at rest. All the way, they do what Up, Left and
  Right do, and so does the d-pad to the left and right;
- the keys still work with a pad plugged in, and a key and the pad together do no more than one of them;
- A takes the turbo. Y goes through the cameras that F1 to F4 choose, one per press, however long it is held. X puts the ship back
  on the track. Back goes to the Browser. A press in the Browser does nothing in the race after it, and the pad works there. Start
  is left for the pause (#78);
- a pad that is unplugged in the race lets go of all it held. Plugged in again, it works, and it goes on when another one comes
  and goes. A pad that is plugged in at the main menu works in the race.
With --brake, only that the left trigger brakes and reverses by how far it is pressed (#78): all the way, it does what Down does.
The runs that are compared have the same clock and random seed, and differ only in what the player does.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import importlib
import math
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from playscript import copy_game, play

screens, browser, race, keys = (importlib.import_module(name) for name in ("test-screens", "test-browser", "test-race", "test-race-keys"))
check, state, ship, turned = screens.check, keys.state, keys.ship, keys.turned
SIZE = screens.SIZES[0]

UP, LEFT, RIGHT = "down Up\n", "down Left\n", "down Right\n"
FULL = "axis righttrigger 100\n"
# Name of the run -> what drives the ship, then what turns it as well
DRIVES = {
	"straight": (FULL, ""),
	"rest": (FULL, "axis leftx 8\n"),  # of 100: real sticks stop this far from their centre
	"rest-left": (FULL, "axis leftx -8\n"),
	"stick-40": (FULL, "axis leftx 40\n"),
	"stick-70": (FULL, "axis leftx 70\n"),
	"stick-right": (FULL, "axis leftx 100\n"),
	"stick-left": (FULL, "axis leftx -100\n"),
	"pad-right": (FULL, "button dpright 1\n"),
	"pad-left": (FULL, "button dpleft 1\n"),
	"keys-right": (UP, RIGHT),
	"keys-left": (UP, LEFT),
	"both": (UP + FULL, LEFT + "axis leftx -100\n"),
	"trigger-20": ("axis righttrigger 20\n", ""),
	"trigger-50": ("axis righttrigger 50\n", ""),
}
BRAKES = {"nothing": "", "key": "down Down\n", "trigger": "axis lefttrigger 100\n", "trigger-50": "axis lefttrigger 50\n", "both": "down Down\naxis lefttrigger 100\n"}
PRESSES = 10  # more than there are cameras


def drive_script(power, turn):
	"""The power of the engine grows slowly: in the first 2 s, half the trigger gives the same speed as all of it."""
	return (race.start(SIZE) + "plug\nticks 90\n" + state("idle") + power + "ticks 210\n" + state("fast")
		+ turn + "ticks 24\n" + state("turned") + "quit\n")


def brake_script(brake):
	return (race.start(SIZE) + "plug\nticks 30\n" + FULL + "ticks 150\naxis righttrigger 0\n" + state("fast") + brake + "ticks 60\n" + state("slow")
		+ "ticks 120\n" + state("back") + "ticks 60\n" + state("end") + "quit\n")


def tap(button):
	return f"button {button} 1\nticks 6\nbutton {button} 0\nticks 6\n"


# Ends before the ship gets to the edge of the terrain, where the race puts it back
UNPLUG = (race.start(SIZE) + "plug\nticks 6\n" + FULL + "ticks 60\naxis leftx -100\nticks 6\n" + state("held")
	+ "unplug\nticks 30\n" + state("lost") + "ticks 90\n" + state("later")
	+ "plug\nticks 30\n" + state("back") + FULL + "ticks 60\n" + state("again") + tap("y") + state("camera")
	+ "plug\nticks 6\nunplug\nticks 60\n" + state("other") + "axis righttrigger 0\nticks 150\n" + state("end") + "quit\n")

BUTTONS = (race.start(SIZE).replace("wait main menu\n", "wait main menu\nplug\nticks 6\n", 1) + "ticks 30\n" + state("view-0") + "snapshot view-0.png\n"
	+ "".join(tap("y") + state(f"view-{i}") + f"snapshot view-{i}.png\n" for i in range(1, PRESSES + 1))
	+ "button y 1\nticks 6\n" + state("press") + "ticks 60\n" + state("hold") + "button y 0\nticks 6\n" + state("release")
	+ FULL + "ticks 60\n" + state("no-turbo") + "button a 1\nticks 30\n" + state("turbo") + "button a 0\nticks 60\naxis righttrigger 0\n" + state("away")
	+ tap("x") + state("drop") + "button back 1\ndeadline 300\nwait browser\nbutton back 0\nticks 20\n" + state("browser") + tap("y") + tap("x")
	+ browser.button(SIZE, browser.SHIPS) + browser.button(SIZE, browser.PRACTICE) + "wait race\nticks 30\n" + state("second")
	+ FULL + "ticks 150\n" + state("second-fast") + "quit\n")


# --- Checks

def check_drives(found):
	"""found: the states of each run of DRIVES."""
	for name, states in found.items():
		(begin, _, _), (idle, _, speed) = ship(states["begin"]), ship(states["idle"])
		check(math.dist(begin, idle) < 3 and speed < 1, f"{name}: a pad at rest moves the ship, by {math.dist(begin, idle):.1f} m, at {speed:.1f} m/s")

	speed = {name: ship(states["fast"])[2] for name, states in found.items()}
	went = {name: keys.went(states["idle"], states["fast"]) for name, states in found.items()}
	check(speed["straight"] > 15 and went["straight"] > 20,
		f"the trigger does not drive the ship: after 3.5 s, {went['straight']:.1f} m ahead, at {speed['straight']:.1f} m/s")
	parts = [speed[name] / speed["straight"] for name in ("trigger-20", "trigger-50")]
	check(0.2 < parts[0] < parts[1] - 0.1 < 0.8, "the ship does not go by how far the trigger is pressed: "
		f"20% and 50% give {parts[0]:.0%} and {parts[1]:.0%} of the speed of 100%")

	right = {name: -turned(states["fast"], states["turned"]) for name, states in found.items()}
	turn = {name: right[name] - right["straight"] for name in found}  # the ship does not go quite straight by itself
	for name, sign in (("stick-right", 1), ("stick-left", -1), ("keys-right", 1), ("keys-left", -1)):
		check(sign * turn[name] > 10, f"{name} does not turn the ship to that side, but by {turn[name]:.1f} degrees to the right")
	parts = [turn[name] / turn["stick-right"] for name in ("stick-40", "stick-70")] if abs(turn["stick-right"]) > 1 else [0, 0]
	check(0.1 < parts[0] < parts[1] - 0.1 < 0.85, "the ship does not turn by how far the stick is moved: "
		f"40% and 70% give {parts[0]:.0%} and {parts[1]:.0%} of the turn of 100%")
	for name in ("rest", "rest-left"):
		check(abs(turn[name]) < 0.1, f"{name}: the stick has no dead zone, 8% turn the ship by {turn[name]:.2f} degrees")

	for name, other in (("stick-right", "keys-right"), ("stick-left", "keys-left"), ("pad-right", "keys-right"), ("pad-left", "keys-left"), ("both", "keys-left")):
		check(abs(speed[name] - speed[other]) < 0.05 * speed[other] and abs(turn[name] - turn[other]) < 0.05 * abs(turn[other]),
			f"{name} is not the same as {other}: {speed[name]:.1f} m/s and {turn[name]:.1f} degrees, expected {speed[other]:.1f} and {turn[other]:.1f}")


def check_brakes(found):
	"""found: the states of each run of BRAKES."""
	speed = {name: ship(states["fast"])[2] for name, states in found.items()}
	check(min(speed.values()) > 10 and max(speed.values()) - min(speed.values()) < 0.1, f"the ship is not as fast in each run before it brakes: {speed}")
	went = {name: (keys.went(states["fast"], states["slow"]), keys.went(states["back"], states["end"])) for name, states in found.items()}
	check(went["key"][1] < -0.3, f"Down does not reverse: the ship went {went['key'][1]:.1f} m ahead in the last second")
	for i, what in enumerate(("in the first second", "in the last second")):
		nothing, key, trigger, half, both = (went[name][i] for name in BRAKES)
		check(abs(trigger - key) < 0.05 * abs(nothing - key), f"the left trigger is not the same as Down: {what} the ship went {trigger:.1f} m ahead, with Down {key:.1f} m, without a brake {nothing:.1f} m")
		check(abs(both - key) < 0.05 * abs(nothing - key), f"Down and the left trigger are not the same as Down: {what} {both:.1f} m ahead, with Down {key:.1f} m")
	nothing, key, _, half, _ = (went[name][1] for name in BRAKES)
	check(key + 0.1 * (nothing - key) < half < nothing - 0.1 * (nothing - key), "the ship does not reverse by how far the left trigger is pressed: "
		f"with 50% it went {half:.1f} m ahead in the last second, with Down {key:.1f} m, without a brake {nothing:.1f} m")


def check_unplug(found):
	speeds = {name: ship(content)[2] for name, content in found.items()}
	check(speeds["held"] > 8, f"unplug: the ship is too slow to see it, {speeds}")
	check(speeds["back"] < 0.8 * speeds["held"], f"the ship goes on without the pad: {speeds}")
	check(all(content["text"] in ("", "CHECK POINT MISSED!") for content in found.values()), "unplug: the race put the ship back on the track: the speeds say nothing")
	turn = turned(found["lost"], found["later"])
	check(abs(turn) < 30, f"the ship turns by {turn:.0f} degrees without the pad")
	check(speeds["again"] > speeds["back"] + 4, f"the pad does not drive the ship after it was plugged in again: {speeds}")
	check(found["again"]["camera"] == "follow" and found["camera"]["camera"] != "follow", "Y does nothing after the pad was plugged in again")
	check(speeds["other"] > speeds["again"], f"the pad does not go on when another one comes and goes: {speeds}")
	check(speeds["end"] < 0.8 * speeds["other"], f"the ship goes on without the trigger, after another pad came and went: {speeds}")


def view(content):
	return content["camera"], content["onboard"] if content["camera"] == "onboard" else 0


def check_buttons(result, found):
	shots = race.load(result, "buttons")
	views = [view(found[f"view-{i}"]) for i in range(PRESSES + 1)]
	check(views[0] == ("follow", 0), f"the race begins with the camera {views[0]}")
	for i in range(1, PRESSES + 1):
		check(views[i] != views[i - 1], f"press {i} of Y does not change the camera {views[i]}")
		moved = race.difference(shots[f"view-{i - 1}"], shots[f"view-{i}"])
		check(moved > 5, f"press {i} of Y, from {views[i - 1]} to {views[i]}: the picture does not change, by {moved:.1f}")
	check({name for name, _ in views} == {"follow", "head", "onboard", "track"} and views[0] in views[1:], f"Y does not go through the cameras: {views}")
	press, hold, release = (view(found[name]) for name in ("press", "hold", "release"))
	check(views[-1] != press == hold == release, f"a long press of Y is not one press: {views[-1]}, then {press}, {hold}, {release}")

	turbo = [(found[name]["turbo"], found[name]["turbos"]) for name in ("no-turbo", "turbo")]
	check(turbo == [(False, 1), (True, 0)], f"A does not take the turbo: (on, left) is {turbo}")
	away, drop = (math.dist(ship(found["begin"])[0], ship(found[name])[0]) for name in ("away", "drop"))
	check(away > 15, f"the ship is only {away:.1f} m from the start before X")
	check(drop < 3 and found["drop"]["text"] == "PLAYER DROP!", f"X does not put the ship back at the start: {drop:.1f} m from it, text \"{found['drop']['text']}\"")
	check(result.state["browser.json"]["screen"] == "browser", "Back does not go to the Browser")
	second = found["second"]
	if check(second, "there is no second race"):
		check(view(second) == ("follow", 0) and second["text"] != "PLAYER DROP!", f"buttons that were pressed in the Browser work in the race: {view(second)}, text \"{second['text']}\"")
		check(ship(found["second-fast"])[2] > 15, f"the trigger does not drive the ship in a second race: {ship(found['second-fast'])[2]:.1f} m/s")


def main():
	brake = sys.argv[1:2] == ["--brake"]
	if len(sys.argv) != 2 + brake:
		sys.exit(__doc__)
	game = Path(sys.argv[-1]).resolve()
	with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp, ThreadPoolExecutor(6) as pool:
		def run(name, script):
			return pool.submit(lambda: play(copy_game(game, Path(tmp) / name / "game"), script, Path(tmp) / name / "run", 850))

		if brake:
			found = {name: run(name, brake_script(script)) for name, script in BRAKES.items()}
			found = {name: keys.races(result.result(), name) for name, result in found.items()}
			if None not in found.values():
				check_brakes(found)
			return

		# If the game knows no pad, the other scripts would say the same, slowly
		if keys.races(run("first", drive_script(*DRIVES["straight"])).result(), "driving with the pad") is None:
			return
		drives = {name: run(name, drive_script(*drive)) for name, drive in DRIVES.items()}
		unplug, buttons = run("unplug", UNPLUG), run("buttons", BUTTONS)
		found = {name: keys.races(result.result(), name) for name, result in drives.items()}
		if None not in found.values():
			check_drives(found)
		found = keys.races(unplug.result(), "unplug")
		if found:
			check_unplug(found)
		found = keys.races(buttons.result(), "buttons")
		if found:
			check_buttons(buttons.result(), found)


if __name__ == "__main__":
	try:
		main()
	except Exception as error:  # a state that is not there: CTest takes only 1 as a failure
		check(False, f"{type(error).__name__}: {error}")
		raise
	if screens.failures:
		sys.exit(f"{screens.failures} failure(s)")
	print("OK")
