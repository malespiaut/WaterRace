#!/usr/bin/env python3
"""Acceptance test of what the debug hooks of the game used to check (#88). In a build with WATERRACE_TESTING.

Usage: test-screens.py [--save DIR] [--narrow] GAME FLYTHROUGH_GAME

--save also writes each picture that has a reference image to DIR/NAME.png, in the form of the references, whether it matches or
not: "--save port/references" updates them (PORTING.md, section 8).
--narrow leaves out the 1280x720 window, which has no reference images: test-references.py runs this script nine times.

Plays scripts (see playscript.py) and checks that, in a 640x480 and in a 1280x720 window:
- the game goes through each step of its start, in order;
- the FT logo is "Interface PNG/128.png", then the Logo Intro plays to its end: a lit, moving model between black bars;
- the main menu is its artwork, with Quit's "over" picture under the mouse. In the wide window the 640x480 interface is centred
  and scaled, with black at its sides, and the mouse is where the picture is: a click on Quit ends the game with 0;
- a fade darkens the window, black at its darkest, and the menu comes back after it;
- a flight along the Practice Zone's camera path (test-flythrough.cpp) runs to its end, textured, with the sea and the sky, and
  the wide picture is the 640x480 one with more at its sides.
And at 640x480 that:
- the New Pilot screen is its artwork with three lines of text in their colours, and Cancel goes back to the main menu;
- the character screen shows each character, moving, with the previews of its neighbours, as the arrows go through them;
- one or more pictures of each screen match their reference images, port/references/*.png (#91).
The other expected pictures are the artwork, and the previews in the MetaFiles, decoded with tools/pict2png.py.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import argparse
import struct
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from playscript import copy_game, play

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import pict2png

STEPS = ["Boot_Sequence", "Preference_Read", "Resolve_DataFolders", "Preload_DataFolders", "Open_DataFiles", "Screen_Init",
	"TextEngine_Init", "InfinityPlayer_Init", "Boot_Sequence done", "Demo_Play", "Demo_Play done (0)"]

SIZES = (640, 480), (1280, 720)
SCREEN = (0, 0, 640, 480)
LEAH = (288, 50, 640, 480)  # kLeahPosH, kLeahPosV; the character's context is the same
BUTTONS = (0, 100)  # PICT 260, kMainButtonOffsetH and kMainButtonOffsetV
QUIT = (0, 403)  # PICT 211, Btns 128, button 5
MOVIE = (0, 60, 640, 420)  # Demo.cp: kMovieVOffset, kMovieHeight
PANEL = (0, 104, 288, 326)  # PICT 300, New menu.cp
TEXT = {  # NewMenu_DrawDisplay: the lines are centred on x = 194. The colours are those of FtDf 129
	"name": ((130, 161, 258, 180), (250, 183, 0)),
	"difficulty": ((130, 191, 258, 210), (255, 255, 255)),
	"mode": ((130, 221, 258, 240), (255, 255, 255)),
}
DISPLAY = (10, 80, 288, 366)  # Characters Menu.cp: kDisplay_*, drawn again for each character
PREVIEWS = ("left", (44, 116), "Dsbl", -1), ("central", (117, 117), "Enbl", 0), ("right", (222, 116), "Dsbl", 1)

INTRO = range(9)  # the Logo Intro plays from tick 230 to tick 750
FADE = range(24)
DEADLINE = "deadline 800\n"  # s: softpipe, Mesa's slow rasterizer, needs more than the 240 of the driver
FLIGHT = (100, 500, 900, 1300, 1700, 2100, 2500, 2850)  # 1/100 s: the path is 3000 long


# The pictures at 640x480 that have a reference image: snapshot -> name. Each shows textures that change it when they are missing.
START_REFERENCES = {"logo": "logo", "intro-6": "intro-6", "intro-8": "intro-8", "over": "menu"}
MENUS_REFERENCES = {"new-pilot": "new-pilot", "first": "character-first", "next": "character-next"}
FLIGHT_REFERENCES = {f"{time:04}": f"flight-{time:04}" for time in (100, 500, 1700, 2850)}
REFERENCES = Path(__file__).resolve().parent / "references"
REFERENCE_SIZE = (320, 240)
BLOCKS = (20, 15)  # of 16x16 pixels
# The largest mean difference of a colour in a block, of 255. Another rasterizer, softpipe, gives up to 11. In these references, red
# and blue swapped, a shift of 5% and a missing texture that changes 2% of the picture give 60 or more.
LIMIT = 20


def on_window(size, x, y):
	"""The position in the window of a point of the 640x480 interface."""
	scale = min(size[0] / 640, size[1] / 480)
	return f"{int((size[0] - 640 * scale) / 2 + x * scale)} {int((size[1] - 480 * scale) / 2 + y * scale)}"


def window(size):
	return ("" if size == (640, 480) else f"window {size[0]} {size[1]}\n") + DEADLINE


def start_script(size):
	return (window(size) + "refresh 20\nticks 60\nsnapshot logo.png\nticks 200\n"
		+ "".join(f"snapshot intro-{i}.png\nticks 55\n" for i in INTRO)
		+ f"wait main menu\nstate menu.json\nmove {on_window(size, 79, 418)}\nticks 60\nsnapshot over.png\n"
		# The animation of Quit starts when the mouse gets there: with it, the time of the fade does not depend on Leah's random loops
		+ f"move {on_window(size, 300, 20)}\nticks 6\nmove {on_window(size, 79, 418)}\nticks 6\nkey L\nticks 56\nrefresh 60\n"
		+ "".join(f"snapshot fade-{i:02}.png\nticks 1\n" for i in FADE)
		+ f"wait main menu\nticks 30\nsnapshot back.png\nclick {on_window(size, 79, 418)}\n")


def flight_script(size):
	"""10 frames per second are enough here."""
	script = window(size) + "refresh 10\nwait fly-through\nstate start.json\n"
	for before, time in zip((0, *FLIGHT), FLIGHT):
		script += f"ticks {(time - before) * 60 // 100}\nsnapshot {time:04}.png\n"
	return script + "wait main menu\nstate end.json\nquit\n"


# The name blinks 90 ticks after the last key. (149, 223) is on no button. After an arrow, the character leaves and the next one
# comes in, in up to 700 ticks.
MENUS_SCRIPT = DEADLINE + """refresh 20
hold Escape 60
wait main menu
click 102 127
wait new pilot
ticks 10
snapshot new-pilot.png
click 70 312
wait main menu
click 102 127
wait new pilot
type test
key Return
wait character
move 149 223
ticks 180
snapshot first.png
ticks 60
snapshot moved.png
click 268 188
ticks 750
snapshot next.png
move 149 223
key Left
ticks 750
snapshot previous.png
key Escape
wait main menu
click 79 418
"""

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


def shots(result, names, message):
	"""The snapshots, or None and a failure if the game did not play the whole script."""
	ok = check(not result.killed and result.code == 0, f"{message}: expected exit code 0, got {result.killed or result.code}", result.log)
	ok = check("unimplemented" not in result.log and "failed with error" not in result.log, f"{message}: an error in the log", result.log) and ok
	missing = [name for name in names if name + ".png" not in result.snapshots]
	if ok and check(not missing, f"{message}: no {', '.join(missing)}", result.log):
		return [Image.open(result.snapshots[name + ".png"]).convert("RGB") for name in names]
	return None


def check_references(result, references):
	"""Compares the snapshots that have a reference image with it, whatever the other checks found."""
	for snapshot, name in references.items():
		path = result.snapshots.get(snapshot + ".png")
		if not check(path, f"reference {name}.png: the game wrote no {snapshot}.png"):
			continue
		shot = Image.open(path).convert("RGB").resize(REFERENCE_SIZE, Image.BOX)
		reference = REFERENCES / f"{name}.png"
		if check(reference.exists(), f"reference {name}.png: there is no such file"):
			expected = Image.open(reference).convert("RGB")
			if check(expected.size == shot.size, f"reference {name}.png: its size is {expected.size}, expected {shot.size}"):
				blocks = ImageChops.difference(shot, expected).resize(BLOCKS, Image.BOX)
				worst = max(high for _, high in blocks.getextrema())
				check(worst <= LIMIT, f"reference {name}.png: a part of the picture differs by {worst}, the limit is {LIMIT}")
		if args.save:
			shot.save(args.save / f"{name}.png")


def picture(number):
	return Image.open(game.parent / "WaterRace Data/Interface PNG" / f"{number}.png").convert("RGB")


def interface(shot, message):
	"""The part of the picture where the 640x480 interface is. Checks that the rest is black."""
	scale = min(shot.width / 640, shot.height / 480)
	left, top = round((shot.width - 640 * scale) / 2), round((shot.height - 480 * scale) / 2)
	box = (left, top, shot.width - left, shot.height - top)
	around = shot.copy()
	around.paste((0, 0, 0), box)
	check(around.getbbox() is None, f"{message}: the window is not black around the interface")
	return shot.crop(box)


def scaled(box, shot):
	return tuple(round(value * shot.width / 640) for value in box)


def check_artwork(shot, expected, but, message):
	"""Compares the interface with 640x480 artwork, except in the box "but". GL scales it as Pillow's bilinear does, nearly."""
	expected = expected.resize(shot.size, Image.BILINEAR)
	if but:
		but = scaled(but, shot)
		expected.paste(shot.crop(but), but[:2])
	difference = ImageChops.difference(shot, expected)
	if shot.width == 640:
		ok = difference.getbbox() is None
	else:
		ok = max(ImageStat.Stat(difference).mean) < 0.5 and max(high for _, high in difference.getextrema()) < 48
	check(ok, f"{message}: not the artwork, differs in {difference.getbbox()}")


