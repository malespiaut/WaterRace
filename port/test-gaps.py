#!/usr/bin/env python3
"""Acceptance tests of what the game says when something is missing (#90). In a build with WATERRACE_TESTING.

Usage: test-gaps.py CASE GAME SOURCE_DIR     (GAME: test-gl-driver.cpp, the game with its message boxes on stderr)

CASE is one of:
- preload: with a ship file cut short, in Ships or in Core, the game shows one message box with the original text of the error,
  logs the same text, and exits by itself with an error, without a crash. It does not get to its main menu;
- message: with a ship file that is a copy of another ship, so has the same ID, the log has the original text, with the name of the file in place of ^3. This error
  was never fatal: the game goes on to its main menu and exits with 0;
- subsystems: with good data, the start-up log has one line "NAME: not ported yet" for each subsystem that is not ported, no
  other such line, and no error.
The texts are copied from the resources of the retail game ('ErAc' 150, 'ErCd' 128 and 150, in "WaterRace 1.0.1 [English].rsrc"):
its spelling is "occured". White space and line ends don't matter.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game.
"""
import re
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from playscript import copy_game, play

PRELOAD_ERROR = "An error occured while preprocessing the content of the data folders."
END_OF_FILE = ["(-39: End of file.)", "There is data missing in this file. Restore a backup copy."]
SAME_ID = ['An error occured while scanning the ship file "Speed Boat".', "(135: ID conflict.)",
	"This ship has the same ID as another ship in the data folders."]

# Subsystem -> the link stub that stands for it (port/link-stubs.cpp). Without that stub, it is ported, and its line must be gone.
STUBS = {"sound": "SndNewChannel", "input": "_Z10ISpStartupv", "network": "_Z17InitOpenTransportv"}
# These have no stub. The task that ports one takes it off this list.
NOT_PORTED = {"music", "preferences"}

MENU_SCRIPT = "refresh 20\nhold Escape 60\nwait main menu\nticks 10\nsnapshot menu.png\nquit\n"

failures = 0


def check(ok, message, output=""):
	global failures
	if not ok:
		failures += 1
		print("FAIL:", message)
		for line in output.splitlines()[-12:]:
			print("    |", line)
		sys.stdout.flush()
	return ok


def start(name, folder=None, change=None):
	"""Plays MENU_SCRIPT with a copy of the game. change: a function that changes a real copy of the data folder FOLDER."""
	copy = copy_game(game, scratch / name / "game")
	if change:
		data = copy.parent / "WaterRace Data" / folder
		original = data.resolve()
		data.unlink()
		shutil.copytree(original, data)
		change(data)
	return pool.submit(play, copy, MENU_SCRIPT, scratch / name / "run")


def no_crash(result, message):
	return check(not result.killed and not re.search(r"Sanitizer|runtime error:|unimplemented|deadline passed", result.log),
		f"{message}: a crash or a hang ({result.killed or result.code})", result.log)


def at_menu(result, message):
	return no_crash(result, message) and check(result.code == 0 and "menu.png" in result.snapshots,
		f"{message}: expected the main menu and exit code 0, got {result.code}", result.log)


def words(text):
	return " ".join(text.split())


def cut(name, size):
	def change(folder):
		with open(folder / name, "r+b") as file:
			file.truncate(size((folder / name).stat().st_size))
	return change


def test_preload():
	runs = {
		"Ships/Air Boat cut in half": start("half", "Ships", cut("Air Boat", lambda size: size // 2)),
		# The tag table is the end of the file: the header and all the data are there
		"Core/G-Boat without its last 100 bytes": start("table", "Core", cut("G-Boat", lambda size: size - 100)),
	}
	for message, run in runs.items():
		result = run.result()
		no_crash(result, message)
		check(result.code != 0, f"{message}: exit code 0", result.log)
		check("menu.png" not in result.snapshots, f"{message}: the game goes on to its main menu")
		log = words(result.log)
		boxes = re.findall(r"Message box: [^:]*: (.*?)(?=Message box: |$)", log)
		if check(len(boxes) == 1, f"{message}: expected one message box, got {len(boxes)}", result.log):
			check(boxes[0].startswith(PRELOAD_ERROR), f"{message}: the message box does not start with \"{PRELOAD_ERROR}\"", result.log)
		for text in [PRELOAD_ERROR] + END_OF_FILE:
			check(log.count(text) >= 2, f"{message}: \"{text}\" is not both in the message box and in the log", result.log)


def test_message():
	def change(folder):
		shutil.copy(folder / "Air Boat", folder / "Speed Boat")  # not one more file: 8 ships are the most the game reads

	message = "two ships with one ID"
	result = start("same-id", "Ships", change).result()
	at_menu(result, message)
	for text in SAME_ID:
		check(text in words(result.log), f"{message}: the log does not have the text {text}", result.log)


def test_subsystems():
	stubs = (source / "port/link-stubs.cpp").read_text()
	expected = sorted(NOT_PORTED | {name for name, symbol in STUBS.items() if f'\\"{symbol}\\"' in stubs})
	result = start("good").result()
	at_menu(result, "good data")
	startup = result.log.partition("Test script: ticks 10\n")[0]  # up to the main menu
	found = sorted(re.findall(r"^(.*): not ported yet\b", startup, re.MULTILINE))
	check(found == expected, f"the start-up log says that {found} are not ported, expected {expected}", startup)
	check(result.log.count("not ported yet") == len(found), "a line \"not ported yet\" after start-up, or of another form", result.log)
	check(not re.search(r"^(Message box|WaterRace): |occured", result.log, re.MULTILINE), "an error with good data", result.log)


case, game, source = sys.argv[1], Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp, ThreadPoolExecutor(2) as pool:
	scratch = Path(tmp)
	{"preload": test_preload, "message": test_message, "subsystems": test_subsystems}[case]()

if failures:
	sys.exit(f"{failures} failure(s)")
print("OK")
