#!/usr/bin/env python3
"""Acceptance test (#86): the test driver is only in a build with WATERRACE_TESTING.

Usage: test-driver-off.py SOURCE_DIR SCRATCH_DIR     (deletes SCRATCH_DIR first)

Checks that:
- WATERRACE_TESTING is on in the debug and sanitize presets, which have the test-driver test, and off in release;
- the driver is in files of its own, which the release preset does not compile;
- the release game has none of the symbols those files define, and rejects --test-script: it names the option, exits with
  an error and plays nothing.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playscript import play

source, scratch = (Path(arg).resolve() for arg in sys.argv[1:])
deadline = time.monotonic() + 800  # below the CTest timeout, which would not count as an expected failure
failures = 0
env = {**os.environ, "CMAKE_BUILD_PARALLEL_LEVEL": str(os.cpu_count())}
if shutil.which("ccache"):
	env.update(CMAKE_CXX_COMPILER_LAUNCHER="ccache", CMAKE_C_COMPILER_LAUNCHER="ccache")


def check(ok, message, output=""):
	global failures
	if not ok:
		failures += 1
		print("FAIL:", message)
		for line in output.splitlines()[-25:]:
			print("    |", line)
		sys.stdout.flush()
	return ok


def step(*command, cwd=source):
	"""A step that the rest needs. Returns its output."""
	try:
		run = subprocess.run(list(map(str, command)), cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
			stderr=subprocess.STDOUT, text=True, errors="replace", timeout=max(1, deadline - time.monotonic()))
	except subprocess.TimeoutExpired:
		sys.exit(f"FAIL: out of time in: {' '.join(map(str, command))}")
	if not check(run.returncode == 0, f"{' '.join(map(str, command))}: exit code {run.returncode}", run.stdout):
		sys.exit(1)
	return run.stdout


def symbols(binary):
	"""The global symbols that a file defines, without the weak ones: inline functions and templates are in many files."""
	return set(re.findall(r"^[0-9a-f]+ [A-TX-Z] (\S+)$", step("nm", "--defined-only", binary), re.MULTILINE))


shutil.rmtree(scratch, ignore_errors=True)
compiled = {}  # preset -> source file -> its entry in compile_commands.json
for preset, expected in (("debug", "ON"), ("sanitize", "ON"), ("release", "OFF")):
	build = scratch / preset
	step("cmake", "--preset", preset, "-B", build, "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON")
	value = re.search(r"^WATERRACE_TESTING:\w+=(.*)$", (build / "CMakeCache.txt").read_text(), re.MULTILINE)
	value = value and value[1]
	check(value == expected, f"preset {preset}: WATERRACE_TESTING is {value}, expected {expected}")
	registered = re.search(r": test-driver$", step("ctest", "--test-dir", build, "-N"), re.MULTILINE)
	check(bool(registered) == (expected == "ON"), f"preset {preset}: test-driver is {'' if registered else 'not '}registered")
	compiled[preset] = {entry["file"]: entry for entry in json.loads((build / "compile_commands.json").read_text())
		if not Path(entry["file"]).name.startswith("test-")}

driver = sorted(compiled["debug"].keys() - compiled["release"].keys())
if not check(driver, "the debug and release presets compile the same files: there is no driver file"):
	sys.exit(1)

step("cmake", "--build", scratch / "release", "--target", "WaterRace")
game = scratch / "release/WaterRace"
in_game = symbols(game)
check("main" in in_game, "found no symbols in the release game")
for name in driver:
	entry = compiled["debug"][name]
	command = shlex.split(entry["command"])
	command[command.index("-o") + 1] = str(scratch / "driver.o")
	step(*command, cwd=entry["directory"])
	defined = symbols(scratch / "driver.o")
	check(defined, f"{name} defines nothing")
	check(not defined & in_game, f"the release game contains code of {name}: {sorted(defined & in_game)}")

result = play(game, "snapshot shot.png\nquit\n", scratch / "play", 60)
check(not result.killed and result.code != 0, f"--test-script in the release game: expected an error, got {result.killed or result.code}", result.log)
check("--test-script" in result.log, "the release game does not name the option it rejects", result.log)
check("Boot_Sequence" not in result.log and not result.snapshots, "the release game starts in spite of --test-script", result.log)

if failures:
	sys.exit(f"{failures} failure(s)")
shutil.rmtree(scratch)
print("OK")
