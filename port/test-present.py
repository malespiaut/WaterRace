#!/usr/bin/env python3
"""Acceptance test of the present function (#87): fades, 2D screens, events and quit. In a build with WATERRACE_TESTING.

Usage: test-present.py GAME

Plays scripts (see playscript.py) and checks that:
- in a fade to black over the main menu, every snapshot is the picture before the fade, darkened, with Leah (3D) in it;
- she is in the fade back in too;
- each fade gets darker on Local ColorGamma's curve, in its nominal time within 10%, on a 60 Hz and on a 30 Hz display;
- on the character screen, which draws no 3D while the mouse button is held, a snapshot shows the button's "down" picture, then
  its normal one once the mouse has left it, around the last 3D image. The release ends the game's "while(Button())";
- three keys that arrive in one event poll are all typed, in order;
- a click that arrives in one event poll counts once;
- a closed window ends the game with 0 from the intro, the main menu, the New Pilot screen, the character screen and a fade;
- "wait SCREEN" waits for a screen that the script has not used yet, and takes one that came while the script did something else.
The expected pictures are the artwork, or what the same game shows for slow input.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import math
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from playscript import play

LEAH = (288, 50, 640, 480)  # kLeahPosH, kLeahPosV; the character's context is the same
FLAT = (0, 0, 288, 480)  # no 3D here, in the main menu
STEP = 10e6  # Local ColorGamma.cp: one gamma step per 10 ms
FADE, QUIT_FADE = 15 * STEP, 2 * 15 * STEP  # kGammaSpeed; Shut_Down() asks for twice as many steps

# New menu.cp: the lines of text, centred on x = 194
NAME = (130, 154, 252, 188)
DIFFICULTY = (130, 188, 252, 215)
DIFFICULTY_BUTTON = (267, 202)  # Btns 129, button 2

BACK = (34, 404)  # Btns 160, button 1; its pictures are PICT 4012 (over) and 4013 (down)
BACK_CENTRE = (72, 413)

# The animation of a button of the main menu starts when the mouse gets there: with it, what follows does not depend on Leah's
# random loops. With no pilot saved, "Load pilot" fades the main menu to black and back.
MAIN_MENU = "hold Escape 60\nwait main menu\n"
OVER_QUIT = MAIN_MENU + "move 79 418\nticks 6\n"


def film(start, count, step):
	"""A snapshot every step ticks, each with its time."""
	return f"ticks {start}\n" + "".join(f"snapshot {i:03}.png\nstate {i:03}.json\nticks {step}\n" for i in range(count))


LOAD_SCRIPT = OVER_QUIT + "key L\n" + film(35, 65, 1)
QUIT_SCRIPT = OVER_QUIT + "key Q\n" + film(325, 45, 2)
SLOW_SCRIPT = OVER_QUIT + "refresh 30\nkey Q\n" + film(325, 55, 2)

HELD_SCRIPT = MAIN_MENU + """key N
wait new pilot
type test
key Return
wait character
move 72 413
ticks 6
snapshot over.png
press 72 413
ticks 6
snapshot held.png
move 200 20
ticks 6
snapshot left.png
release 200 20
ticks 30
snapshot released.png
key Escape
wait main menu
key Q
"""

# The name blinks 90 ticks after the last key: the snapshots are taken before.
INPUT_SCRIPT = MAIN_MENU + """key N
wait new pilot
type abc
ticks 10
snapshot abc.png
key Backspace
type b
ticks 10
snapshot abb.png
key Backspace
key Backspace
key Backspace
ticks 10
snapshot empty.png
burst abc
ticks 30
snapshot burst.png
snapshot medium.png
click 267 202
ticks 10
snapshot hard.png
click 267 202
ticks 10
snapshot easy.png
click 267 202
ticks 10
snapshot medium-again.png
press 267 202
release 267 202
ticks 60
snapshot tapped.png
key Escape
wait main menu
key Q
"""

WAIT_SCRIPT = MAIN_MENU + """key L
wait main menu
state second.json
key N
ticks 900
state new-pilot.json
wait new pilot
state used.json
key Escape
wait main menu
state third.json
key Q
"""

# A game that ignores the closed window writes late.png, then quits: the test does not wait for the deadline.
CLOSE = """snapshot closed.png
close
ticks 300
snapshot late.png
quit
"""
CLOSE_SCRIPTS = {
	"the intro": "ticks 120\n" + CLOSE,
	"the main menu": MAIN_MENU + CLOSE,
	"the New Pilot screen": MAIN_MENU + "key N\nwait new pilot\n" + CLOSE,
	"the character screen": MAIN_MENU + "key N\nwait new pilot\ntype test\nkey Return\nwait character\n" + CLOSE,
}

failures = 0


def check(ok, message, output=""):
	global failures
	if not ok:
		failures += 1
		print("FAIL:", message)
		for line in output.splitlines()[-6:]:
			print("    |", line)
		sys.stdout.flush()
	return ok


def ended(result, message):
	return check(not result.killed and result.code == 0,
		f"{message}: expected exit code 0, got {result.killed or result.code}", result.log)


def start(name, script):
	"""Plays the script with its own copy of the game: a saved pilot, from here or from a player, changes the menus."""
	root = scratch / name / "game"
	(root / "WaterRace Data").mkdir(parents=True)
	shutil.copy(game, root)
	for path in [*game.parent.glob("*.rsrc"), *(game.parent / "WaterRace Data").iterdir()]:
		if path.name not in ("Pilots", "Add ons"):
			(root / path.relative_to(game.parent)).symlink_to(path)
	return pool.submit(play, root / game.name, script, scratch / name / "run")


def picture(number):
	return Image.open(game.parent / "WaterRace Data/Interface PNG" / f"{number}.png").convert("RGB")


def shots(result, *names):
	"""The snapshots, or None and a failure if one is missing."""
	missing = [name for name in names if name + ".png" not in result.snapshots]
	if check(not missing, f"no {', '.join(missing)}: the script stopped", result.log):
		return [Image.open(result.snapshots[name + ".png"]).convert("RGB") for name in names]
	return None


def same(a, b, box, tolerance=0):
	"""Tells if the two pictures are the same in the box, up to a difference per channel."""
	return max(high for _, high in ImageChops.difference(a.crop(box), b.crop(box)).getextrema()) <= tolerance


def lit(shot, artwork):
	"""How much of the 3D area is not the artwork behind it."""
	difference = ImageChops.difference(shot.crop(LEAH), artwork.crop(LEAH)).convert("L").histogram()
	return sum(difference[8:]) / sum(difference)


def darker(shot, level):
	return shot.point([round(value * level) for value in range(256)] * 3)


def frames(result, message):
	"""The film as (time in ns, brightness, picture). Brightness: 1 in the first picture, measured where there is no 3D."""
	film = []
	for name in sorted(result.snapshots):
		if Path(name).with_suffix(".json").name in result.state:
			shot = Image.open(result.snapshots[name]).convert("RGB")
			film.append([result.state[Path(name).with_suffix(".json").name]["ns"], sum(ImageStat.Stat(shot.crop(FLAT)).sum), shot])
	if not check(len(film) > 20 and film[0][1] > 0, f"{message}: no film", result.log):
		return []
	return [(time, light / film[0][1], shot) for time, light, shot in film]


def fades(film):
	"""Cuts the film into its fade to black and what comes after."""
	dark = next((i for i, frame in enumerate(film) if frame[1] == 0), len(film))
	first = next((i for i, frame in enumerate(film[:dark]) if frame[1] < 0.99), dark)
	return first, dark


def check_time(film, nominal, message):
	"""The curve is progress = sqrt(1 - brightness), from 0 to 1: its slope (least squares) gives the time of the whole fade."""
	first, dark = fades(film)
	if not check(0 < first and dark < len(film), f"{message}: no fade to black in the film"):
		return
	points = [(time, math.sqrt(1 - light)) for time, light, _ in film[first:dark]]
	if not check(len(points) >= 3, f"{message}: only {len(points)} pictures between full light and black"):
		return
	x, y = [sum(values) / len(points) for values in zip(*points)]
	slope = sum((a - x) * (b - y) for a, b in points) / sum((a - x) ** 2 for a, _ in points)
	check(abs(1 / slope - nominal) <= 0.1 * nominal, f"{message}: it takes {1e-6 / slope:.0f} ms, expected {nominal / 1e6:.0f} ms")


def check_fade(film):
	first, dark = fades(film)
	if not check(0 < first and dark < len(film), "no fade to black over the main menu in the film"):
		return
	artwork = picture(200)
	unfaded = film[first - 1][2]
	check(lit(unfaded, artwork) > 0.05, "Leah is not in the picture that the fade starts from")
	half = [frame for frame in film[first:dark] if 0.3 <= frame[1] <= 0.8]
	check(half, "no picture half-way through the fade")
	for _, light, shot in half:
		check(same(shot, darker(unfaded, light), (0, 0, *shot.size), 3), f"at {light:.0%}, a fade is not the picture before it, darkened")
	back = [frame for frame in film[dark:] if 0.3 <= frame[1] <= 0.8]
	check(back, "no picture half-way through the fade from black")
	for _, light, shot in back:
		check(lit(shot, darker(artwork, light)) > 0.05, f"at {light:.0%}, Leah is not in the fade from black")


def check_held(result):
	ended(result, "a button held, left and released on the character screen")
	pictures = shots(result, "over", "held", "left", "released")
	if not pictures:
		return
	over, held, left, released = pictures
	artwork = picture(4000)
	for shot, number, message in ((over, 4012, "over it"), (held, 4013, "held on it"), (left, None, "held and moved away"),
			(released, None, "released elsewhere")):
		expected = artwork.copy()
		if number:
			expected.paste(picture(number), BACK)
		box = (*BACK, BACK[0] + picture(4012).width, BACK[1] + picture(4012).height)
		check(same(shot, expected, box), f"the Cancel button is wrong with the mouse {message}")
	check(lit(held, artwork) > 0.05, "the character is not in the picture while the button is held")
	check(same(held, left, LEAH), "the 3D area changes while the button is held: this test needs a loop that draws no 3D")


def check_input(result):
	ended(result, "keys and clicks on the New Pilot screen")
	pictures = shots(result, "abc", "abb", "empty", "burst")
	if pictures:
		abc, abb, empty, burst = pictures
		check(not same(abc, abb, NAME) and not same(abc, empty, NAME), "the typed names look the same")
		check(same(burst, abc, NAME), "a, b and c in one event poll do not give the name \"abc\"")
	pictures = shots(result, "medium", "hard", "easy", "medium-again", "tapped")
	if pictures:
		medium, hard, easy, again, tapped = pictures
		check(not same(medium, hard, DIFFICULTY) and not same(hard, easy, DIFFICULTY) and not same(easy, medium, DIFFICULTY)
			and same(again, medium, DIFFICULTY), "slow clicks do not go through the three difficulties")
		seen = [name for name, shot in (("0 or 3", medium), ("1", hard), ("2", easy)) if same(tapped, shot, DIFFICULTY)]
		check(seen == ["1"], f"a click in one event poll counts {' or '.join(seen) or 'some other number of'} times")


def check_wait(result):
	ended(result, "a script that waits for the main menu three times")
	for name, count, message in (("second", 2, "waited for the main menu again"), ("third", 3, "waited for it a third time")):
		before, found, _ = result.log.partition(f"Test script: state {name}.json\n")
		seen = before.count("Interface: main menu ready\n")
		check(found and seen == count, f"the script {message}, and went on after the main menu came {seen} time(s)", result.log)
	ticks = [result.state.get(name, {}) for name in ("new-pilot.json", "used.json")]
	check(all(state.get("screen") == "new pilot" for state in ticks) and ticks[1]["ticks"] - ticks[0]["ticks"] <= 6,
		f"a wait for a screen that came earlier: {ticks}")


def check_close(result, message):
	ended(result, f"a window closed in {message}")
	check("closed.png" in result.snapshots, f"a window closed in {message}: the script did not get there")
	check("late.png" not in result.snapshots, f"a window closed in {message}: the game still runs 300 ticks later")


game = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp, ThreadPoolExecutor(6) as pool:
	scratch = Path(tmp)
	held = start("held", HELD_SCRIPT)  # first: the longest if it reaches the deadline
	load = start("load", LOAD_SCRIPT + "wait main menu\nquit\n")
	closed = {message: start(f"close-{i}", script) for i, (message, script) in enumerate(CLOSE_SCRIPTS.items())}
	quit_60, quit_30 = start("quit", QUIT_SCRIPT), start("slow", SLOW_SCRIPT)
	typed, waited = start("input", INPUT_SCRIPT), start("wait", WAIT_SCRIPT)

	film_60 = frames(load.result(), "Load pilot")
	if film_60:
		check_fade(film_60)
		check_time(film_60, FADE, "the fade of Load pilot")
		# The same script has the same fade: closes the window at its darkest picture before half light.
		first, dark = fades(film_60)
		middle = next((i for i in range(first, dark) if film_60[i][1] < 0.7), None)
		if middle is not None:
			script = LOAD_SCRIPT.partition(f"state {middle:03}.json\n")[0] + CLOSE
			result = start("close-fade", script).result()
			check_close(result, "a fade")
			pictures = shots(result, f"{middle:03}")
			check(pictures and same(pictures[0], film_60[middle][2], FLAT), "the window was not closed in the fade")
	check_time(frames(quit_60.result(), "Quit"), QUIT_FADE, "the fade of Quit")
	check_time(frames(quit_30.result(), "Quit at 30 Hz"), QUIT_FADE, "the fade of Quit on a 30 Hz display")
	check_held(held.result())
	check_input(typed.result())
	check_wait(waited.result())
	for message, run in closed.items():
		check_close(run.result(), message)

if failures:
	sys.exit(f"{failures} failure(s)")
print("OK")
