#!/usr/bin/env python3
"""Acceptance test of the Browser, from the character screen to the Practice button (#75). In a build with WATERRACE_TESTING.

Usage: test-browser.py [--save DIR] [--narrow] GAME [PRACTICE_GAME]     (PRACTICE_GAME: test-browser.cpp, no race)

--save writes the pictures that have a reference image to DIR, as test-screens.py does. --narrow plays only the script of those
pictures: test-references.py --browser runs it nine times.

Plays scripts (see playscript.py) that go main menu, New Pilot, name, character, OK, and checks that:
- in a 640x480 and in a 1280x720 window, the Report, Locations and Ships pages are their artwork with the tabs, the previews
  of the MetaFiles in the order of the game, and the frame of the chosen entry. A preview or a button under the mouse is the one
  that a click takes, also if the mouse came there just before the click;
- the text at the right of the Locations and Ships pages is that of the entry under the mouse, and goes away with the mouse;
- Preview shows a flight over the location, and the ship: it turns in its 3D view, a quarter each second. A click ends both;
- Back goes to the main menu, and Quit ends the game with 0;
- in a tournament, entries that cost too many points have their grey preview, say so, and a click does not choose them;
- a preview PNG of another size is scaled into its frame, and covers no neighbour;
- the same script gives the same opponents twice, in the pilot's file: all the characters, shuffled;
- Practice, and only on the Ships page, enters Game.cp with kGameMode_Practice, the pilot's character and the chosen ship;
- the pictures match port/references/browser-*.png.
The expected pictures are decoded with tools/pict2png.py, and the expected texts are those of the MetaFiles, drawn with the
bitmaps of Pomme's font as in test-text.py. The positions come from the resource Btns 150 and from Browser.cp.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import argparse
import importlib
import shutil
import struct
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageChops, ImageStat

from playscript import copy_game, play

screens, text = importlib.import_module("test-screens"), importlib.import_module("test-text")
import pict2png  # test-screens.py adds its folder to the path

check, picture = screens.check, screens.picture
DATA = Path(__file__).resolve().parent.parent / "WaterRace Data"

OK, BACK, REPORT, LOCATIONS, SHIPS, PREVIEW, PRACTICE = range(7)  # the buttons, in the order of Btns 150
BUTTONS = [struct.unpack_from(">8h", pict2png.resource(pict2png.read_fork(DATA / "Interface.rsrc"), b"Btns", 150), 2 + 16 * i)
	for i in range(7)]  # hot zone (top, left, bottom, right), position (v, h), pictures (over, down)
TABS, NO_PREVIEW, NO_PRACTICE, FRAME, CHOSEN_FRAME, VIEW_FRAME = 2030, 2042, 2045, 2050, 2051, 2060
AWAY = 20, 20
VIEW = (79, 164, 393, 344)  # of the 3D previews and a pixel around them, in the picture VIEW_FRAME at (78, 132)
STATUS, JOKERS, TITLE = (424, 98, 516, 119), (541, 98, 565, 119), (436, 128, 568, 148)
PANEL, PANEL_NAME, PANEL_TEXT = (430, 175, 598, 360), (430, 182, 598, 203), (430, 203, 598, 360)
FACE, BIOGRAPHY = (78, 132), (166, 130, 402, 228)
HEADINGS = ((78, 228, 198, 250), b"Race location"), ((198, 228, 298, 250), b"Rank")
ORANGE, BLUE, WHITE = (250, 173, 0), (43, 148, 255), (255, 255, 255)  # FtDf 133: 14, 10 and 14 points

LOCATION, SHIP = 4, 2  # what the script chooses
MEDIUM = 1  # the difficulty of a new pilot
POINTS = 1000  # PlayMode_GetDefaultBonus: 2000 - 500 * 2 in a tournament, and one joker
TURN = (0, 60, 120, 240)  # ticks: InfinityPlayer_SetModelMatrix gets pi / 2 each second

REFERENCES = {"report": "browser-report", "location-1": "browser-locations", "ship-6": "browser-ships", "turn-60": "browser-turning-ship"}


def meta(path):
	"""The tags of a MetaFile: (tag, subtag, name) -> data."""
	data, found = path.read_bytes(), {}
	table = struct.unpack_from(">I", data, 8)[0]
	for i in range(struct.unpack_from(">I", data, table)[0]):
		tag, kind, name, size, at = struct.unpack_from(">4s4s4sII", data, table + 8 + 24 * i)
		found[(tag, kind, name) if tag == b"data" else tag] = data[at:at + size]
	return found


def pascal(data, offset):
	return data[offset + 1:offset + 1 + data[offset]]


def entries(folder, subtag, points):
	"""The ships or locations in the order of the Browser: PlayMode_SortDataSet, by points. points: offset in the description."""
	found = []
	for path in sorted((DATA / folder).iterdir(), key=lambda path: path.name.lower()):
		tags = meta(path)
		description = tags[b"data", subtag, b"Engl"]
		found.append(SimpleNamespace(name=pascal(description, 0), text=pascal(description, 32), path=f"{folder}/{path.name}",
			points=struct.unpack_from(">3i", description, points)[MEDIUM], id=tags[b"mega"][1032:1036] if b"mega" in tags else b"",
			**{name: pict2png.decode(tags[b"data", b"imag", name.encode()]).convert("RGB") for name in ("Enbl", "Dsbl")}))
	return sorted(found, key=lambda entry: entry.points)


def characters():
	"""The characters in the order of the game."""
	return [SimpleNamespace(id=tags[b"mega"][1032:1036], name=pascal(tags[b"data", b"chds", b"Engl"], 0), text=pascal(tags[b"data", b"chds", b"Engl"], 32),
			Enbl=pict2png.decode(tags[b"data", b"imag", b"Enbl"]).convert("RGB"))
		for tags in map(meta, sorted((DATA / "Characters").iterdir(), key=lambda path: path.name.lower()))]


def place(i):
	"""The corner of the frame of an entry: kLocation_X, kLocation_Y and their spaces."""
	return 78 + 108 * (i % 3), 134 + 82 * (i // 3)


# --- Scripts. The game draws 20 frames per second: enough here

def to(size, x, y):
	return f"move {screens.on_window(size, x, y)}\nticks 10\n"


def click(size, x, y):
	return to(size, x, y) + f"click {screens.on_window(size, x, y)}\nticks 6\n"


def button(size, number):
	top, left, bottom, right = BUTTONS[number][:4]
	return click(size, (left + right) // 2, (top + bottom) // 2)


def entry(i):
	x, y = place(i)
	return x + 50, y + 39


def start(size, mode="", character=""):
	return (screens.window(size) + f"refresh 20\nhold Escape 60\nwait main menu\nclick {screens.on_window(size, 102, 127)}\nwait new pilot\n"
		+ f"type test\n{mode}key Return\nwait character\n{character}key Return\nwait browser\n" + to(size, *AWAY))


def leave(size):
	return (button(size, BACK) + to(size, 300, 20) + "wait main menu\nticks 30\nsnapshot menu.png\n"
		+ f"click {screens.on_window(size, 79, 418)}\n")


def main_script(size):
	def shot(name):
		return f"snapshot {name}.png\n"

	def page(tab, name, count, chosen):
		return (button(size, tab) + to(size, *AWAY) + shot(name)
			+ "".join(to(size, *entry(i)) + shot(f"{name[:-1]}-{i}") for i in range(count))
			+ to(size, *AWAY) + shot(f"{name}-away") + click(size, *entry(chosen)) + to(size, *AWAY) + shot(f"{name}-chosen"))

	x, y = (BUTTONS[SHIPS][1] + BUTTONS[SHIPS][3]) // 2, (BUTTONS[SHIPS][0] + BUTTONS[SHIPS][2]) // 2
	turning = "".join(f"ticks {time - before}\n" + shot(f"turn-{time}") for before, time in zip((0, *TURN), TURN))
	# The character comes in, in up to 700 ticks
	return (start(size, character="key Right\nticks 750\n") + shot("report")
		+ page(LOCATIONS, "locations", len(locations), LOCATION)
		+ button(size, PREVIEW) + to(size, *AWAY) + "ticks 60\n" + shot("flight-0") + "ticks 60\n" + shot("flight-1")
		+ click(size, *AWAY) + "ticks 20\n" + shot("locations-back")
		# From a location to a tab, and a click at once, before the game had the time to see the mouse there
		+ to(size, *entry(0)) + f"click {screens.on_window(size, x, y)}\nticks 6\n" + to(size, *AWAY) + shot("quick")
		+ button(size, LOCATIONS) + to(size, *AWAY) + shot("locations-again")
		+ page(SHIPS, "ships", len(ships), SHIP)
		+ to(size, (BUTTONS[PRACTICE][1] + BUTTONS[PRACTICE][3]) // 2, (BUTTONS[PRACTICE][0] + BUTTONS[PRACTICE][2]) // 2) + shot("over")
		+ button(size, PREVIEW) + to(size, *AWAY) + "ticks 6\n" + turning
		+ click(size, *AWAY) + "ticks 20\n" + shot("ships-back")
		+ leave(size))


def tournament_script(size, locked_location, locked_ship):
	"""Three clicks on the arrow of the game mode: Time race, Duel, Tournament."""
	script = start(size, mode=click(size, 267, 232) * 3) + "snapshot report.png\n"
	for tab, name, locked in ((LOCATIONS, "location", locked_location), (SHIPS, "ship", locked_ship)):
		script += (button(size, tab) + to(size, *AWAY) + f"snapshot {name}s.png\n" + to(size, *entry(locked)) + f"snapshot {name}-locked.png\n"
			+ click(size, *entry(locked)) + to(size, *AWAY) + f"snapshot {name}s-after.png\n")
	return script + leave(size)


def practice_script(size):
	return (start(size) + button(size, LOCATIONS) + button(size, PRACTICE) + "state nothing.json\n" + button(size, SHIPS)
		+ click(size, *entry(SHIP)) + button(size, PRACTICE) + to(size, *AWAY) + "wait browser\nstate browser.json\n" + leave(size))


def frames_script(size):
	return (start(size) + button(size, LOCATIONS) + to(size, *AWAY) + "snapshot locations.png\n"
		+ button(size, SHIPS) + to(size, *AWAY) + "snapshot ships.png\n" + leave(size))


# --- Expected pictures and texts

def page(tab, list=(), chosen=None, preview=True, practice=False, points=None):
	"""The artwork of a page, without its texts."""
	shown = picture(2000)
	for number, wanted, enabled in ((tab, TABS + tab - REPORT, False), (PREVIEW, NO_PREVIEW, preview), (PRACTICE, NO_PRACTICE, practice)):
		if not enabled:
			shown.paste(picture(wanted), BUTTONS[number][5:3:-1])
	for i, item in enumerate(list):
		x, y = place(i)
		shown.paste(picture(CHOSEN_FRAME if i == chosen else FRAME), (x, y))
		shown.paste(item.Enbl if points is None or item.points <= points else item.Dsbl, (x + 2, y + 2))
	return shown


def check_page(shot, expected, texts, message):
	"""texts: the boxes that may have text, or a 3D view. test-text.py checks it."""
	shot = screens.interface(shot, message)
	expected = expected.resize(shot.size, Image.BILINEAR)
	for box in (STATUS, JOKERS, TITLE, *texts):
		box = screens.scaled(box, shot)
		expected.paste(shot.crop(box), box[:2])
	screens.check_artwork(shot, expected, None, message)


def check_line(shot, artwork, box, colour, line, size, message):
	text.check_line([sum(row) for row in text.coverage(shot, artwork, box, colour)], line, size, f"{message}: {line.decode('mac_roman')!r}")


def check_text(shot, artwork, box, colour, lines, message):
	"""Lines of 10 points, each with blank pixels above and below."""
	profile = [sum(row) for row in text.coverage(shot, artwork, box, colour)]
	bands, before = [], False
	for y, ink in enumerate(profile):
		if ink > 0.05:
			if not before:
				bands.append([y, y])
			bands[-1][1] = y + 1
		before = ink > 0.05
	lines = [line for line in lines if line.strip()]
	if check(len(bands) == len(lines), f"{message}: {len(bands)} lines of text, expected {len(lines)}"):
		for (top, bottom), line in zip(bands, lines):
			text.check_line([0, 0, *profile[top:bottom], 0, 0, 0], line, 10, f"{message}: {line.decode('mac_roman')!r}")


def check_status(shot, artwork, status, jokers, message):
	check_line(shot, artwork, STATUS, WHITE, status, 14, message)
	if jokers:
		check_line(shot, artwork, JOKERS, WHITE, jokers, 14, message)
	else:
		check(shot.crop(JOKERS).tobytes() == artwork.crop(JOKERS).tobytes(), f"{message}: a number of jokers, in a mode without")


def check_hover(shots, name, list, artwork, wide, message):
	"""The text of each entry under the mouse, and none without the mouse. The rest of the page does not change."""
	for i, item in enumerate(list):
		shot = shots[f"{name}-{i}"]
		who = f"{message}, mouse over {item.name.decode('mac_roman')}"
		check_page(shot, artwork, [PANEL], who)
		if not wide:
			check_line(shot, artwork, PANEL_NAME, ORANGE, item.name, 10, who)
			check_text(shot, artwork, PANEL_TEXT, BLUE, item.text.split(b"\r"), who)
	shown = [screens.interface(shots[f"{name}-{i}"], message) for i in range(len(list))]
	pictures = {shot.crop(screens.scaled(PANEL, shot)).tobytes() for shot in shown}
	check(len(pictures) == len(list), f"{message}: {len(pictures)} different texts for {len(list)} entries")


def difference(a, b):
	return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def check_view(shots, names, artwork, message):
	"""The 3D pictures, once the page around them is checked."""
	found = []
	artwork = artwork.copy()
	artwork.paste(picture(VIEW_FRAME), (78, 132))
	for name in names:
		check_page(shots[name], artwork, [PANEL, VIEW], f"{message} ({name})")
		shot = screens.interface(shots[name], message)
		found.append(shot.crop(screens.scaled(VIEW, shot)))
		check(len(found[-1].getcolors(1 << 24)) > 1000, f"{message}, {name}: a flat picture, {len(found[-1].getcolors(1 << 24))} colours")
	return found


def check_menu(shot, message):
	artwork = picture(200)
	artwork.paste(picture(260), screens.BUTTONS)
	screens.check_artwork(screens.interface(shot, message), artwork, screens.LEAH, f"{message}, main menu after Back")


def load(result, message):
	"""The pictures of a script that has played to its end, or None."""
	names = [line.split(" ", 3)[3][:-4] for line in result.log.splitlines() if line.startswith("Test script: snapshot ")]
	report = next((i for i, line in enumerate(result.log.splitlines()) if "ERROR: " in line and "Sanitizer" in line or "runtime error:" in line), None)
	check(report is None, f"{message}: a sanitizer report", "" if report is None else "\n".join(result.log.splitlines()[report:report + 6]))
	pictures = screens.shots(result, [*names, *([] if "menu" in names else ["menu"])], message)
	return dict(zip(names, pictures)) if pictures else None


def check_main(result, size):
	message, wide = "{}x{}".format(*size), size != (640, 480)
	shots = load(result, message)
	if not shots or not check({shot.size for shot in shots.values()} == {size}, f"{message}: the pictures are {shots['menu'].size}"):
		return

	pilot = characters()[1]
	report = page(REPORT, preview=False)
	report.paste(pilot.Enbl, FACE)
	face = (*FACE, FACE[0] + pilot.Enbl.width, FACE[1] + pilot.Enbl.height)
	check_page(shots["report"], report, [face, BIOGRAPHY, *(box for box, _ in HEADINGS)], f"{message}, Report")
	if not wide:
		# Pomme and pict2png may expand 16-bit pixels differently
		worst = max(high for _, high in ImageChops.difference(shots["report"].crop(face), pilot.Enbl).getextrema())
		check(worst <= 8, f"{message}, Report: not the picture of the pilot, differs by {worst}")
		check_status(shots["report"], report, b"N/A", b"", f"{message}, Report")
		check_line(shots["report"], report, TITLE, ORANGE, pilot.name, 14, f"{message}, Report")
		check_text(shots["report"], report, BIOGRAPHY, BLUE, pilot.text.split(b"\r"), f"{message}, Report")
		for box, heading in HEADINGS:
			check_line(shots["report"], report, box, ORANGE, heading, 10, f"{message}, Report")

	first, chosen = page(LOCATIONS, locations, 0), page(LOCATIONS, locations, LOCATION)
	names = [("locations", first, locations[0]), ("locations-away", first, locations[0]), ("locations-chosen", chosen, locations[LOCATION]),
		("locations-back", chosen, locations[LOCATION]), ("locations-again", chosen, locations[LOCATION])]
	check_hover(shots, "location", locations, first, wide, f"{message}, Locations")
	first, chosen = page(SHIPS, ships, 0, practice=True), page(SHIPS, ships, SHIP, practice=True)
	names += [("quick", first, ships[0]), ("ships", first, ships[0]), ("ships-away", first, ships[0]), ("ships-chosen", chosen, ships[SHIP]),
		("ships-back", chosen, ships[SHIP])]
	check_hover(shots, "ship", ships, first, wide, f"{message}, Ships")
	for name, expected, item in names:
		check_page(shots[name], expected, [], f"{message}, {name}")
		if not wide:
			check_line(shots[name], expected, TITLE, ORANGE, item.name, 14, f"{message}, {name}")
	over = chosen.copy()
	over.paste(picture(BUTTONS[PRACTICE][6]), BUTTONS[PRACTICE][5:3:-1])
	check_page(shots["over"], over, [], f"{message}, mouse over Practice")

	flight = check_view(shots, ["flight-0", "flight-1"], page(LOCATIONS), f"{message}, flight over the location")
	check(difference(*flight) > 5, f"{message}: the flight over the location does not move")
	turn = check_view(shots, [f"turn-{time}" for time in TURN], page(SHIPS, practice=True), f"{message}, turning ship")
	begin, quarter, half, full = turn
	check(min(difference(begin, quarter), difference(quarter, half), difference(begin, half)) > 2, f"{message}: the ship does not turn")
	check(difference(begin, full) < 0.5 * min(difference(begin, quarter), difference(begin, half)),
		f"{message}: the ship is not back after a full turn of 4 s, differs by {difference(begin, full):.1f}, {difference(begin, half):.1f} after half")
	check_menu(shots["menu"], message)


def check_tournament(result, locked_location, locked_ship):
	message = "tournament"
	shots = load(result, message)
	if not shots:
		return
	check_status(shots["report"], picture(2000), b"%d pts" % POINTS, b"x1", message)
	for tab, name, list, locked in ((LOCATIONS, "location", locations, locked_location), (SHIPS, "ship", ships, locked_ship)):
		expected = page(tab, list, next(i for i, item in enumerate(list) if item.points <= POINTS), practice=tab == SHIPS, points=POINTS)
		check_page(shots[f"{name}s"], expected, [], f"{message}, {name}s")
		check_page(shots[f"{name}s-after"], expected, [], f"{message}, {name}s after a click on a locked one")
		who = f"{message}, mouse over {list[locked].name.decode('mac_roman')}"
		check_page(shots[f"{name}-locked"], expected, [PANEL], who)
		check_text(shots[f"{name}-locked"], expected, PANEL, ORANGE,
			[list[locked].name, b"ACCESS DENIED!", b"Required points: %d" % list[locked].points], who)
	check_menu(shots["menu"], message)


def check_practice(result):
	if not load(result, "practice"):
		return
	games = [line for line in result.log.splitlines() if line.startswith("Game_New: ")]
	wanted = f"Game_New: mode Prtc, 1 player(s), character {characters()[0].id.decode()}, ship {ships[SHIP].id.decode()}"
	check(games == [wanted], f"Practice: entered {games}, expected {[wanted]}")
	check("Game_New: " not in result.log.split("Test script: state nothing.json")[0], "Practice: a click on the Locations page, where it is grey, starts a game")


def opponents(result, folder, message):
	"""The characters in the pilot's file: all of them in a row, in any byte order."""
	if not load(result, message):
		return None
	path = folder / "WaterRace Data/Pilots/test"
	if not check(path.exists(), f"{message}: no pilot's file after Back"):
		return None
	data, ids = path.read_bytes(), [who.id for who in characters()]
	for names in (ids, [name[::-1] for name in ids]):
		for at in range(0, len(data) - 4 * len(ids) + 1):
			row = [data[at + 4 * i:at + 4 * i + 4] for i in range(len(ids))]
			if sorted(row) == sorted(names):
				check(row != names, f"{message}: the opponents are not shuffled: {row}")
				return row
	check(False, f"{message}: the pilot's file does not have the {len(ids)} characters as opponents")
	return None


