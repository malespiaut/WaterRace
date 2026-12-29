#!/usr/bin/env python3
"""Acceptance test of the keyboard in the Practice race (#77). In a build with WATERRACE_TESTING.

Usage: test-race-keys.py GAME SHIPS_GAME     (SHIPS_GAME: test-race-keys.cpp, a race with six ships and a location with cameras)

Plays scripts (see playscript.py) with the original keys (ISpRoutines.r), and checks in the state files that:
- without a key the ship stays where it is. Up drives it, Left and Right turn it, also while Up is down. It slows down when Up is
  released, Down drives it backwards, and Space takes the turbo;
- Tab puts it back on the track, with the text of the game. F1 to F5 choose the camera: F3 again is the next one on board, and F5
  does nothing in a location without cameras. 0 to 8 choose the ship to look at, by the position of the key: on an AZERTY keyboard
  these keys type other characters. F9 to F12 change the volumes by one step, from 0 to 255. Backspace writes a picture of the
  race to a file "WR Screenshot N". Escape goes back to the Browser;
- each press counts once: none is lost if several come between two frames, and a key that repeats is one press. A press in the
  Browser does nothing in the race after it, and the keys work in a second race;
- a window that loses the focus releases all keys, and a key that is pressed again works;
- the game does not say that the input is not ported, port/link-stubs.cpp has no ISp* function, and no test has its own keyboard.
What each key does is what InputSprocket_HandleGameInput says for a Practice race: it has no pause.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import importlib
import math
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from playscript import copy_game, play

screens, browser, race = (importlib.import_module(name) for name in ("test-screens", "test-browser", "test-race"))
check = screens.check
ROOT = Path(__file__).resolve().parent.parent
SIZE = screens.SIZES[0]
LOCATION = "Halong"
SHIPS = 6
VOLUME_STEP, VOLUME_MAX = 16, 255  # kVolume_Step, kVolume_Max


# --- Scripts

def state(name):
	return f"state {name}.json\n"


def taps(key, count):
	"""Presses that all come in one event poll."""
	return f"down {key}\nup {key}\n" * count


DRIVE = (race.start(SIZE) + "ticks 600\n" + state("idle")
	+ "down Up\nticks 150\n" + state("fast") + "down Left\nticks 30\n" + state("left")
	+ "up Left\nticks 20\n" + state("straight") + "down Right\nticks 30\n" + state("right")
	+ "up Right\nup Up\nticks 6\n" + state("released") + "ticks 180\n" + state("slow")
	+ "down Down\nticks 180\n" + state("back") + "up Down\nticks 6\n" + state("no-turbo")
	+ "down Up\ndown Space\nticks 30\nup Space\n" + state("turbo") + "ticks 60\nup Up\n" + state("away")
	+ "key Tab\n" + state("drop") + "quit\n")

FOCUS = (race.start(SIZE) + "down Up\nticks 60\ndown Left\nticks 6\n" + state("held")
	+ "unfocus\nticks 30\n" + state("lost") + "ticks 90\n" + state("later")
	+ "down Up\nticks 60\n" + state("again") + "quit\n")

# Name of the state -> keys, then what the state must have
CAMERAS = {
	"head": ("F2", dict(camera="head", target=0)),
	"onboard-0": ("F3", dict(camera="onboard", onboard=0)),
	"onboard-1": ("F3", dict(camera="onboard", onboard=1)),
	"track": ("F4", dict(camera="track")),
	"no-tv": ("F5", dict(camera="track")),  # the Practice Zone has no cameras
	"one-ship": ("8", dict(camera="track", target=0)),
	"follow": ("F1", dict(camera="follow", target=0)),
}
TARGETS = {
	"follow-3": ("3", dict(camera="follow", target=2)),
	"follow-8": ("8", dict(camera="follow", target=SHIPS - 1)),  # there is no eighth ship: the last one
	"follow-1": ("1", dict(camera="follow", target=0)),
	"follow-2": ("2", dict(camera="follow", target=1)),
	"follow-0": ("0", dict(camera="follow", target=0)),  # the player's
	"head-0": ("F2", dict(camera="head", target=0)),
	"head-4": ("4", dict(camera="head", target=3)),
	"onboard-4": ("F3", dict(camera="onboard", onboard=0, target=3)),
	"onboard-5": ("5", dict(camera="onboard", onboard=0, target=4)),  # the same camera, of another ship
	"track-5": ("F4", dict(camera="track", target=4)),
	"track-6": ("6", dict(camera="track", target=5)),
	"track-7": ("7", dict(camera="track", target=5)),
	"tv": ("F5", dict(camera="tv", target=0)),  # it follows the first ship, whatever the keys say
	"tv-3": ("3", dict(camera="tv", target=0)),
	"follow-last": ("F1", dict(camera="follow", target=0)),
}


def views(keys):
	return "".join(f"key {key}\nticks 6\n{state(name)}snapshot {name}.png\n" for name, (key, _) in keys.items())


KEYS = (race.start(SIZE) + "ticks 30\nsnapshot start.png\n" + views(CAMERAS)
	+ "".join(f"key {key}\n" + state(key) for key in ("F9", "F10", "F11", "F12"))
	+ taps("F12", 3) + "ticks 30\n" + state("three")
	+ "down F9\n" + "ticks 3\ndown F9\n" * 10 + "up F9\nticks 30\n" + state("repeat")
	+ taps("F9", 17) + taps("F11", 17) + "ticks 180\n" + state("least")
	+ taps("F10", 17) + taps("F12", 17) + "ticks 180\n" + state("most")
	+ "snapshot before.png\nkey Backspace\nticks 60\nsnapshot after.png\n"
	+ "key Escape\nwait browser\nticks 20\n" + state("browser") + "key F3\nkey F9\n"
	+ browser.button(SIZE, browser.SHIPS) + browser.button(SIZE, browser.PRACTICE) + "wait race\nticks 30\n" + state("second")
	+ "hold Up 150\n" + state("second-fast") + "quit\n")

SHIPS_SCRIPT = race.start(SIZE) + "azerty\nticks 30\nsnapshot start.png\n" + views(TARGETS) + "quit\n"


# --- Checks

def races(result, message):
	"""The part "race" of the states of a script that has played to its end, or None."""
	if race.load(result, message) is None:
		return None
	check("input: not ported yet" not in result.log, f"{message}: the log says that the input is not ported", "")
	return {name.removesuffix(".json"): content.get("race") for name, content in result.state.items()}


def flat(vector):
	return vector[0], vector[2]


def ship(state):
	"""Position and direction on the map, and speed, of the player's ship."""
	found = state["ships"][0]
	return flat(found["position"]), flat(found["ahead"]), found["speed"]


