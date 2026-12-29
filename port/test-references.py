#!/usr/bin/env python3
"""Acceptance test of the reference images of the screens (#91). In a build with WATERRACE_TESTING.

Usage: test-references.py SOURCE_DIR FAULT_GAME FAULT_FLYTHROUGH     (the games: test-gl-fault.cpp)
       test-references.py --browser SOURCE_DIR FAULT_GAME            (the references of test-browser.py, #75)
       test-references.py --race SOURCE_DIR FAULT_GAME               (the references of test-race.py, #76)

test-screens.py compares what the game draws with port/references/*.png. This test runs it with games that draw a wrong picture
on purpose, and reads what it says. What it relies on:
- the name of a reference starts with its screen: one of SCREENS;
- for each picture that does not match its reference, test-screens.py prints a line "FAIL: reference NAME.png", and more text
  after it if it wants. It goes on to the other references, and exits with 1;
- test-screens.py --save DIR GAME FLYTHROUGH_GAME does the same, and also writes each picture that it compares to DIR/NAME.png, in
  the form of the references, whether it matches or not. So "--save port/references" updates the references.
Checks that:
- there are references of each screen, small ones, and PORTING.md says how to run the tests and update the references;
- every reference matches the game, on llvmpipe with multisampling, and on softpipe, without, which filters textures and draws
  edges with other code: more different than two versions of Mesa;
- no reference matches with red and blue swapped, or with the picture moved by 5%;
- a reference does not match when one texture is missing, or when the 3D models alone move by 5%, if that changes the picture. For
  each reference there is such a texture. A reference whose picture did not change still matches.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash. Needs Pillow, like the tools.
"""
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops

SCREENS = {"logo": 1, "intro": 2, "menu": 1, "new-pilot": 1, "character": 2, "flight": 3}  # how many references at least
TEXTURES = [f"texture {n}" for n in range(4)]
VISIBLE = 0.02  # a fault that changes this part of the picture must be found

part = sys.argv[1][2:] if sys.argv[1].startswith("--") else ""  # "browser", "race", or "" for the rest
source, *games = (Path(arg).resolve() for arg in sys.argv[1 + bool(part):])
script = f"test-{part or 'screens'}.py"
if part:
	SCREENS = {part: {"browser": 4, "race": 2}[part]}
	# No picture of the Browser has a visible fourth one. In the race, the first is the ground under the sea, which hides it
	TEXTURES = TEXTURES[:3] if part == "browser" else ["texture 1", "texture 2", "texture 4"]
references = source / "port/references"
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


def run(name, save=True, **variables):
	"""Runs the script. Returns the exit code, the references that did not match and the output."""
	command = [sys.executable, str(source / "port" / script), "--narrow",
		*(["--save", str(scratch / name)] if save else []), *map(str, games)]
	(scratch / name).mkdir()
	env = {key: value for key, value in os.environ.items() if key not in ("TEST_GL_FAULT", "GALLIUM_DRIVER")}
	try:
		result = subprocess.run(command, env={**env, **variables}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
			stderr=subprocess.STDOUT, text=True, errors="replace", timeout=1000)
	except subprocess.TimeoutExpired:
		return None, set(), "out of time"
	return result.returncode, set(re.findall(r"^FAIL: reference (\S+\.png)\b", result.stdout, re.MULTILINE)), result.stdout


def changed(a, b):
	"""How much of the picture is not the same, to the eye, and if anything is."""
	red, green, blue = ImageChops.difference(Image.open(a).convert("RGB"), Image.open(b).convert("RGB")).split()
	histogram = ImageChops.lighter(ImageChops.lighter(red, green), blue).histogram()
	return sum(histogram[33:]) / sum(histogram), sum(histogram[1:]) > 0


def check_files():
	names = {path.name for path in references.glob("*.png") if (path.name.split("-")[0] if path.name.startswith(("browser-", "race-")) else "") == part}
	for screen, least in SCREENS.items():
		found = [name for name in names if name.startswith(screen)]
		check(len(found) >= least, f"port/references: {len(found)} reference(s) of the screen {screen}, expected at least {least}")
	for name in sorted(names):
		check(name.startswith(tuple(SCREENS)), f"{name}: of no screen")
		with Image.open(references / name) as image:
			check(image.width >= 160 and image.height >= 90, f"{name}: too small to show anything, {image.size}")
	size = sum((references / name).stat().st_size for name in names)
	check(size <= 2_000_000, f"port/references: {size} bytes is too much for the repository")
	guide = (source / "PORTING.md").read_text()
	for text in ("ctest --preset debug -R screens", "--save port/references"):
		check(text in guide, f'PORTING.md does not say how to run and update the screen tests: no "{text}"')
	return names


def check_good(name, result, names):
	"""The pictures of a game without a fault."""
	code, wrong, output = result
	check(code == 0 and not wrong, f"{name}: the game without a fault does not pass, exit code {code}", output)
	saved = {path.name for path in (scratch / name).glob("*.png")}
	return check(saved == names, f"{name}: --save wrote {sorted(saved)}, expected {sorted(names)}", output)


def check_fault(fault, result, names):
	"""Returns the references whose picture the fault changes visibly."""
	code, wrong, output = result
	check(code == 1, f"{fault}: {script} gives {code}, expected 1", output)
	if fault in ("swap", "move"):
		check(wrong == names, f"{fault}: these references still match: {sorted(names - wrong)}", output)
		return set()
	visible = set()
	for name in sorted(names):
		picture = scratch / fault / name
		if not check(picture.exists(), f"{fault}: --save did not write {name}", output):
			continue
		share, any_change = changed(scratch / "good" / name, picture)
		if share >= VISIBLE:
			visible.add(name)
			check(name in wrong, f"{fault}: {name} still matches, with {share:.0%} of the picture changed")
		check(any_change or name not in wrong, f"{fault}: {name} does not match, but its picture is the right one")
	return visible


names = check_files()
if not names:
	sys.exit(f"{failures} failure(s)")
# Two at a time: each one plays several games.
with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp, ThreadPoolExecutor(2) as pool:
	scratch = Path(tmp)
	softpipe = pool.submit(run, "softpipe", GALLIUM_DRIVER="softpipe")
	good = pool.submit(run, "good")
	# swap and move without --save, which CTest does not use for test-screens.py either
	faults = {fault: pool.submit(run, fault, fault not in ("swap", "move"), TEST_GL_FAULT=fault)
		for fault in ("swap", "move", "move-3d", *TEXTURES)}
	if check_good("good", good.result(), names):
		visible = {fault: check_fault(fault, result.result(), names) for fault, result in faults.items()}
		missed = names.difference(*(visible[fault] for fault in TEXTURES))
		check(not missed, f"no missing texture changes {sorted(missed)}: choose another picture for the reference")
		check(visible["move-3d"], "move-3d changes no picture")
	else:
		pool.shutdown(wait=False, cancel_futures=True)
	if not softpipe.cancelled():
		check_good("softpipe", softpipe.result(), names)

if failures:
	sys.exit(f"{failures} failure(s)")
print("OK")