# The PNG files of these previews: twice as large, half as large. Left half red, right half green
OTHER_SIZES = {"locations": (1, (194, 148)), "ships": (4, (48, 37))}


def write_previews(data):
	previews = data / "Previews"
	previews.unlink()
	shutil.copytree(DATA / "Previews", previews)
	for name, (i, (width, height)) in OTHER_SIZES.items():
		image = Image.new("RGB", (width, height), (0, 255, 0))
		image.paste((255, 0, 0), (0, 0, width // 2, height))
		image.save(previews / globals()[name][i].path / "Enbl.png")


def check_frames(result):
	shots = load(result, "other preview sizes")
	if not shots:
		return
	for tab, name in ((LOCATIONS, "locations"), (SHIPS, "ships")):
		i, size = OTHER_SIZES[name]
		x, y = place(i)
		box = (x + 2, y + 2, x + 99, y + 76)
		message = f"a preview of {size[0]}x{size[1]} in {name}"
		check_page(shots[name], page(tab, globals()[name], 0, practice=tab == SHIPS), [box], f"{message}: outside its frame")
		inside = shots[name].crop(box)
		# The pixels in the middle may be of either colour
		for colour, half in (((255, 0, 0), (0, 0, 46, 74)), ((0, 255, 0), (51, 0, 97, 74))):
			check(inside.crop(half).getcolors() == [(46 * 74, colour)], f"{message}: it does not fill its frame, no {colour} in all of {half}")


def main():
	global locations, ships
	parser = argparse.ArgumentParser()
	parser.add_argument("--save", type=Path, metavar="DIR")
	parser.add_argument("--narrow", action="store_true")
	parser.add_argument("game", type=Path)
	parser.add_argument("practice", type=Path, nargs="?")
	args = screens.args = parser.parse_args()
	game = screens.game = args.game.resolve()
	if not args.narrow and not args.practice:
		parser.error("PRACTICE_GAME is missing")
	if args.save:
		args.save.mkdir(parents=True, exist_ok=True)
	locations, ships = entries("Locations", b"trds", 868), entries("Ships", b"shds", 552)
	assert len(locations) == len(ships) == 8
	locked = [max(range(8), key=lambda i: list[i].points) for list in (locations, ships)]
	assert all(list[i].points > POINTS for list, i in zip((locations, ships), locked))
	small = screens.SIZES[0]

	with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp, ThreadPoolExecutor(6) as pool:
		def folder(name):
			return Path(tmp) / name / "game"

		def run(name, script, program=game, prepare=None):
			copy = copy_game(program, folder(name))
			if prepare:
				prepare(folder(name) / "WaterRace Data")
			return play(copy, script, Path(tmp) / name / "run", 850)

		def twice():  # one after the other: a seed from the clock of the machine would not be the same
			return [run(name, start(small) + leave(small)) for name in ("first", "second")]

		sizes = screens.SIZES[:1] if args.narrow else screens.SIZES
		mains = [pool.submit(run, f"main-{size[0]}", main_script(size)) for size in sizes]
		if not args.narrow:
			tournament = pool.submit(run, "tournament", tournament_script(small, *locked))
			practice = pool.submit(run, "practice", practice_script(small), args.practice.resolve())
			frames = pool.submit(run, "frames", frames_script(small), game, write_previews)
			same = pool.submit(twice)
		screens.check_references(mains[0].result(), REFERENCES)
		for size, result in zip(sizes, mains):
			check_main(result.result(), size)
		if not args.narrow:
			check_tournament(tournament.result(), *locked)
			check_practice(practice.result())
			check_frames(frames.result())
			found = [opponents(result, folder(name), f"opponents, {name} run") for name, result in zip(("first", "second"), same.result())]
			if None not in found:
				check(found[0] == found[1], f"the same script gives other opponents: {found[0]}, then {found[1]}")

	failures = screens.failures + text.failures
	if failures:
		sys.exit(f"{failures} failure(s)")
	print("OK")


if __name__ == "__main__":  # test-race.py uses the functions above
	main()