def went(before, after):
	"""Metres that the ship went, ahead of where it was heading at first."""
	(a, ahead, _), (b, *_) = ship(before), ship(after)
	return sum((v - u) * w for u, v, w in zip(a, b, ahead))


def turned(before, after):
	"""Degrees, to the left of the player: x and z are such that the left of a ship that goes to -x is +z (see the pictures)."""
	(_, (x, z), _), (_, (x2, z2), _) = ship(before), ship(after)
	return math.degrees(math.atan2(x2 * z - z2 * x, x2 * x + z2 * z))


def check_drive(result):
	"""False if no key does anything: the other scripts would say the same, slowly."""
	found = races(result, "driving")
	if found is None:
		return False
	begin, idle, fast = found["begin"], found["idle"], found["fast"]
	moved = math.dist(ship(begin)[0], ship(idle)[0])
	check(moved < 3 and ship(idle)[2] < 1, f"without a key the ship does not stay: {moved:.1f} m in 10 s, at {ship(idle)[2]:.1f} m/s")
	drives = check(ship(fast)[2] > 15 and went(idle, fast) > 20,
		f"Up does not drive the ship: after 2.5 s, {went(idle, fast):.1f} m ahead, at {ship(fast)[2]:.1f} m/s")
	left, right = turned(fast, found["left"]), -turned(found["straight"], found["right"])
	drives = check(left > 15, f"Up and Left do not turn the ship to the left, but by {left:.0f} degrees") or drives
	check(right > 15, f"Up and Right do not turn the ship to the right, but by {right:.0f} degrees")
	released, slow = ship(found["released"])[2], ship(found["slow"])[2]
	check(slow < 0.8 * released, f"the ship does not slow down without Up: {released:.1f} m/s, then {slow:.1f} m/s after 3 s")
	back = went(found["slow"], found["back"]), went(found["back"], found["no-turbo"])
	check(back[1] < -0.3, f"Down does not drive the ship backwards: it went {back[0]:.1f} m ahead in 3 s, then {back[1]:.1f} m")
	turbo = [(found[name]["turbo"], found[name]["turbos"]) for name in ("no-turbo", "turbo")]
	check(turbo == [(False, 1), (True, 0)], f"Space does not take the turbo: (on, left) is {turbo}")
	away, drop = (math.dist(ship(begin)[0], ship(found[name])[0]) for name in ("away", "drop"))
	check(away > 15, f"the ship is only {away:.1f} m from the start before Tab")
	check(drop < 3 and found["drop"]["text"] == "PLAYER DROP!", f"Tab does not drop the ship at the start: {drop:.1f} m from it, text \"{found['drop']['text']}\"")
	return drives


def check_focus(result):
	found = races(result, "focus")
	if found is None:
		return
	speeds = {name: ship(found[name])[2] for name in ("held", "lost", "later", "again")}
	check(speeds["held"] > 8, f"focus: the ship is too slow to see it, {speeds}")
	check(speeds["later"] < speeds["held"], f"the ship goes on after the window has lost the focus: {speeds}")
	check(all(state["text"] == "" for state in found.values()), "focus: the race put the ship back on the track: the speeds say nothing")
	turn = turned(found["lost"], found["later"])
	check(abs(turn) < 30, f"the ship turns by {turn:.0f} degrees after the window has lost the focus")
	check(speeds["again"] > speeds["later"] + 4, f"Up does not work after the window has lost the focus: {speeds}")


