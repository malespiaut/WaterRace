#!/usr/bin/env python3
"""Acceptance test of the ship and location previews (#74).

Usage: test-previews.py PROGRAM SOURCE_DIR     (PROGRAM: test-previews.cpp, the game's preload without a window)

- tools/convert_previews.py DATA_DIR OUT_DIR writes OUT_DIR/<path of the MetaFile in DATA_DIR>/Enbl.png and Dsbl.png for every
  ship and location. It can run again on the same folder, and gives the pictures of "WaterRace Data/Previews";
- after the preload, each ship and location has two previews that DrawPicture can draw, not raw PICT data. They have the size of
  the frame of the original PICT, and its picture: the expected one is what Pomme decodes, not tools/pict2png.py, which the
  conversion uses;
- the preload draws from the PNG: with another picture in a PNG file, the preview changes;
- add-ons without PNG files, or with only one that can be read, are loaded. A missing preview is replaced by a neutral picture,
  the same for each ship and each location, that is not a preview of the game, and the log has a line with the word "preview"
  and the name of the add-on. One of them has the name of a ship of the game: it must not get the preview of that ship;
- once tools/convert_previews.py has converted the add-ons, they have their own previews, and the log has no such line.
The add-ons are copies of the game's files with another ID and without the tag that marks the official files.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the program. Needs Pillow, like the tools.
"""
import collections
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

from playscript import copy_game

PREVIEWS = ("Enbl", "Dsbl")
ID_POSITION = {b"mega": 1032, b"terr": 64}  # of the ID in the data of the tag (MetaFile_Read_*NameID_ByIndex)
# Name in "Add ons" -> the file it is a copy of, its ID, its kind
ADD_ONS = {
	"Air Boat": ("Ships/Speed Boat", b"AdS1", "ship"),
	"My Boat": ("Ships/Cow Boat", b"AdS2", "ship"),
	"My Bay": ("Locations/Arctic", b"AdL1", "location"),
	"My Lake": ("Locations/Scotland", b"AdL2", "location"),
}
TOLERANCE = 8  # 5 bits per channel: two decoders may round the other 3 differently

Preview = collections.namedtuple("Preview", "kind size state pixels original")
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


