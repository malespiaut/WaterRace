#!/usr/bin/env python3
"""Acceptance test of the test driver (#86), in a build with WATERRACE_TESTING.

Usage: test-driver.py GAME

Plays scripts (see playscript.py) and checks that:
- a script waits for the main menu, moves over Quit and clicks it, and the game exits with 0. Its snapshots are the menu's
  artwork, with Quit's "over" picture under the mouse. A click elsewhere does not end the game;
- two runs of that script write the same snapshots and state, byte for byte;
- a held key reaches the game: it skips the intro;
- a script that waits for a screen that never comes, one that ends while the game runs, one with an unknown command, and a
  game that aborts, all give 1. The deadline ends the first two, not another error.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import signal
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops

from playscript import play

BUTTONS = (0, 100)  # PICT 260, kMainButtonOffsetH and kMainButtonOffsetV
QUIT = (0, 403)  # PICT 211, Btns 128, button 5
LEAH = (288, 50, 640, 480)  # kLeahPosH, kLeahPosV

# Leah plays random loops in the menu: the idle pictures show if the seed is fixed.
QUIT_SCRIPT = """ticks 120
snapshot intro-1.png
ticks 180
snapshot intro-2.png
ticks 180
snapshot intro-3.png
wait main menu
snapshot menu.png
state menu.json
ticks 90
snapshot idle-1.png
ticks 500
snapshot idle-2.png
state idle.json
move 79 418
ticks 60
snapshot over.png
state over.json
click 79 418
"""
FILES = {"intro-1.png", "intro-2.png", "intro-3.png", "menu.png", "idle-1.png", "idle-2.png", "over.png", "menu.json", "idle.json",
	"over.json"}

ELSEWHERE_SCRIPT = """ticks 30
hold Escape 60
wait main menu
state skipped.json
click 300 20
ticks 120
snapshot still.png
state still.json
deadline 10
"""

NEVER_SCRIPT = """ticks 60
snapshot before.png
deadline 10
wait score
snapshot after.png
quit
"""

failures = 0


def check(ok, message, output=""):
	global failures
	if not ok:
		failures += 1
		print("FAIL:", message)
		for line in output.splitlines()[-15:]:
			print("    |", line)
		sys.stdout.flush()
	return ok


def ended(result, code, message):
	return check(not result.killed and result.code == code,
		f"{message}: expected exit code {code}, got {result.killed or result.code}", result.log)


def abort(process):
	"""Aborts the game once its script has started."""
	end = time.monotonic() + 300
	while process.poll() is None and time.monotonic() < end:
		if (scratch / "abort" / "before.png").exists():
			process.send_signal(signal.SIGABRT)
			return
		time.sleep(0.1)


def picture(number):
	return Image.open(Path(game).parent / "WaterRace Data/Interface PNG" / f"{number}.png").convert("RGB")


def check_menu(result, name, over):
	"""Compares a snapshot with the artwork, except where Leah is drawn. Returns Leah."""
	if not check(name in result.snapshots, f"no {name}", result.log):
		return None
	shot = Image.open(result.snapshots[name]).convert("RGB")
	expected = picture(200)
	leah = shot.crop(LEAH)
	lit = sum(ImageChops.difference(leah, expected.crop(LEAH)).convert("L").histogram()[16:]) / (leah.width * leah.height)
	check(lit > 0.05, f"{name}: Leah is not drawn")
	expected.paste(picture(260), BUTTONS)
	if over:
		expected.paste(picture(211), QUIT)
	expected.paste(leah, LEAH[:2])
	if check(shot.size == expected.size, f"{name}: the size is {shot.size}"):
		box = ImageChops.difference(shot, expected).getbbox()
		check(box is None, f"{name}: not the main menu {'with the mouse over Quit' if over else ''}, differs in {box}")
	return leah


def ticks(result, name):
	"""The time in a state file written in the main menu."""
	state = result.state.get(name)
	ok = isinstance(state, dict) and state.get("screen") == "main menu" and type(state.get("ticks")) is int
	return state["ticks"] if check(ok, f"{name}: expected the main menu and a time, got {state}") else None


def check_quit(first, second):
	for result in (first, second):
		ended(result, 0, "click on Quit")
	written = {*first.snapshots, *first.state}
	check(written == FILES, f"the script wrote {sorted(written)}, expected {sorted(FILES)}")
	lit = [sum(Image.open(first.snapshots[name]).convert("L").histogram()[49:]) for name in sorted(first.snapshots)
		if name.startswith("intro")]
	check(lit and max(lit) > 640 * 480 * 0.004, "the snapshots before the main menu are all black")
	menu, idle = check_menu(first, "menu.png", False), check_menu(first, "idle-1.png", False)
	check(menu != idle, "Leah does not move in 90 ticks")
	check_menu(first, "idle-2.png", False)
	check_menu(first, "over.png", True)
	start, idle_end, end = ticks(first, "menu.json"), ticks(first, "idle.json"), ticks(first, "over.json")
	if start is not None and idle_end is not None:
		check(590 <= idle_end - start <= 620, f"ticks 90 and ticks 500 took {idle_end - start} ticks")
	if idle_end is not None and end is not None:
		check(60 <= end - idle_end <= 75, f"ticks 60 took {end - idle_end} ticks")
	for name in sorted(FILES):
		a, b = scratch / "quit-1" / name, scratch / "quit-2" / name
		check(a.exists() and b.exists() and a.read_bytes() == b.read_bytes(), f"{name} differs between two runs")
	return start


def check_elsewhere(result, unskipped):
	ended(result, 1, "a script that ends while the game runs")
	check("deadline passed" in result.log, "a script that ends while the game runs: not ended by the deadline", result.log)
	check_menu(result, "still.png", False)
	ticks(result, "still.json")
	skipped = ticks(result, "skipped.json")
	if skipped is not None and unskipped is not None:
		check(skipped < unskipped - 60, f"Escape does not skip the intro: main menu after {skipped} ticks, {unskipped} without it")


def check_never(result, message):
	check("before.png" in result.snapshots, f"{message}: the script did not start", result.log)
	check("after.png" not in result.snapshots, f"{message}: the script went on after it")


game = sys.argv[1]
with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp:
	scratch = Path(tmp)
	# Alone first, with a short timeout: nothing else can work without it.
	if not ended(play(game, "quit\n", scratch / "first", 60), 0, "a script that only says quit"):
		sys.exit(1)

	with ThreadPoolExecutor() as pool:
		quit_1, quit_2, elsewhere, never, unknown, aborted = [pool.submit(play, game, script, scratch / name, started=started)
			for name, script, started in (
				("quit-1", QUIT_SCRIPT, None),
				("quit-2", QUIT_SCRIPT, None),
				("elsewhere", ELSEWHERE_SCRIPT, None),
				("never", NEVER_SCRIPT, None),
				("unknown", "no-such-command\nquit\n", None),
				("abort", NEVER_SCRIPT, abort))]

	unskipped = check_quit(quit_1.result(), quit_2.result())
	check_elsewhere(elsewhere.result(), unskipped)
	ended(never.result(), 1, "a wait for a screen that never comes")
	check("deadline passed" in never.result().log, "a wait for a screen that never comes: not ended by the deadline", never.result().log)
	check_never(never.result(), "a wait for a screen that never comes")
	ended(unknown.result(), 1, "an unknown command")
	result = aborted.result()
	check(result.code == 1 and result.killed != "timeout", f"a game that aborts: got {result.killed or result.code}", result.log)
	check_never(result, "a game that aborts")

if failures:
	sys.exit(f"{failures} failure(s)")
print("OK")