def check_views(found, shots, keys, message):
	"""The camera and its ship in the states, and that each change shows in the pictures."""
	before = {"camera": "follow", "target": 0, "onboard": 0}, "start"
	for name, (key, expected) in keys.items():
		state = found[name]
		shown = {what: state[what] for what in expected}
		check(shown == expected, f"{message}, {key} ({name}): {shown}, expected {expected}")
		moved = race.difference(shots[before[1]], shots[name])
		if any(state[what] != before[0][what] for what in ("camera", "target", "onboard")):
			check(moved > 5, f"{message}, {key} ({name}): the picture does not change, by {moved:.1f}")
		before = state, name
		if state["camera"] in ("follow", "head", "onboard"):
			eyes = [math.dist(state["eye"], other["position"]) for other in state["ships"]]
			check(eyes[state["target"]] < 12, f"{message}, {key} ({name}): the camera is {eyes[state['target']]:.0f} m from the ship")


def check_screenshot(result, folder, shots):
	files = [path for path in folder.rglob("WR Screenshot *") if path.is_file() and not path.is_symlink()]
	if not check(len(files) == 1, f"Backspace wrote {len(files)} files \"WR Screenshot N\", expected 1", result.log):
		return
	try:
		shot = Image.open(files[0]).convert("RGB")
	except OSError as error:
		check(False, f"{files[0].name} is not a picture: {error}")
		return
	if check(shot.size == SIZE, f"{files[0].name}: the size is {shot.size}, expected {SIZE}"):
		apart = min(race.difference(shot, shots[name]) for name in ("before", "after"))
		check(apart < 12, f"{files[0].name} is not the picture of the race, it differs by {apart:.1f}")


def check_keys(result, folder):
	message = "one ship"
	found = races(result, message)
	if found is None:
		return
	shots = race.load(result, message)
	check_views(found, shots, CAMERAS, message)

	music, effects = found["follow"]["music"], found["follow"]["effects"]
	step = VOLUME_STEP
	for name, expected in {
		"F9": (music - step, effects), "F10": (music, effects), "F11": (music, effects - step), "F12": (music, effects),
		"three": (music, effects + 3 * step), "repeat": (music - step, effects + 3 * step),
		"least": (0, 0), "most": (VOLUME_MAX, VOLUME_MAX),
	}.items():
		volumes = found[name]["music"], found[name]["effects"]
		check(volumes == expected, f"volume keys, {name}: music and effects are {volumes}, expected {expected}")

	check_screenshot(result, folder, shots)
	check(result.state["browser.json"]["screen"] == "browser", "Escape does not go back to the Browser")
	second = found["second"]
	if check(second, "there is no second race"):
		check((second["camera"], second["music"]) == ("follow", VOLUME_MAX),
			f"keys that were pressed in the Browser work in the race: camera {second['camera']}, music {second['music']}")
		check(ship(found["second-fast"])[2] > 15, f"Up does not drive the ship in a second race: {ship(found['second-fast'])[2]:.1f} m/s")


def check_ships(result):
	found = races(result, "six ships")
	if found is None or not check(len(found["begin"]["ships"]) == SHIPS, f"six ships: there are {len(found['begin']['ships'])}"):
		return
	check_views(found, race.load(result, "six ships"), TARGETS, "six ships")


def check_source():
	stubs = re.findall(r"\.globl (_Z\d+ISp\w+)", (ROOT / "port/link-stubs.cpp").read_text())
	check(not stubs, f"port/link-stubs.cpp still has {len(stubs)} stubs of InputSprocket: {', '.join(stubs[:3])}...")
	for name in ("CMakeLists.txt", "port/test-race.cpp"):
		check("InputSprocket_GetShipInput" not in (ROOT / name).read_text(), f"{name}: a test replaces the keyboard of the game")


def main():
	if len(sys.argv) != 3:
		sys.exit(__doc__)
	game, ships_game = (Path(path).resolve() for path in sys.argv[1:])
	check_source()
	with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp, ThreadPoolExecutor(3) as pool:
		def run(program, name, script, **variables):
			folder = Path(tmp) / name
			# HOME: a screenshot may go to the player's folder
			return pool.submit(lambda: play(copy_game(program, folder / "game"), script, folder / "run", 850, HOME=str(folder), **variables))

		if not check_drive(run(game, "drive", DRIVE).result()):
			return
		focus, keys = run(game, "focus", FOCUS), run(game, "keys", KEYS)
		ships = run(ships_game, "ships", SHIPS_SCRIPT, TEST_RACE_LOCATION=LOCATION)
		check_focus(focus.result())
		check_keys(keys.result(), Path(tmp) / "keys")
		check_ships(ships.result())


if __name__ == "__main__":
	try:
		main()
	except Exception as error:  # a state that is not there: CTest takes only 1 as a failure
		check(False, f"{type(error).__name__}: {error}")
		raise
	if screens.failures:
		sys.exit(f"{screens.failures} failure(s)")
	print("OK")
