#!/usr/bin/env python3
"""Acceptance test of whole letters in Text Engine text (#94).

Usage: test-text.py lines TEXT_LINES_PROGRAM
       test-text.py screens GAME

lines: "gjpqy", whole and letter by letter, has complete descenders in every font definition and with every drawing function of
the Text Engine (test-text-lines.cpp draws them).
screens (a build with WATERRACE_TESTING) plays the game at 640x480 and checks that:
- the New Pilot screen shows its lines with complete descenders, also in a name that the player types;
- the character screen does so for the name, age, origin and biography of the eight characters;
- the lines of a biography do not overlap: they are as many as in the character's file, with a blank row of pixels between them;
- a biography stays in its panel: no line is cut at its right edge or goes on under the character.

The expected letters are the bitmaps of Pomme's SysFont.h, at the size of the font definition. Each row of pixels has as much ink
as the rows of the bitmaps that it covers. So the position of a line, and the width and the spacing of its letters, are free:
the rows above the baseline give the position and the width, then the ink below the baseline is compared with that of the bitmaps.
The expected texts come from the characters' files. Prints one line per failure. Exits 0 or 1, also on a timeout or a crash.
"""
import math
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

from playscript import copy_game, play

ROOT = Path(__file__).resolve().parent.parent
ROWS, BASELINE = 14, 12  # Pomme::SysFont::rows and ascend. It is a 12-point font
GLYPHS = [[int(row).bit_count() for row in bits.split(",")] for bits in
	re.findall(r"\{\s*\d+, \{([\d, ]+)\} \}", (ROOT / "Pomme/src/Graphics/SysFont.h").read_text())]
# The Text Engine takes 3 samples per pixel in each direction, so whole letters in the sizes of the game have 56% to 100% of the ink
# of the bitmaps there, as the position of the samples goes. The letters of #94 had 0%, 45% at most at 19 points.
COMPLETE = 0.5
FIT = 0.08  # the largest difference above the baseline, of the ink there: 6% at most for the right text

PANEL_RIGHT = 288  # Characters Menu.cp, kDisplay_Right. The character's view starts there
BIOGRAPHY = (30, 256, 288, 366)
NAME, AGE, ORIGIN = (64, 205, 246, 228), (45, 234, 150, 254), (157, 234, 276, 254)
CHARACTER_COLOURS = (250, 173, 0), (3, 104, 255), (43, 148, 255)  # FtDf 134: 13, 13 and 10 points
NEW_PILOT = ("name", (110, 160, 278, 182), 14, (250, 183, 0)), ("difficulty", (110, 190, 278, 212), 13, (255, 255, 255)), (
	"mode", (110, 220, 278, 242), 13, (255, 255, 255))  # FtDf 129

failures = 0


def check(ok, message):
	global failures
	if not ok:
		failures += 1
		print("FAIL:", message, flush=True)
	return ok


def expected(rows, top, scale, pixel):
	"""The ink of the rows of bitmaps in a row of pixels, for a line that starts at top."""
	return sum(ink * max(0, min(pixel + 1, top + (i + 1) * scale) - max(pixel, top + i * scale)) for i, ink in enumerate(rows))


def check_line(profile, text, size, message):
	"""Checks the ink of a line in each row of pixels. Returns the width of a bit of the font in pixels, or None."""
	rows = [sum(row) for row in zip(*(GLYPHS[c - 32] if 32 <= c < 126 else GLYPHS[ord("?") - 32] for c in text))]
	scale = size / 12
	inked = [y for y, ink in enumerate(profile) if ink > 0.05]
	if not check(inked, f"{message}: no text"):
		return None
	first = next(i for i, ink in enumerate(rows) if ink)
	best = None
	for step in range(-12, 13):
		top = inked[0] - first * scale + step / 12
		above = range(int(top) - 2, int(top + BASELINE * scale))  # the rows of pixels that end above the baseline
		ideal = [expected(rows, top, scale, y) for y in above]
		drawn = [profile[y] if 0 <= y < len(profile) else 0 for y in above]
		width = sum(drawn) / sum(ideal)
		error = sum(abs(a - width * b) for a, b in zip(drawn, ideal)) / sum(drawn) if width else 1
		if best is None or error < best[0]:
			best = error, top, width
	error, top, width = best
	if not check(error <= FIT, f"{message}: not the letters of {text.decode('mac_roman')!r}, they differ by {error:.0%}"):
		return None
	# Only the rows of pixels well below the baseline: the ink just above it is much more than that of the descenders.
	start = math.ceil(top + BASELINE * scale + 0.35)
	below = sum(expected(rows, top, scale, y) for y in range(start, start + 4))
	if below:
		part = sum(profile[start:]) / width / below
		check(part >= COMPLETE, f"{message}: {part:.0%} of the descenders of {text.decode('mac_roman')!r}")
	return width


def check_lines(program):
	try:
		result = subprocess.run([program], stdout=subprocess.PIPE, text=True, timeout=120)
	except subprocess.TimeoutExpired:
		sys.exit("test-text-lines: timeout")
	check(result.returncode == 0, f"test-text-lines: exit code {result.returncode}")
	lines = result.stdout.splitlines()
	# 14 fonts, 6 functions, 6 texts
	check(len(lines) == 14 * 6 * 6, f"test-text-lines: {len(lines)} lines")
	for line in lines:
		name, profile = line.split(":")
		font, size, function, text = name.split()
		check_line([float(ink) for ink in profile.split()], text.encode(), int(size), f"FtDf {font}, {size} points, {function}")


