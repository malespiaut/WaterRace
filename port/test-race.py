#!/usr/bin/env python3
"""Acceptance test of the Practice race (#76). In a build with WATERRACE_TESTING.

Usage: test-race.py [--save DIR] [--narrow] RACE_GAME [GAME]     (RACE_GAME: test-race.cpp, the game that prints where the ship is)
       test-race.py --physics PHYSICS_GAME                       (test-race-physics.cpp)

--save writes the pictures that have a reference image to DIR, as test-screens.py does. --narrow plays only the script of those
pictures: test-references.py --race runs it nine times.

Plays scripts (see playscript.py) that go from the main menu to the Browser, choose a ship and click Practice, and checks that:
- in a 640x480 and in a 1280x720 window, the race fills the window and shows the sky, the sea, the terrain, the player's ship and
  its wake, each where it belongs. RACE_GAME leaves one of them out at a time: what changes in the picture is that thing;
- the picture changes with time, and the wide picture is the 640x480 one with more at its sides;
- the pictures match port/references/race-*.png;
- the race runs for 60 s, with a ship that stays where it is and with one that is driven, with no report of a sanitizer and no
  link stub. Its clock goes as fast as the machine's, and the ship goes as far, at 10, 20 and 60 frames per second;
- a ship without a player does not leave;
- Game.cp calls no SL_* or DM* function, and no BlockMove in Source copies a whole Str31 out of a shorter literal.
With --physics, that a ship past the edges of the terrain, and collisions without sounds, do no harm.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import argparse
import importlib
import math
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from playscript import copy_game, play

screens, browser = importlib.import_module("test-screens"), importlib.import_module("test-browser")
check = screens.check
SOURCE = Path(__file__).resolve().parent.parent / "Source"

REFERENCES = {"start": "race-start", "slow": "race-wake"}
MINUTE = 3600  # ticks
DRIVE = "".join(f"hold Up {ahead}\nhold {turn} 40\n" for ahead, turn in
	((240, "Left"), (300, "Left"), (300, "Right"), (400, "Left"), (400, "Down"), (400, "Right"), (400, "Left"), (400, "Right"), (560, "Down")))
VISIBLE = 8  # of 255: a pixel that changes by more shows the thing

# What each thing must be: the picture, the least and the greatest part of the picture, and the lines that its middle is between,
# from the top (0) to the bottom (1)
THINGS = {
	"sky": ("wake", 0.30, 0.65, 0.10, 0.45),
	"sea": ("wake", 0.30, 0.65, 0.55, 0.90),
	"terrain": ("start", 0.02, 0.30, 0.20, 0.55),
	"ship": ("wake", 0.02, 0.25, 0.50, 0.95),
	"wake": ("wake", 0.005, 0.20, 0.60, 1.00),
}


# --- Scripts. 20 frames per second are enough here

def start(size):
	return (browser.start(size) + browser.button(size, browser.SHIPS) + browser.click(size, *browser.entry(0))
		+ browser.button(size, browser.PRACTICE) + "wait race\nstate begin.json\n")


def pictures_script(size):
	"""The ship at the start, slow, then fast. The slow one is a reference: the parts of the wake of a fast one lie in one plane, over
	each other, so that which of them is in front depends on the rasterizer."""
	return start(size) + "ticks 30\nsnapshot start.png\nhold Up 40\nticks 30\nsnapshot slow.png\nhold Up 240\nsnapshot wake.png\nhold Up 60\nsnapshot later.png\nquit\n"


def idle_script(size, ticks):
	"""With the game itself, where nobody drives."""
	return (start(size) + "ticks 30\nsnapshot first.png\nticks 60\nsnapshot second.png\n"
		+ f"ticks {ticks}\nsnapshot last.png\nstate end.json\nquit\n")


def drive_script(size):
	return start(size) + f"ticks 60\n{DRIVE}snapshot last.png\nstate end.json\nquit\n"


def speed_script(size, refresh):
	return start(size) + f"refresh {refresh}\nticks 30\nhold Up 330\nstate end.json\nquit\n"


# --- Checks

def load(result, message):
	"""The pictures of a script that has played to its end, or None. Checks the log for sanitizers, link stubs and errors."""
	names = re.findall(r"^Test script: snapshot (.*)\.png$", result.log, re.MULTILINE)
	report = re.search(r"^.*(ERROR: \w*Sanitizer|runtime error:).*(\n.*){0,8}", result.log, re.MULTILINE)
	check(report is None, f"{message}: a sanitizer report", report.group() if report else "")
	pictures = screens.shots(result, names, message)
	if pictures is None:
		return None
	for name in ("begin.json", *(["end.json"] if "state end.json" in result.log else [])):
		if not check(name in result.state and result.state[name]["screen"] == "race", f"{message}: {name}: not in the race"):
			return None
	return dict(zip(names, pictures))


def track(result):
	"""The lines that test-race.cpp prints: time in s, x, y, z, speed."""
	return [(int(time) / 100, *map(float, numbers)) for time, *numbers in re.findall(r"^race: (\d+) (\S+) (\S+) (\S+) (\S+)$", result.log, re.MULTILINE)]


def mask(a, b):
	"""White where the two pictures differ."""
	red, green, blue = ImageChops.difference(a, b).split()
	return ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda value: 255 * (value > VISIBLE))


def part(shot):
	return shot.histogram()[255] / (shot.width * shot.height)


def middle(shot):
	"""The mean position of the white pixels, from 0 to 1 across and down."""
	columns, rows = shot.resize((shot.width, 1), Image.BOX), shot.resize((1, shot.height), Image.BOX)
	return tuple(sum(i * value for i, value in enumerate(line.tobytes())) / (sum(line.tobytes()) or 1) / (max(line.size) - 1) for line in (columns, rows))


def difference(a, b):
	return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def check_things(shots, hidden, size):
	message, masks = "{}x{}".format(*size), {}
	for thing, (picture, least, most, top, bottom) in THINGS.items():
		if not shots or not hidden[thing]:
			continue
		found = mask(shots[picture], hidden[thing][picture])
		if thing == "terrain" and hidden["sea"]:  # the coast, not the ground under the clear water
			found = ImageChops.subtract(found, mask(shots[picture], hidden["sea"][picture]))
		masks[thing] = found
		# The parts are those of the 640x480 window: a wide one shows the same ship, between more of the rest
		small = thing in ("ship", "wake")
		covered = part(found) * (size[0] / size[1] / (640 / 480) if small else 1)
		x, y = middle(found)
		check(least <= covered <= most, f"{message}: the {thing} covers {covered:.1%} of the picture, expected {least:.1%} to {most:.0%}")
		check(top <= y <= bottom, f"{message}: the {thing} is at {y:.0%} of the height, expected {top:.0%} to {bottom:.0%}")
		if small:
			check(0.4 <= x <= 0.6, f"{message}: the {thing} is at {x:.0%} of the width, not in the middle")
	if len(masks) != len(THINGS) or not all(found.getbbox() for found in masks.values()):  # said above
		return
	# The window is full: the sky and the sea reach its sides, the sky its top and the sea its bottom
	box = ImageChops.lighter(masks["sky"], masks["sea"]).getbbox()
	check(box == (0, 0, *size), f"{message}: the sky and the sea fill only {box}")
	shot = shots["wake"]
	for thing in ("sky", "sea"):
		red, green, blue = ImageStat.Stat(shot, masks[thing]).mean
		check(blue > red + 30 and green > red, f"{message}: the {thing} is not blue, but {red:.0f}, {green:.0f}, {blue:.0f}")
	# Foam: it only makes the sea lighter
	without = hidden["wake"]["wake"]
	light, dark = (ImageStat.Stat(ImageChops.subtract(a, b), masks["wake"]).mean for a, b in ((shot, without), (without, shot)))
	check(min(light) > 10 and max(dark) < 2, f"{message}: the wake is not foam: {light} lighter, {dark} darker")
	bow, stern = masks["ship"].getbbox()[1], masks["wake"].getbbox()[1]
	check(stern > bow, f"{message}: the wake is not behind the ship, it begins at {stern} and the ship at {bow}")


def check_pictures(shots, size):
	message = "{}x{}".format(*size)
	for name, shot in shots.items():
		if not check(shot.size == size, f"{message}, {name}: the picture is {shot.size}"):
			return False
		colours = shot.getcolors(1 << 24)
		black = sum(count for count, colour in colours if sum(colour) < 30) / (shot.width * shot.height)
		check(len(colours) > 5000 and black < 0.1, f"{message}, {name}: {len(colours)} colours, {black:.1%} black")
	return True


def check_moves(shots, names, least, message):
	for before, after in zip(names, names[1:]):
		moved = difference(shots[before], shots[after])
		check(moved > least, f"{message}: the picture does not change from {before} to {after}, by {moved:.1f}")


def check_clock(result, message, seconds=0):
	"""The clock of the race against that of the test driver."""
	begin, end = (result.state[name]["ns"] / 1e9 for name in ("begin.json", "end.json"))
	lines = track(result)
	if not check(lines, f"{message}: test-race.cpp saw no race"):
		return []
	raced, passed = lines[-1][0] - lines[0][0], end - begin
	check(passed >= seconds, f"{message}: the script was in the race for {passed:.1f} s, expected {seconds}")
	# One line per second, and the last one may be up to a second old
	check(-0.2 <= passed - raced <= 1.3, f"{message}: the race went on for {raced:.1f} s in {passed:.1f} s")
	for time, *position, speed in lines:
		if not check(all(map(math.isfinite, position)) and abs(position[1]) < 30 and 0 <= speed < 150,
				f"{message}: after {time:.0f} s the ship is at {position}, at {speed} m/s"):
			break
	return lines


def at(lines, time):
	"""Where the ship was, between two lines."""
	for a, b in zip(lines, lines[1:]):
		if a[0] <= time <= b[0]:
			return [u + (v - u) * (time - a[0]) / (b[0] - a[0]) for u, v in zip(a[1:], b[1:])]
	return None


def check_speeds(results):
	found = {}
	for refresh, result in results.items():
		message = f"{refresh} frames per second"
		if load(result, message) is None:
			return
		lines = check_clock(result, message)
		found[refresh] = at(lines, 5)
		if not check(found[refresh], f"{message}: the race is not at its fifth second"):
			return
	for refresh, (x, y, z, speed) in found.items():
		other = found[60]
		apart, went = math.hypot(x - other[0], z - other[2]), math.hypot(other[0] - at_start[0], other[2] - at_start[2])
		check(apart < 0.1 * went, f"after 5 s, the ship is {apart:.1f} m from where it is at 60 frames per second, {went:.0f} m from the start, at {refresh}")


def check_source():
	game = (SOURCE / "WaterRace final/Game.cp").read_text(errors="replace")
	calls = sorted(set(re.findall(r"\b((?:SL_|DM[A-Z])\w*)\s*\(", re.sub(r"//.*", "", game))))
	check(not calls, f"Game.cp still calls {', '.join(calls)}")
	for path in sorted(SOURCE.rglob("*.cp")):
		for i, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
			if re.search(r'BlockMove\((kString_\w+|"[^"]*"),.*sizeof\(Str\d+\)\)', line):
				check(False, f"{path.name}:{i}: reads past the literal: {line.strip()}")


def physics(game):
	with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp:
		result = play(copy_game(game, Path(tmp) / "game"), screens.DEADLINE, Path(tmp) / "run", 850)
	lines = result.log.splitlines()
	for line in lines:
		if line.startswith("FAIL: "):
			check(False, line[6:])
	check(result.code == 0 and "done" in lines, f"the ships did not all go: exit code {result.killed or result.code}", result.log)


def main():
	global at_start
	parser = argparse.ArgumentParser()
	parser.add_argument("--save", type=Path, metavar="DIR")
	parser.add_argument("--narrow", action="store_true")
	parser.add_argument("--physics", action="store_true")
	parser.add_argument("race", type=Path)
	parser.add_argument("game", type=Path, nargs="?")
	args = screens.args = parser.parse_args()
	race = args.race.resolve()
	if args.physics:
		return physics(race)
	if not args.narrow and not args.game:
		parser.error("GAME is missing")
	if args.save:
		args.save.mkdir(parents=True, exist_ok=True)
	small = screens.SIZES[0]
	if not args.narrow:
		check_source()

	with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp, ThreadPoolExecutor(6) as pool:
		def run(program, name, script, **variables):
			return pool.submit(lambda: play(copy_game(program, Path(tmp) / name / "game"), script, Path(tmp) / name / "run", 850, **variables))

		if args.narrow:
			result = run(race, "pictures", pictures_script(small)).result()
			screens.check_references(result, REFERENCES)
			shots = load(result, "race")
			if shots:
				check_pictures(shots, small)
			return

		mains = {size: run(race, f"{size[0]}", pictures_script(size)) for size in screens.SIZES}
		# If the race does not start, the other scripts would say the same, slowly
		first = mains[small].result()
		screens.check_references(first, REFERENCES)
		shots = {size: load(result.result(), "race at {}x{}".format(*size)) for size, result in mains.items()}
		if None in shots.values() or not all(check_pictures(shots[size], size) for size in shots):
			return
		lines = track(first)
		if not check(lines, "test-race.cpp saw no race"):
			return
		at_start = lines[0][1:]

		game = args.game.resolve()
		hidden = {(size, thing): run(race, f"{size[0]}-{thing}", pictures_script(size), TEST_RACE_HIDE=thing) for size in shots for thing in THINGS}
		idle = {small: run(game, "idle", idle_script(small, MINUTE)), screens.SIZES[1]: run(game, "idle-wide", idle_script(screens.SIZES[1], 60))}
		drive = run(race, "drive", drive_script(small))
		speeds = {refresh: run(race, f"speed-{refresh}", speed_script(small, refresh)) for refresh in (10, 20, 60)}

		for size in shots:
			message = "{}x{}".format(*size)
			check_moves(shots[size], ("start", "slow", "wake", "later"), 5, message)
			check_things(shots[size], {thing: load(hidden[size, thing].result(), f"{message} without the {thing}") for thing in THINGS}, size)
		for name in ("start", "wake"):
			narrow, wide = (shots[size][name] for size in screens.SIZES)
			apart = difference(wide.crop((160, 0, 1120, 720)).resize(small, Image.BILINEAR), narrow)
			check(apart <= 12, f"{name}: the centre of the wide picture is not the 640x480 one, by {apart:.1f}")

		for size, result in idle.items():
			message = "the game at {}x{}".format(*size)
			pictures = load(result.result(), message)
			if pictures and check_pictures(pictures, size):
				check_moves(pictures, ("first", "second", "last"), 3, message)
		if load(idle[small].result(), "60 s") is not None:
			begin, end = (idle[small].result().state[name]["ticks"] for name in ("begin.json", "end.json"))
			check(end - begin >= MINUTE, f"60 s: the race went on for {end - begin} ticks, expected {MINUTE}")
		if load(drive.result(), "60 s of driving") is not None:
			lines = check_clock(drive.result(), "60 s of driving", 60)
			if lines:
				check(lines[0][4] < 1 and math.dist(lines[0][1:4], at(lines, 1)[:3]) < 1, "without a key, the ship leaves")
				check(max(line[4] for line in lines) > 20, "the arrow keys do not drive the ship: too slow for a wake")
		check_speeds({refresh: result.result() for refresh, result in speeds.items()})


if __name__ == "__main__":
	main()
	if screens.failures:
		sys.exit(f"{screens.failures} failure(s)")
	print("OK")