def lit(shot, artwork, box):
	"""How much of the box is not the artwork behind it."""
	difference = ImageChops.difference(shot.crop(box), artwork.crop(box)).convert("L").histogram()
	return sum(difference[16:]) / sum(difference)


def light(shot):
	return sum(ImageStat.Stat(shot).sum)


def check_start(result, size):
	message = "{}x{}".format(*size)
	pictures = shots(result, ["logo", "over", "back", *(f"intro-{i}" for i in INTRO), *(f"fade-{i:02}" for i in FADE)], message)
	steps = [line[6:] for line in result.log.splitlines() if line.startswith("Boot: ")]
	steps = [step for step in steps if step in STEPS]
	check(steps == STEPS, f"{message}: the game started with {steps}, expected {STEPS}")
	if not pictures:
		return
	if not check({shot.size for shot in pictures} == {size}, f"{message}: the pictures are {pictures[0].size}"):
		return
	logo, over, back, *rest = pictures
	intro, fade = rest[:len(INTRO)], rest[len(INTRO):]

	artwork = Image.new("RGB", (640, 480))
	artwork.paste(picture(128), ((640 - picture(128).width) // 2, (480 - picture(128).height) // 2))
	check_artwork(interface(logo, f"{message}, FT logo"), artwork, None, f"{message}, FT logo")

	before = None
	for i, shot in zip(INTRO, intro):
		shot = interface(shot, f"{message}, intro {i}")
		movie = shot.crop(scaled(MOVIE, shot))
		around = shot.copy()
		around.paste((0, 0, 0), scaled(MOVIE, shot))
		check(around.getbbox() is None, f"{message}, intro {i}: the bars above and below are not black")
		bright = ImageChops.lighter(ImageChops.lighter(*movie.split()[:2]), movie.split()[2]).histogram()
		check(sum(bright[49:]) > 0.01 * sum(bright), f"{message}, intro {i}: no model")
		check(before is None or ImageChops.difference(before, movie).getbbox(), f"{message}, intro {i}: the model does not move")
		before = movie
	# It is 850/100 s long, after 3 fades and 2 s of logo.
	menu = result.state.get("menu.json", {}).get("ticks", 0)
	check(menu > 750, f"{message}: the main menu came at tick {menu}, before the end of the intro")

	artwork = picture(200)
	artwork.paste(picture(260), BUTTONS)
	artwork.paste(picture(211), QUIT)
	for name, shot in (("over", over), ("back", back)):
		shot = interface(shot, f"{message}, {name}")
		check_artwork(shot, artwork, LEAH, f"{message}, main menu with the mouse over Quit ({name})")
		check(lit(shot, artwork.resize(shot.size, Image.BILINEAR), scaled(LEAH, shot)) > 0.05, f"{message}, {name}: Leah is not drawn")

	levels = [light(shot) / light(over) for shot in fade]
	check(0 in levels, f"{message}: no fade to black, the darkest picture has {min(levels):.0%} of the light")
	check(any(0.2 < level < 0.8 for level in levels), f"{message}: no picture half-way through the fade")


def check_flight(results):
	pictures = {}
	for size, result in zip(SIZES, results):
		message = "flight at {}x{}".format(*size)
		pictures[size] = shots(result, [f"{time:04}" for time in FLIGHT], message)
		if not pictures[size]:
			continue
		took = result.state["end.json"]["ticks"] - result.state["start.json"]["ticks"]
		check(took >= 1800, f"{message}: it ended after {took} ticks, the path has 1800")
		for time, shot in zip(FLIGHT, pictures[size]):
			if not check(shot.size == size, f"{message}, {time}: the picture is {shot.size}"):
				continue
			colours = shot.getcolors(1 << 24)
			total = shot.width * shot.height
			black = sum(count for count, colour in colours if sum(colour) < 30) / total
			sea = sum(count for count, (r, g, b) in colours if b > r + 20 and g > r) / total
			check(len(colours) >= 2000 and black <= 0.1 and sea >= 0.03,
				f"{message}, {time}: {len(colours)} colours, {black:.1%} black, {sea:.1%} sea or sky")
		for time, a, b in zip(FLIGHT[1:], pictures[size], pictures[size][1:]):
			check(max(ImageStat.Stat(ImageChops.difference(a, b)).mean) > 12, f"{message}, {time}: the camera did not move")
	if len(pictures) == 2 and all(pictures.values()):
		for time, a, b in zip(FLIGHT, *pictures.values()):
			centre = b.crop((160, 0, 1120, 720)).resize((640, 480), Image.BILINEAR)
			difference = sum(ImageStat.Stat(ImageChops.difference(centre, a)).mean) / 3
			check(difference <= 12, f"flight, {time}: the centre of the wide picture is not the 640x480 one, by {difference:.1f}")


def characters():
	"""The preview pictures of each character, in the order of the game."""
	found = []
	for path in sorted((game.parent / "WaterRace Data/Characters").iterdir(), key=lambda path: path.name.lower()):
		data = path.read_bytes()
		table = struct.unpack_from(">I", data, 8)[0]
		images = {}
		for i in range(struct.unpack_from(">I", data, table)[0]):
			tag, kind, name, size, at = struct.unpack_from(">4s4s4sII", data, table + 8 + 24 * i)
			if tag == b"data" and kind == b"imag":
				images[name.decode()] = pict2png.decode(data[at:at + size]).convert("RGB")
		found.append((path.name, images))
	return found


def check_menus(result):
	pictures = shots(result, ["new-pilot", "first", "moved", "next", "previous"], "menus")
	if not pictures:
		return
	new_pilot, first, moved, *others = pictures

	panel = picture(300).crop((0, 0, PANEL[2] - PANEL[0], PANEL[3] - PANEL[1]))
	shown = new_pilot.crop(PANEL)
	for name, (box, colour) in TEXT.items():
		ink = {colour: count for count, colour in new_pilot.crop(box).getcolors(1 << 16)}.get(colour, 0)
		check(ink >= 10, f"New Pilot: the {name} is not drawn in {colour}, {ink} pixels")
		shown.paste(panel.crop((box[0], box[1] - PANEL[1], box[2], box[3] - PANEL[1])), (box[0], box[1] - PANEL[1]))
	box = ImageChops.difference(shown, panel).getbbox()
	check(box is None, f"New Pilot: the panel is not the artwork around the text, differs in {box}")

	artwork, cast = picture(4000), characters()
	for number, shot in zip((0, 1, 0), (first, *others)):
		name = cast[number][0]
		expected = artwork.copy()
		for box in (DISPLAY, LEAH):
			expected.paste(shot.crop(box), box[:2])
		box = ImageChops.difference(shot, expected).getbbox()
		check(box is None, f"{name}: not the artwork around the previews and the character, differs in {box}")
		for where, (x, y), kind, offset in PREVIEWS:
			owner, images = cast[(number + offset) % len(cast)]
			image = images[kind]
			difference = ImageChops.difference(shot.crop((x, y, x + image.width, y + image.height)), image)
			# Pomme and pict2png may expand 16-bit pixels differently.
			check(max(high for _, high in difference.getextrema()) <= 8, f"{name}: the {where} preview is not {owner}'s {kind}")
		check(lit(shot, artwork, LEAH) > 0.05, f"{name} is not drawn")
	check(ImageChops.difference(first.crop(LEAH), moved.crop(LEAH)).getbbox(), f"{cast[0][0]} does not move")
	check(max(ImageStat.Stat(ImageChops.difference(first.crop(LEAH), others[0].crop(LEAH))).mean) > 1,
		f"{cast[1][0]} looks like {cast[0][0]}")


def main():
	global args, game, flythrough
	parser = argparse.ArgumentParser()
	parser.add_argument("--save", type=Path, metavar="DIR")
	parser.add_argument("--narrow", action="store_true")
	parser.add_argument("game", type=Path)
	parser.add_argument("flythrough", type=Path)
	args = parser.parse_args()
	game, flythrough = args.game.resolve(), args.flythrough.resolve()
	if args.save:
		args.save.mkdir(parents=True, exist_ok=True)
	with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp, ThreadPoolExecutor(6) as pool:
		def run(program, name, script):
			return pool.submit(play, copy_game(program, Path(tmp) / name / "game"), script, Path(tmp) / name / "run", 850)

		sizes = SIZES[:1] if args.narrow else SIZES
		flights = [run(flythrough, f"flight-{size[0]}", flight_script(size)) for size in sizes]
		starts = [run(game, f"start-{size[0]}", start_script(size)) for size in sizes]
		menus = run(game, "menus", MENUS_SCRIPT)
		check_references(starts[0].result(), START_REFERENCES)
		check_references(menus.result(), MENUS_REFERENCES)
		check_references(flights[0].result(), FLIGHT_REFERENCES)
		for size, result in zip(sizes, starts):
			check_start(result.result(), size)
		check_menus(menus.result())
		check_flight([result.result() for result in flights])

	if failures:
		sys.exit(f"{failures} failure(s)")
	print("OK")


if __name__ == "__main__":  # test-browser.py uses the functions above
	main()