def picture(number):
	return Image.open(ROOT / "WaterRace Data/Interface PNG" / f"{number}.png").convert("RGB")


def coverage(shot, artwork, box, colour):
	"""How much of the colour is over the artwork in each pixel: a list of rows, 0 to 1."""
	left, top, right, bottom = box
	rows = []
	for y in range(top, bottom):
		row = []
		for x in range(left, right):
			drawn, behind = shot.getpixel((x, y)), artwork.getpixel((x, y))
			row.append(sum(abs(a - b) for a, b in zip(drawn, behind)) / sum(abs(a - b) for a, b in zip(colour, behind)))
		rows.append(row)
	return rows


def characters():
	"""The name, age, origin and biography lines of each character in English, in the order of the game."""
	found = []
	for path in sorted((ROOT / "WaterRace Data/Characters").iterdir(), key=lambda path: path.name.lower()):
		data = path.read_bytes()
		table = struct.unpack_from(">I", data, 8)[0]
		for i in range(struct.unpack_from(">I", data, table)[0]):
			tag, kind, name, size, at = struct.unpack_from(">4s4s4sII", data, table + 8 + 24 * i)
			if (tag, kind, name) == (b"data", b"chds", b"Engl"):
				# Data_CharacterDescription: Str31 realName, Str255 description, 256 bytes, age, 3 OSType, Str63, Str31 origin
				def string(offset):
					return data[at + offset + 1:at + offset + 1 + data[at + offset]]
				found.append((string(0), b"%d years old" % data[at + 544], string(624), string(32).rstrip(b"\r").split(b"\r")))
	return found


def check_biography(shot, artwork, lines, name):
	ink = coverage(shot, artwork, BIOGRAPHY, CHARACTER_COLOURS[2])
	profile = [sum(row) for row in ink]
	bands, before = [], False
	for y, amount in enumerate(profile):
		if amount > 0.05:
			if not before:
				bands.append([y, y])
			bands[-1][1] = y + 1
		before = amount > 0.05
	if check(len(bands) == len(lines), f"{name}: {len(bands)} separate lines in the biography, its file has {len(lines)}"):
		widths = []
		for i, ((top, bottom), line) in enumerate(zip(bands, lines)):
			message = f"{name}, line {i + 1} of the biography"
			widths.append(check_line([0, 0, *profile[top:bottom], 0, 0, 0], line, 10, message))
			check(not any(row[-1] > 0.05 for row in ink[top:bottom]), f"{message}: cut at the right edge of the panel")
		if None not in widths:
			check(min(widths) > 0.95 * max(widths), f"{name}: a part of a line of the biography is missing")
	box = (PANEL_RIGHT, BIOGRAPHY[1], PANEL_RIGHT + 3, BIOGRAPHY[3])
	check(shot.crop(box).tobytes() == artwork.crop(box).tobytes(), f"{name}: the biography goes on outside its panel")


def check_screens(game):
	cast = characters()
	check(len(cast) == 8, f"{len(cast)} characters")
	# (149, 223) is on no button. The next character comes in, in up to 700 ticks.
	script = ("deadline 800\nrefresh 20\nhold Escape 60\nwait main menu\nclick 102 127\nwait new pilot\nticks 10\n"
		"snapshot new.png\ntype gjpqy\nticks 10\nsnapshot typed.png\nkey Return\nwait character\nmove 149 223\nticks 180\nsnapshot 0.png\n"
		+ "".join(f"key Right\nticks 750\nsnapshot {i}.png\n" for i in range(1, len(cast))) + "quit\n")
	with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp:
		result = play(copy_game(game, Path(tmp) / "game"), script, Path(tmp) / "run", 850)
		names = ["new", "typed", *map(str, range(len(cast)))]
		if not check(result.code == 0 and all(name + ".png" in result.snapshots for name in names),
				f"the game: {result.killed or result.code}, {sorted(result.snapshots)}\n{result.log[-1000:]}"):
			return
		new, typed, *shots = (Image.open(result.snapshots[name + ".png"]).convert("RGB") for name in names)

	artwork = Image.new("RGB", (640, 480))
	artwork.paste(picture(300), (0, 104))
	for shot, texts in (new, (b"My name", b"Medium", b"Free play")), (typed, (b"gjpqy", b"Medium", b"Free play")):
		for (what, box, size, colour), text in zip(NEW_PILOT, texts):
			check_line([sum(row) for row in coverage(shot, artwork, box, colour)], text, size, f"New Pilot, {what}")

	artwork = picture(4000)
	for shot, (name, age, origin, biography) in zip(shots, cast):
		who = name.decode("mac_roman")
		for text, box, colour in zip((name, age, origin), (NAME, AGE, ORIGIN), CHARACTER_COLOURS[:1] + CHARACTER_COLOURS[1:2] * 2):
			check_line([sum(row) for row in coverage(shot, artwork, box, colour)], text, 13, f"{who}, {text.decode('mac_roman')!r}")
		check_biography(shot, artwork, biography, who)


if __name__ == "__main__":  # test-browser.py uses the functions above
	{"lines": check_lines, "screens": check_screens}[sys.argv[1]](Path(sys.argv[2]).resolve())
	if failures:
		sys.exit(f"{failures} failure(s)")
	print("OK")
