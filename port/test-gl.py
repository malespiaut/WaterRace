#!/usr/bin/env python3
"""Acceptance tests of the game on the GL drivers it may meet (#89). In a build with WATERRACE_TESTING.

Usage: test-gl.py CASE GAME     (GAME: test-gl-driver.cpp, the game with its message boxes on stderr)

CASE is one of:
- version: on a driver that reports GL 1.3, or 1.2, the game shows one message box that asks for OpenGL 1.4, and exits with an
  error, by itself. These drivers have the extensions that did for 1.4 before. On GL 1.4 it opens its main menu, with no box;
- error: a GL error in one frame is in the log before the script goes on, and the exit code is not 0. Without it, the same script
  ends with 0;
- preview: in a 1280x960 window, the main menu and the character screen are the interface pictures, enlarged, up to the edges of
  the window and all around the 3D character;
- multisample: the window has several samples per pixel if the driver can, and the game runs on a driver that can't.
The expected pictures are the artwork, enlarged by Pillow. Mesa's variables choose the driver: MESA_GL_VERSION_OVERRIDE, and
GALLIUM_DRIVER (llvmpipe has 4 samples per pixel, softpipe has none).
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageStat

from playscript import copy_game, play

LEAH = (288, 50, 640, 480)  # kLeahPosH, kLeahPosV; the character's context is the same
MENU_SCRIPT = "refresh 20\nhold Escape 60\nwait main menu\nticks 10\nsnapshot menu.png\nquit\n"
ERROR_SCRIPT = "refresh 20\nticks 120\nstate later.json\nquit\n"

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


def start(name, script, **variables):
	return pool.submit(play, copy_game(game, scratch / name / "game"), script, scratch / name / "run", **variables)


def ended(result, message):
	return check(not result.killed and result.code == 0, f"{message}: expected exit code 0, got {result.killed or result.code}", result.log)


def picture(number):
	return Image.open(game.parent / "WaterRace Data/Interface PNG" / f"{number}.png").convert("RGB")


def highest(difference):
	"""The highest of the three channels, per pixel."""
	red, green, blue = difference.split()
	return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def lit(shot, artwork):
	"""How much of the 3D area is not the artwork behind it."""
	histogram = highest(ImageChops.difference(shot, artwork)).crop([value * shot.width // 640 for value in LEAH]).histogram()
	return sum(histogram[16:]) / sum(histogram)


def test_version():
	runs = {version: start(version, MENU_SCRIPT, MESA_GL_VERSION_OVERRIDE=version) for version in ("1.2", "1.3", "1.4")}
	for version, run in runs.items():
		result, message = run.result(), f"GL {version}"
		boxes = re.findall(r"^Message box: .*", result.log, re.MULTILINE)
		check(f"GL_VERSION {version} " in result.log or version != "1.4", f"{message}: the driver does not report it", result.log)
		if version == "1.4":
			ended(result, message)
			check("menu.png" in result.snapshots, f"{message}: no main menu", result.log)
			check(not boxes, f"{message}: {boxes}")
			continue
		check(not result.killed and result.code != 0 and "deadline passed" not in result.log and not result.snapshots,
			f"{message}: the game does not end by itself with an error: {result.killed or result.code}", result.log)
		check(len(boxes) == 1 and "OpenGL 1.4" in boxes[0], f"{message}: expected one message box about OpenGL 1.4, got {boxes}")


def test_error():
	clean, raised = start("clean", ERROR_SCRIPT), start("raised", ERROR_SCRIPT, TEST_GL_ERROR="1")
	ended(clean.result(), "without a GL error")
	check("later.json" in clean.result().state, "without a GL error: the script stopped", clean.result().log)
	result = raised.result()
	_, found, after = result.log.partition("GL error raised\n")
	if not check(found, "the driver raised no GL error", result.log):
		return
	check(not result.killed and result.code != 0, f"a GL error in a frame: expected an error, got {result.killed or result.code}", result.log)
	report = after.partition("Test script: state later.json\n")[0]
	check(re.search(r"0x0?500\b|INVALID_ENUM|GL error", report, re.IGNORECASE), "a GL error in a frame is not in the log", after)


def preview_script(scale):
	"""The same steps in both windows: the clock is virtual, so the 3D characters are the same."""
	def at(x, y):
		return f"{x * scale} {y * scale}"
	return (f"window {at(640, 480)}\nrefresh 20\nhold Escape 60\nwait main menu\nmove {at(300, 20)}\nticks 60\nsnapshot menu.png\n"
		f"click {at(102, 127)}\nwait new pilot\ntype test\nkey Return\nwait character\nmove {at(149, 223)}\nticks 180\n"
		f"snapshot character.png\nkey Escape\nwait main menu\nclick {at(79, 418)}\n")


def test_preview():
	small, large = [start(f"preview-{scale}", preview_script(scale)) for scale in (1, 2)]
	if not all([ended(small.result(), "640x480"), ended(large.result(), "1280x960")]):
		return
	for name, number in (("menu", 200), ("character", 4000)):
		if not check(all(name + ".png" in run.result().snapshots for run in (small, large)), f"{name}: no picture"):
			continue
		reference, shot = (Image.open(run.result().snapshots[name + ".png"]).convert("RGB") for run in (small, large))
		if not check(shot.size == (1280, 960), f"{name}: the picture is {shot.size}"):
			continue
		artwork = picture(number)
		# test-screens.py checks the small picture. What it has over the artwork, plus 2 pixels around: the character, buttons, text
		drawn = highest(ImageChops.difference(reference, artwork)).point([0] * 3 + [255] * 253).filter(ImageFilter.MaxFilter(5))
		covered = ImageStat.Stat(drawn.crop(LEAH)).mean[0] / 255
		check(0.02 < covered < 0.5, f"{name}: the character and its edges cover {covered:.0%} of its area")
		artwork = artwork.resize(shot.size, Image.BILINEAR)  # as the interface is, at 1280x720 too (test-screens.py)
		check(lit(shot, artwork) > 0.02, f"{name}: no character in the large picture")
		difference = highest(ImageChops.difference(shot, artwork))
		difference.paste(0, (0, 0), drawn.resize(shot.size, Image.NEAREST))
		# The first column and row of the 3D area may repeat its own edge pixels instead of mixing them with their neighbours.
		left, top = LEAH[0] * 2, LEAH[1] * 2
		for box in ((left, top, left + 1, 960), (left, top, 1280, top + 1)):
			line = difference.crop(box)
			check(line.getextrema()[1] <= 48 and ImageStat.Stat(line).mean[0] <= 4,
				f"{name}: a seam in {box}, {ImageStat.Stat(line).mean[0]:.1f} on average, up to {line.getextrema()[1]}")
			difference.paste(0, box)
		for where, box in (("in the area around the character", (left, top, 1280, 960)), ("in the window", (0, 0, 1280, 960))):
			part = difference.crop(box)
			wrong = part.point([0] * 5 + [255] * 251)
			check(wrong.getbbox() is None, f"{name}: {sum(wrong.histogram()[1:])} pixels {where} are not the interface picture, "
				f"by up to {part.getextrema()[1]}, in {wrong.getbbox()}")
			difference.paste(0, box)


def test_multisample():
	runs = {driver: start(driver, MENU_SCRIPT, GALLIUM_DRIVER=driver) for driver in ("llvmpipe", "softpipe")}
	for driver, run in runs.items():
		result = run.result()
		found = re.search(r"^Window samples: (\d+)$", result.log, re.MULTILINE)
		check(driver in result.log, f"{driver}: Mesa does not have this driver", result.log)
		if not all([ended(result, driver), check(found, f"{driver}: no frame", result.log), check("menu.png" in result.snapshots, f"{driver}: no main menu")]):
			continue
		check(lit(Image.open(result.snapshots["menu.png"]).convert("RGB"), picture(200)) > 0.02, f"{driver}: Leah is not in the main menu")
		check((int(found[1]) >= 2) == (driver == "llvmpipe"), f"{driver}: {found[1]} samples per pixel")


case, game = sys.argv[1], Path(sys.argv[2]).resolve()
with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp, ThreadPoolExecutor(3) as pool:
	scratch = Path(tmp)
	{"version": test_version, "error": test_error, "preview": test_preview, "multisample": test_multisample}[case]()

if failures:
	sys.exit(f"{failures} failure(s)")
print("OK")