def run(*command, cwd=None):
	"""Returns the exit code, or the reason why there is none, then stdout and stderr."""
	try:
		result = subprocess.run([str(arg) for arg in command], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
	except subprocess.TimeoutExpired:
		return "timeout", "", ""
	return result.returncode, result.stdout.decode(errors="replace"), result.stderr.decode(errors="replace")


def tags(blob):
	"""(position of the entry, tag, subtag, ID, size, position of the data) of each tag of a MetaFile."""
	table = struct.unpack_from(">i", blob, 8)[0]
	for i in range(struct.unpack_from(">I", blob, table)[0]):
		entry = table + 4 + 24 * i
		yield (entry, *struct.unpack_from(">4s4s4sii", blob, entry + 4))


def originals(data):
	"""The preview PICTs of every ship and location: (path of the MetaFile, preview) -> size of the PICT's frame."""
	frames = {}
	for path in sorted(data.rglob("*")):
		if not path.is_file() or path.read_bytes()[:2] != b"\x01\x04":
			continue
		blob = path.read_bytes()
		found = {(sub, name): position for _, tag, sub, name, _, position in tags(blob) if tag == b"data"}
		if any(sub in (b"shds", b"trds") for sub, _ in found):
			for preview in PREVIEWS:
				top, left, bottom, right = struct.unpack_from(">4h", blob, found[b"imag", preview.encode()] + 2)
				frames[path.relative_to(data).as_posix(), preview] = right - left, bottom - top
	return frames


def write_add_on(original, path, new_id):
	blob = bytearray(original.read_bytes())
	for entry, tag, sub, _, _, position in list(tags(blob)):
		if tag in ID_POSITION:
			blob[entry + 12:entry + 16] = new_id
			blob[position + ID_POSITION[tag]:position + ID_POSITION[tag] + 4] = new_id
		elif sub == b"vers":  # Preload_Folder: only the official files have it
			blob[entry + 8:entry + 12] = b"none"
	path.write_bytes(blob)


def install(name, add_ons=False):
	"""A copy of the program, its data and its converted previews, which the test can change. Returns the data folder."""
	data = copy_game(program, scratch / name).parent / "WaterRace Data"
	previews = data / "Previews"
	if previews.is_symlink():
		previews.unlink()
		shutil.copytree(source / "WaterRace Data/Previews", previews)
	if add_ons:
		(data / "Add ons").mkdir()
		for add_on, (original, new_id, _) in ADD_ONS.items():
			write_add_on(source / "WaterRace Data" / original, data / "Add ons" / add_on, new_id)
	return data


def preload(data):
	"""Runs the preload. Returns {(set, file, preview): Preview}, and the log."""
	name, out = data.parent.name, data.parent / "out"
	out.mkdir()
	code, output, log = run(data.parent / program.name, out, cwd=data.parent)
	if not check(code == 0 and output.endswith("done\n"), f"{name}: the preload does not end well (exit code {code})", output + log):
		return {}, log
	check("Sanitizer" not in log and "runtime error:" not in log and "occured" not in log, f"{name}: errors in the log", log)
	found = {}
	for line in output.splitlines()[:-1]:
		if not line.startswith("preview\t"):
			continue
		_, group, kind, file, preview, width, height, state = line.split("\t")
		pixels, original = (path.read_bytes() if path.exists() else None
			for path in (out / f"{group}-{file}-{preview}.rgb", out / f"{group}-{file}-{preview}.pict.rgb"))
		found[group, file, preview] = Preview(kind, (int(width), int(height)), state, pixels, original)
		check(state == "drawn", f"{name}: {group} {kind} {file}, {preview}: {state}")
	return found, log


def alike(a, b):
	return a is not None and b is not None and len(a) == len(b) and all(abs(x - y) <= TOLERANCE for x, y in zip(a, b))


def preview_lines(log):
	return [line for line in log.splitlines() if "preview" in line.lower()]


def check_script(frames):
	"""The conversion, twice, against the pictures in the repository."""
	script, out = source / "tools/convert_previews.py", scratch / "converted"
	if not check(script.exists(), "there is no tools/convert_previews.py"):
		return
	results = []
	for _ in range(2):
		code, output, log = run(sys.executable, script, source / "WaterRace Data", out)
		check(code == 0, f"convert_previews.py: exit code {code}", output + log)
		results.append({path.relative_to(out).as_posix(): path.read_bytes() for path in out.rglob("*.png")})
	check(results[0] == results[1], "convert_previews.py: the second run gives other files")
	expected = {f"{file}/{preview}.png" for file, preview in frames}
	committed = source / "WaterRace Data/Previews"
	check(set(results[1]) == expected, f"convert_previews.py: files missing or not expected: {sorted(set(results[1]) ^ expected)}")
	names = {path.relative_to(committed).as_posix() for path in committed.rglob("*.png")}
	check(names == expected, f"WaterRace Data/Previews: files missing or not expected: {sorted(names ^ expected)}")
	for name in sorted(names & set(results[1])):
		with Image.open(committed / name) as a, Image.open(out / name) as b:
			check(a.size == b.size == frames[tuple(name[:-4].rsplit("/", 1))], f"{name}: {a.size}, converted again {b.size}")
			check(a.convert("RGBA").tobytes() == b.convert("RGBA").tobytes(), f"{name} is not what convert_previews.py writes")


def check_game(found, frames, name):
	"""The previews of the game's own ships and locations."""
	expected = {(("special" if file.startswith("Core/") else "core"), file.split("/")[-1], preview): (file, size)
		for (file, preview), size in frames.items()}
	got = {key for key in found if key[0] != "addon"}
	check(got == set(expected), f"{name}: previews missing or not expected: {sorted(got ^ set(expected))}")
	for key in sorted(got & set(expected)):
		file, size = expected[key]
		check(found[key].kind == ("ship" if file in ("Core/G-Boat",) or file.startswith("Ships/") else "location"), f"{name}: {file} is a {found[key].kind}")
		if found[key].state == "drawn":
			check(found[key].size == size, f"{name}: {file}, {key[2]}: {found[key].size}, the PICT is {size}")
			check(alike(found[key].pixels, found[key].original), f"{name}: {file}, {key[2]}: not the picture of the PICT")


def check_neutral(found, log, name, missing):
	"""missing: the add-ons and the preview that has no PNG file."""
	kinds = collections.defaultdict(set)
	pictures = [preview.original for key, preview in found.items() if len(set(zip(*[iter(preview.original or b"")] * 3))) > 1]
	for add_on, preview in missing:
		entry = found.get(("addon", add_on, preview))
		if not check(entry, f"{name}: the add-on {add_on} has no {preview}: it is not loaded", log) or entry.state != "drawn":
			continue
		kinds[entry.kind, preview].add(entry.pixels)
		check(entry.kind == ADD_ONS[add_on][2], f"{name}: {add_on} is a {entry.kind}")
		check(entry.size == (97, 74), f"{name}: {add_on}, {preview}: {entry.size}, the frame of the Browser is 97x74")
		check(not any(alike(entry.pixels, picture) for picture in pictures), f"{name}: {add_on}, {preview}: a preview of the game, not a neutral one")
	for (kind, preview), different in kinds.items():
		check(len(different) == 1, f"{name}: the neutral {preview} is not the same for each {kind}")
	for add_on in {add_on for add_on, _ in missing}:
		check(any(add_on in line for line in preview_lines(log)), f"{name}: no line about the preview of {add_on} in the log", log)


def main():
	frames = originals(source / "WaterRace Data")
	check(len(frames) == 38, f"expected 19 ships and locations, two previews each, found {len(frames)} previews")
	check_script(frames)

	found, log = preload(install("game"))
	check_game(found, frames, "game")
	check(not preview_lines(log), "game: lines about previews in the log", log)

	data = install("add-ons", add_ons=True)
	found, log = preload(data)
	check_game(found, frames, "add-ons")
	check_neutral(found, log, "add-ons", [(add_on, preview) for add_on in ADD_ONS for preview in PREVIEWS])

	converted = install("converted-add-ons", add_ons=True)
	folder = scratch / "only add-ons"
	shutil.copytree(converted / "Add ons", folder / "Add ons")
	script = source / "tools/convert_previews.py"
	code, output, log = run(sys.executable, script, folder, converted / "Previews")
	if not check(code == 0, f"convert_previews.py on add-ons: exit code {code}", output + log):
		return
	red = Image.new("RGB", (97, 74), (255, 0, 0))
	red.save(converted / "Previews/Ships/Hydroplane/Enbl.png")
	found, log = preload(converted)
	check(not preview_lines(log), "converted add-ons: lines about previews in the log", log)
	for add_on in ADD_ONS:
		for preview in PREVIEWS:
			entry = found.get(("addon", add_on, preview))
			if check(entry, f"converted add-ons: {add_on} has no {preview}"):
				check(alike(entry.pixels, entry.original), f"converted add-ons: {add_on}, {preview}: not the picture of the PICT")
	entry = found.get(("core", "Hydroplane", "Enbl"))
	check(entry and entry.pixels == red.tobytes(), "the preview of Hydroplane does not come from its PNG file")

	# One file missing, one cut short: the PNG data starts after the 33 bytes of the signature and header
	broken = install("broken-add-ons", add_ons=True)
	shutil.rmtree(broken / "Previews")
	shutil.copytree(converted / "Previews", broken / "Previews")
	(broken / "Previews/Add ons/My Boat/Dsbl.png").unlink()
	cut = broken / "Previews/Add ons/Air Boat/Dsbl.png"
	cut.write_bytes(cut.read_bytes()[:40])
	found, log = preload(broken)
	check_neutral(found, log, "broken add-ons", [("My Boat", "Dsbl"), ("Air Boat", "Dsbl")])


program, source = (Path(arg).resolve() for arg in sys.argv[1:])
with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp:
	scratch = Path(tmp)
	main()

if failures:
	sys.exit(f"{failures} failure(s)")
print("OK")
