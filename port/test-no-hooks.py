#!/usr/bin/env python3
"""Acceptance test of the split of Boot.cp (#88): its debug hooks are gone, and each purpose has its own file.

Usage: test-no-hooks.py SOURCE_DIR GAME     (GAME: in the build directory of a build with WATERRACE_TESTING)

Checks that:
- with every variable of the old hooks set, the game still plays its intro and opens the main menu in a 640x480 window. It is
  the only way to see that no hook is left in the running game;
- nothing in Source reads the environment, or names a WATERRACE_ variable or a function of the hooks. WATERRACE_TESTING, which
  compiles the calls of the test driver, and the __WATERRACE_ include guards stay;
- no script in port or tools sets a variable that the game no longer reads;
- main() is in Boot.cp, and events and clock, presentation, QuickDraw and resources are each in another file next to it.
That the commits of the split only move code is for the reviewer: git diff --color-moved.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

from playscript import copy_game, play

VARIABLES = ["WINDOW_SIZE", "SCREENSHOT", "SCREENSHOT_FRAME", "SCREENSHOT_TIME", "SNAPSHOT", "TEST_PATTERN", "BOOT_ONLY",
	"FLYTHROUGH", "INTRO_ONLY"]
IN_SOURCE = re.compile(r"getenv|(?<!_)WATERRACE_(?!TESTING\b)|Demo_PracticeFlyThrough|Boot_ScreenshotTime|Boot_RequestScreenshot"
	r"|Boot_DrawTestPattern")
IN_SCRIPTS = re.compile(rf"WATERRACE_({'|'.join(VARIABLES)})\b")
PURPOSES = {
	"start-up": ["main", "Boot_Startup"],
	"events and clock": ["OSEventAvail", "Port_GetTicksNS"],
	"presentation": ["Boot_BeginFrame", "Boot_PresentFrame", "Fade1ToBlack"],
	"QuickDraw": ["Port_DrawPicture", "Port_CopyBits"],
	"resources": ["Get1Resource"],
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


def scan(folder, pattern):
	"""The lines with the pattern, in the text files under the folder. Follows links: the presets test has a tree of them."""
	found = []
	for parent, _, names in os.walk(source / folder, followlinks=True):
		for path in (Path(parent) / name for name in names):
			data = path.read_bytes()
			if b"\0" not in data and path.name != Path(__file__).name:
				found += [f"{path.relative_to(source)}:{number}: {line.strip()}"
					for number, line in enumerate(data.decode(errors="replace").splitlines(), 1) if pattern.search(line)]
	return found


def check_game():
	with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp:
		variables = {f"WATERRACE_{name}": "1" for name in VARIABLES}
		variables.update(WATERRACE_WINDOW_SIZE="800x600", WATERRACE_SCREENSHOT=tmp + "/hook.png", WATERRACE_SNAPSHOT=tmp + "/hook.png")
		result = play(copy_game(game, Path(tmp) / "game"), "deadline 60\nticks 240\nwait main menu\nsnapshot menu.png\nquit\n", Path(tmp) / "run",
			**variables)
		check(not result.killed and result.code == 0 and "menu.png" in result.snapshots,
			f"with the variables of the hooks, the game does not get to its main menu ({result.killed or result.code})", result.log)
		check(not Path(tmp, "hook.png").exists(), "WATERRACE_SCREENSHOT still writes a picture")
		size = Image.open(result.snapshots["menu.png"]).size if "menu.png" in result.snapshots else (640, 480)
		check(size == (640, 480), f"WATERRACE_WINDOW_SIZE still sets the size of the window: {size}")


def definitions():
	"""Function -> the files that define it, from the object files of the game."""
	found = {}
	for folder in ("WaterRace.dir", "WaterRaceGame.dir"):
		for path in (game.parent / "CMakeFiles" / folder).rglob("*.o"):
			symbols = subprocess.run(["nm", "-C", "--defined-only", path], capture_output=True, text=True, check=True, timeout=60).stdout
			for name in re.findall(r" T (\w+)(?:\(.*)?$", symbols, re.MULTILINE):
				found.setdefault(name, set()).add(path.name.removesuffix(".o"))
	return found


def check_split():
	defined = definitions()
	# CMake writes a space in the name of an object file as "_".
	beside = {path.name.replace(" ", "_") for path in (source / "Source/WaterRace final").iterdir()}
	used = {}
	for purpose, functions in PURPOSES.items():
		for function in functions:
			files = defined.get(function, set())
			if not check(len(files) == 1, f"{function} is defined in {sorted(files) or 'no file'}"):
				continue
			file, = files
			check(file in beside, f"{function} is in {file}, which is not next to Boot.cp")
			check((file == "Boot.cp") == (purpose == "start-up"), f"{function} ({purpose}) is in {file}")
			if file != "Boot.cp":
				other = used.setdefault(file, purpose)
				check(other == purpose, f"{file} mixes {other} and {purpose}")


source, game = (Path(arg).resolve() for arg in sys.argv[1:])
check_game()
for folder, pattern in (("Source", IN_SOURCE), ("port", IN_SCRIPTS), ("tools", IN_SCRIPTS)):
	lines = scan(folder, pattern)
	check(not lines, f"{len(lines)} line(s) of the hooks in {folder}", "\n".join(lines))
check_split()

if failures:
	sys.exit(f"{failures} failure(s)")
print("OK")
