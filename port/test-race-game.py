#!/usr/bin/env python3
"""Acceptance test of a whole Practice race: HUD, lap, pause and the way back to the Browser (#78). In a build with WATERRACE_TESTING.

Usage: test-race-game.py [--save DIR] hud|lap|leave|pause GAME

Plays scripts (see playscript.py), and checks that:
hud, in a 640x480 and in a 1280x720 window:
- the camera, the pilot, the time, the speed, the turbo and the message of the race are in their places, letter for letter: the
  letters are those of the game's font picture, and the time and the speed those of the state file;
- the map at the right shows the track of the file "Practice Zone" as seen from the ship, with a red cross for the ship;
- the picture matches port/references/hud/*.png, which also has the arrow. --save writes the pictures there;
- at the end of a Time race, the results are in their places, on a lighter picture, and Escape goes back to the Browser;
- Backspace saves exactly the frame that the window shows, while the ship moves;
lap:
- a pilot that only reads the state files and presses the arrow keys and Tab goes once around the Practice Zone. The lap counter
  goes from 1 to 2 when the ship crosses the starting line of the file, after all the check points in their order. The lap time is
  the time of that moment, and the HUD shows it. The clock of the race goes as fast as that of the test driver;
- the keys of that pilot, played again as a plain script, give exactly the same states and the same last picture;
leave, in both windows:
- Escape goes back to the Browser, which looks the same as before the race, and its buttons work: a second race starts as the
  first one, and after it Exit and Quit end the game with 0;
pause:
- P stops the ship and the clock, and shows the race. P again goes on from there, as if there had been no pause. A key that repeats
  is one press. What the player presses during the pause and lets go of again takes no turbo;
- Start on a gamepad does the same, and ends a pause that P has started;
- Escape and Back leave a paused race. The next race is not paused, also if P was pressed in the Browser. A paused game whose
  window is closed exits with 0;
- in a Time race, no time is lost during a pause.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import argparse
import importlib
import json
import math
import os
import struct
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from playscript import copy_game, play

screens, browser, race, keys = (importlib.import_module(name) for name in ("test-screens", "test-browser", "test-race", "test-race-keys"))
import pict2png  # test-screens.py adds its folder to the path

check, state, ship = screens.check, keys.state, keys.ship
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "WaterRace Data"
SMALL = screens.SIZES[0]
REFERENCES = ROOT / "port/references/hud"
YELLOW, WHITE, ORANGE, PALE = (1, 1, 0), (1, 1, 1), (1, 0.5, 0), (1, 1, 0.5)


# --- The font of the HUD: Infinity Post FX Text.cp. A window wider than 832 pixels has the big one.

TABLE = pict2png.resource(pict2png.read_fork(ROOT / "WaterRace 1.0.1 [English].rsrc"), b"PlTb", 7400)
CHARACTERS = [TABLE[2 + 4 * i] for i in range(struct.unpack_from(">h", TABLE)[0])]


def font(size):
	"""The picture, the size of a letter in it and in the window, the width of a character and the height of a line."""
	name, *numbers = ("7400", (22, 25), (25, 25), 22, 30) if size[0] > 832 else ("7410", (18, 20), (18, 20), 15, 20)
	return Image.open(DATA / f"Post FX PNG/{name}.png"), *numbers


def matches(shot, picture, x, y, colour=WHITE):
	"""How many of the opaque pixels of a picture are in the shot at (x, y), in this colour. Returns (right ones, all)."""
	red, green, blue, alpha = picture.split()
	expected = Image.merge("RGB", [band.point(lambda value, part=part: int(value * part + 0.5)) for band, part in zip((red, green, blue), colour)])
	bands = ImageChops.difference(shot.crop((x, y, x + picture.width, y + picture.height)), expected).split()
	apart = ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2])
	opaque = alpha.point(lambda value: 255 * (value == 255))
	return ImageChops.multiply(apart.point(lambda value: 255 * (value <= 48)), opaque).histogram()[255], opaque.histogram()[255]


def check_text(shot, text, x, y, colour, message, align=0):
	"""align: the part of the text that is at the left of x."""
	picture, (width, height), drawn, space, _ = font(shot.size)
	x, right, total = int(int(x) - space * len(text) * align), 0, 0
	for i, character in enumerate(text.upper().encode()):
		if character == ord(" "):
			continue
		row, column = divmod(CHARACTERS.index(character), 11)
		letter = picture.crop((column * width, row * height, (column + 1) * width, (row + 1) * height)).resize(drawn, Image.BILINEAR)
		found = matches(shot, letter, x + i * space, int(y), colour)
		right, total = right + found[0], total + found[1]
	return check(right >= 0.97 * total, f'{message}: "{text}" is not at ({x}, {y:.0f}): {right / total:.0%} of its pixels are right')


def time_text(time):
	"""RaceTimeToString. time in 1/100 s."""
	return f"{time // 6000}:{time // 100 % 60:02}'{time % 100:02}"


# --- The track of the Practice Zone, from its file (PORTING.md 5.2)

def read_track():
	"""The doors of the only track: (is a check point, right mark, left mark), the marks as (x, z)."""
	data = browser.meta(DATA / "Core/Practice Zone")[b"trck"]
	doors = [struct.unpack_from(">I6f", data, 316 + 68 * i) for i in range(struct.unpack_from(">I", data, 312)[0])]
	return [(bool(flags & 1), (x, z), (x2, z2)) for flags, x, _, z, x2, _, z2 in doors]


DOORS = read_track()
MIDDLES = [((x + x2) / 2, (z + z2) / 2) for _, (x, z), (x2, z2) in DOORS]
CHECKPOINTS = [i for i, door in enumerate(DOORS) if door[0] or i == 0]
MAP_SIZE, MAP_TOP = 150, 100


def check_map(shot, content, message):
	"""The lines between the doors, with the ship in the middle and its bow up. The scale depends on the size of the terrain, and is free."""
	(x, z), (ax, az), _ = ship(content)
	length = math.hypot(ax, az)
	ax, az = ax / length, az / length
	cx, cy = shot.width - MAP_SIZE / 2, MAP_TOP + MAP_SIZE / 2
	turned = [((u - x) * az - (v - z) * ax, (u - x) * ax + (v - z) * az) for u, v in MIDDLES]  # at the left of the ship, before it
	least = min(min(shot.getpixel((int(cx) + i, int(cy)))[0] for i in (-3, -2, 2, 3)), min(shot.getpixel((int(cx), int(cy) + i))[0] for i in (-3, -2, 2, 3)))
	other = max(max(shot.getpixel((int(cx) + i, int(cy)))[1:]) for i in (-3, -2, 2, 3))
	check(least > 200 and other < 60, f"{message}: no red cross in the middle of the map, at ({cx:.0f}, {cy:.0f})")
	best = 0, 0
	for step in range(100, 400):
		scale, hits, count = step / 100, 0, 0
		for (a, b), (c, d) in zip(turned, turned[1:] + turned[:1]):
			for i in range(8):
				u, v = cx - (a + (c - a) * i / 8) / scale, cy - (b + (d - b) * i / 8) / scale
				if math.hypot(u - cx, v - cy) < 8:  # the cross is over it
					continue
				count += 1
				hits += any(min(shot.getpixel((min(int(u) + i, shot.width - 1), int(v) + j))) > 235 for i in (-1, 0, 1) for j in (-1, 0, 1))
		best = max(best, (hits / count, scale))
	check(best[0] > 0.95, f"{message}: the map is not the track of the Practice Zone, at most {best[0]:.0%} of it")


def check_hud(shot, content, text, message):
	"""The HUD of the camera behind the ship: Drivers Camera.cp, HUD_Detailed and PlayerInfoText."""
	width, height = shot.size
	line = font(shot.size)[4]
	check_text(shot, "FOLLOW CAMERA", 10, 10, YELLOW, message)
	check_text(shot, "test", 10, 10 + line, WHITE, message)
	check_text(shot, time_text(content["clock"]), width // 2, 10, YELLOW, message)
	check_text(shot, f"{int(ship(content)[2] * 3.6):03} km/h", width - 10, 10, WHITE, message, 1)
	turbo = Image.open(DATA / "Post FX PNG/200.png")
	right, total = matches(shot, turbo, 10, 10 + 2 * line)
	check(right > 0.9 * total, f"{message}: the turbo is not at (10, {10 + 2 * line}): {right / total:.0%} of its pixels are right")
	if text:
		check_text(shot, text, width // 2, height * 0.4, ORANGE, message, 0.5)
	check_map(shot, content, message)


# --- Scripts

def view(name):
	"""A picture, and the state of the same frame."""
	return f"snapshot {name}.png\n" + state(name)


def hud_script(size):
	return (race.start(size) + "hold Up 60\nkey Tab\nticks 60\n" + view("hud") + "down Up\nticks 90\n" + view("moving")
		+ "snapshot shot-0.png\nticks 3\nsnapshot shot-1.png\ndown Backspace\nup Backspace\nsnapshot shot-2.png\nticks 60\nquit\n")


def time_race(size):
	"""One click on the arrow of the game mode: Time race."""
	return (browser.start(size, mode=browser.click(size, 267, 232)) + browser.button(size, browser.LOCATIONS) + browser.click(size, *browser.entry(0))
		+ browser.button(size, browser.SHIPS) + browser.click(size, *browser.entry(0)) + browser.button(size, browser.OK)
		+ "wait race\n" + state("begin"))


def results_script(size):
	"""Nobody drives: the time runs out."""
	return time_race(size) + "ticks 60\n" + view("racing") + "ticks 3600\n" + view("results") + "key Escape\nwait browser\nticks 20\n" + state("browser") + "quit\n"


def leave_script(size):
	def ships(name):
		return f"snapshot {name}-report.png\n" + browser.button(size, browser.SHIPS) + browser.to(size, *browser.AWAY) + f"ticks 20\nsnapshot {name}-ships.png\n"

	practice = browser.button(size, browser.PRACTICE) + "wait race\n"
	return (browser.start(size) + browser.button(size, browser.SHIPS) + browser.click(size, *browser.entry(browser.SHIP)) + browser.button(size, browser.REPORT)
		+ browser.to(size, *browser.AWAY) + "ticks 20\n" + ships("before") + practice + state("begin") + "ticks 60\n" + view("first")
		+ "hold Up 200\n" + state("away") + "key Escape\nwait browser\n" + browser.to(size, *browser.AWAY) + "ticks 20\n" + state("browser") + ships("after")
		+ practice + state("again") + "ticks 60\n" + view("second") + "key Escape\nwait browser\n" + browser.to(size, *browser.AWAY)
		+ browser.leave(size))


TURN_ON = "down Up\nticks 120\n"
P, START = "down P\nticks 6\nup P\n", "button start 1\nticks 6\nbutton start 0\n"


def pause_script(plug, stop, go):
	"""The ship drives, stands still for 10 s, then goes on."""
	return (race.start(SMALL) + plug + TURN_ON + view("moving") + stop + "ticks 12\n" + view("paused") + "down Space\nticks 12\nup Space\n"
		+ "ticks 570\n" + view("later") + go + state("gone-on") + "ticks 60\n" + view("on") + "quit\n")


STATES = 60
NO_PAUSE = race.start(SMALL) + TURN_ON + "".join(state(f"{i:02}") + "ticks 3\n" for i in range(STATES)) + "quit\n"
REPEAT = race.start(SMALL) + TURN_ON + "down P\n" + "ticks 6\ndown P\n" * 11 + state("paused") + "ticks 60\nup P\nticks 60\n" + state("later") + "quit\n"


def leave_paused_script(plug, stop, leave):
	again = browser.button(SMALL, browser.SHIPS) + browser.button(SMALL, browser.PRACTICE)
	return (race.start(SMALL) + plug + "ticks 60\n" + stop + "ticks 12\n" + state("paused") + "ticks 120\n" + state("later") + leave + "wait browser\nticks 20\n" + state("browser")
		+ stop + "ticks 12\n" + again + "wait race\n" + state("again") + "ticks 60\n" + state("second") + "\n" + stop + "ticks 12\n" + state("paused-2") + "ticks 60\n"
		+ state("later-2") + "close\n")


TIME_RACE_PAUSE = time_race(SMALL) + "ticks 60\n" + P + "ticks 12\n" + state("paused") + "ticks 3600\n" + state("later") + P + "ticks 60\n" + state("on") + "quit\n"


# --- hud

def check_results(result, size):
	message = "results at {}x{}".format(*size)
	shots = race.load(result, message)
	if shots is None:
		return
	shot, content = shots["results"], result.state["results.json"]["race"]
	(width, height), line = size, font(size)[4]
	clock = content["clock"]
	check(clock > 1000 and check_text(shot, time_text(clock), 10 + 16 * font(size)[3], 10 + 5 * line, ORANGE, message), f"{message}: the race time is not {time_text(clock)}")
	for text, x, y, colour, align in (("PLAYER RESULTS: ", width // 2, 10, PALE, 0.5), ("TIME LEFT:", 10, 10 + 3 * line, PALE, 0), ("RACE TIME:", 10, 10 + 5 * line, PALE, 0),
			("PRESS SPACEBAR", 10, height - 2 * line, WHITE, 0), ("TO REPLAY RACE", 10, height - line, WHITE, 0),
			("PRESS ESC TO", width - 10, height - 2 * line, WHITE, 1), ("RETURN TO MENU", width - 10, height - line, WHITE, 1)):
		check_text(shot, text, x, y, colour, message, align)
	# HiliteScreen: 80% white, up to the edges
	corners = [shot.crop(box) for box in ((2, height // 2, 22, height // 2 + 40), (width - 22, height // 2, width - 2, height // 2 + 40))]
	lightest = [min(low for low, _ in corner.getextrema()) for corner in corners]
	check(min(lightest) >= 200, f"{message}: the picture is not lighter at its sides, but {lightest}")
	check(min(low for low, _ in shots["racing"].getextrema()) < 100, f"{message}: the race before it is as light")
	check(result.state["browser.json"]["screen"] == "browser", f"{message}: Escape does not go back to the Browser")


def check_reference(shot, save):
	name = "{}x{}.png".format(*shot.size)
	small = shot.resize((640, 640 * shot.height // shot.width), Image.BOX)
	if save:
		small.save(save / name)
	if not check((REFERENCES / name).exists(), f"reference {name}: there is no such file"):
		return
	expected = Image.open(REFERENCES / name).convert("RGB")
	if check(expected.size == small.size, f"reference {name}: its size is {expected.size}, expected {small.size}"):
		blocks = ImageChops.difference(small, expected).resize((small.width // 16, small.height // 16), Image.BOX)
		worst = max(high for _, high in blocks.getextrema())
		check(worst <= screens.LIMIT, f"reference {name}: a part of the picture differs by {worst}, the limit is {screens.LIMIT}")


def check_screenshot(folder, shots, message):
	files = [path for path in folder.rglob("WR Screenshot *") if path.is_file()]
	if not check(len(files) == 1, f"{message}: Backspace wrote {len(files)} files, expected 1"):
		return
	saved = Image.open(files[0]).convert("RGB")
	if not check(saved.size == shots["shot-1"].size, f"{message}: the screenshot is {saved.size}"):
		return
	# shot-1 is the frame when the key is pressed, before its edges are smoothed. The game shows the frame again while it saves it: shot-2
	apart = max(high for _, high in ImageChops.difference(saved, shots["shot-2"]).getextrema())
	check(apart <= 2, f"{message}: the screenshot is not the frame that the window shows, it differs by {apart}")
	before, shown = (race.difference(saved, shots[name]) for name in ("shot-0", "shot-1"))
	check(shown < 1.5 and shown < before / 2, f"{message}: the screenshot is not the last frame, it differs by {shown:.2f}, and by {before:.2f} from the frame before")


def hud(run, folder, save):
	huds = {size: run(f"hud-{size[0]}", hud_script(size)) for size in screens.SIZES}
	results = {size: run(f"results-{size[0]}", results_script(size)) for size in screens.SIZES}
	for size, result in huds.items():
		message = "HUD at {}x{}".format(*size)
		found, shots = keys.races(result.result(), message), race.load(result.result(), message)
		if not found or not race.check_pictures(shots, size):
			continue
		check_hud(shots["hud"], found["hud"], "PLAYER DROP!", message)
		check_hud(shots["moving"], found["moving"], "", message + ", moving")
		check_reference(shots["hud"], save)
		check_screenshot(folder / f"hud-{size[0]}", shots, message)
	for size, result in results.items():
		check_results(result.result(), size)


# --- lap

STEP = 6  # ticks between two looks at the race
LONGEST = 3000  # steps: 5 minutes


class Pilot:
	"""Steers the ship around the track, as a player does: it sees where the ship is, and presses keys."""

	def __init__(self, folder):
		self.folder, self.script, self.states = folder, "", []

	def say(self, text):
		self.script += text
		os.write(self.pipe, text.encode())

	def look(self):
		name = f"lap-{len(self.states):04}"
		self.say(state(name))
		path = self.folder / f"{name}.json"
		while self.process.poll() is None:
			try:
				content = json.loads(path.read_text())
				break
			except (OSError, ValueError):  # not there yet, or not whole
				time.sleep(0.0005)
		else:
			return None
		self.states.append(content)
		return content.get("race")

	def press(self, wanted):
		for key in sorted(self.down - wanted):
			self.say(f"up {key}\n")
		for key in sorted(wanted - self.down):
			self.say(f"down {key}\n")
		self.down = wanted

	def fly(self, process):
		"""Called once the game runs."""
		self.process, self.down = process, frozenset()
		self.pipe = os.open(self.folder / "script", os.O_RDWR)  # also for reading: this does not wait for the game
		try:
			self.say("window {} {}\n".format(*SMALL) + race.start(SMALL))
			self.drive()
			self.press(frozenset())
			self.say("ticks 3\n" + view("lap") + "ticks 60\n" + view("end") + "quit\n")
			process.wait(300)
		finally:
			os.close(self.pipe)

	def drive(self):
		goal, still, before = 1, 0, None
		for _ in range(LONGEST):
			seen = self.look()
			if seen is None or seen["lap"] > 1:
				return
			(x, z), (ax, az), speed = ship(seen)
			heading = math.degrees(math.atan2(ax, az))
			vx, vz, rate = 0, 0, 0
			if before:
				vx, vz, rate = (x - before[0]) * 60 / STEP, (z - before[1]) * 60 / STEP, ((heading - before[2] + 180) % 360 - 180) * 60 / STEP
			before = x, z, heading
			while True:
				(px, pz), (gx, gz), (nx, nz) = (MIDDLES[(goal + i) % len(MIDDLES)] for i in (-1, 0, 1))
				if (x - gx) * (gx - px) + (z - gz) * (gz - pz) <= 0:
					break
				goal += 1  # through this door
			still = still + 1 if speed < 1.5 else 0
			if seen["text"] == "CHECK POINT MISSED!" or still > 20:
				self.say("key Tab\n")
				goal, still, before = seen["checkpoint"] + 1, 0, None
			else:
				# Turn to where the ship must push to go to the door, with what it slides aside, and stop turning in time
				away = math.hypot(gx - x, gz - z)
				tx, tz = (gx - x) / away * 30 - vx, (gz - z) / away * 30 - vz
				turn = math.degrees(math.atan2(tx * az - tz * ax, tx * ax + tz * az))
				bend = abs(math.degrees(math.atan2((gx - px) * (nz - gz) - (gz - pz) * (nx - gx), (gx - px) * (nx - gx) + (gz - pz) * (nz - gz))))
				fast = 14 if away > 25 or bend < 30 else 10
				wanted = {"Left"} if turn - 0.4 * rate > 5 else {"Right"} if turn - 0.4 * rate < -5 else set()
				if (abs(turn) < 60 and speed < fast) or speed < 7:
					wanted.add("Up")
				elif speed > fast + 4:
					wanted.add("Down")
				self.press(frozenset(wanted))
			self.say(f"ticks {STEP}\n")


def crosses(a, b):
	"""If the way from a to b goes over the starting line, in the direction of the race."""
	_, (rx, rz), (lx, lz) = DOORS[0]
	width = math.hypot(lx - rx, lz - rz)
	ux, uz = (lx - rx) / width, (lz - rz) / width
	(along, before), (_, after) = (((x - rx) * ux + (z - rz) * uz, (z - rz) * ux - (x - rx) * uz) for x, z in (a, b))
	return before <= 0 < after and -4 <= along <= width + 4  # kDoorTolerance


def lap(run, folder, save):
	pilot = Pilot(folder / "lap/run")
	result = run("lap", None, started=pilot.fly).result()
	found = keys.races(result, "lap")
	if not found:
		return
	states = [content for name, content in sorted(found.items()) if name.startswith("lap-")]
	laps = [content["lap"] for content in states]
	if not check(laps == [1] * (len(laps) - 1) + [2], f"the ship did not finish a lap: the lap counter goes {sorted(set(laps))}, check point {states[-1]['checkpoint']} after {states[-1]['clock'] / 100:.0f} s"):
		return
	passed = [content["checkpoint"] for content in states]
	order = [number for i, number in enumerate(passed) if i == 0 or number != passed[i - 1]]
	check(order == [*CHECKPOINTS, 0], f"lap: the check points were {order}, expected {CHECKPOINTS} and 0")
	last, over = states[-2:]
	places = [ship(content)[0] for content in states]
	crossed = [i for i, (a, b) in enumerate(zip(places, places[1:]), 1) if crosses(a, b)]
	# A Tab back at the start may cross it, before the first check point. The game looks where the ship is at the start of a frame, 5/100 s
	# long: the counter may change one frame after the state that shows the ship over the line
	if not check(crossed and crossed[-1] >= len(states) - 2, f"lap: the ship crossed the starting line at {crossed}, and the counter changed at {len(states) - 1}"):
		return
	check(all(content["bestLap"] is None for content in states[:-1]), "lap: there is a lap time before the end of the lap")
	best = over["bestLap"] or 0
	least, most = (states[crossed[-1] - i]["clock"] for i in (1, 0))
	check(least < best <= most + 6 and last["clock"] < best <= over["clock"], f"lap: the lap time is {best}, but the ship crossed the line between {least} and {most}")
	check(best > 3000, f"lap: nobody goes around in {best / 100} s")
	begin, end = result.state["begin.json"], result.state["end.json"]
	raced, went = end["race"]["clock"] - begin["race"]["clock"], (end["ns"] - begin["ns"]) / 1e7
	check(abs(raced - went) <= 6, f"lap: the clock of the race went on by {raced}, that of the driver by {went:.0f}")
	shots = race.load(result, "lap")
	text = f"BEST LAP TIME: {time_text(best)}!"
	content = found["lap"]
	check(content["text"] == text, f"lap: the message is \"{content['text']}\", expected \"{text}\"")
	check_text(shots["lap"], text, SMALL[0] // 2, SMALL[1] * 0.4, ORANGE, "lap", 0.5)
	check_text(shots["lap"], time_text(content["clock"]), SMALL[0] // 2, 10, YELLOW, "lap")

	again = run("again", pilot.script).result()
	if keys.races(again, "the same keys again") is None:
		return
	check(len(again.state) == len(result.state) > 300, f"the same keys again: {len(again.state)} states, expected {len(result.state)}")
	for name, content in sorted(result.state.items()):
		if not check(again.state.get(name) == content, f"the same keys again: {name} is {again.state.get(name)}, expected {content}"):
			break
	check(ImageChops.difference(shots["end"], race.load(again, "again")["end"]).getbbox() is None, "the same keys again: the last picture is not the same")


# --- leave

def leave(run, folder, save):
	for size, result in {size: run(f"leave-{size[0]}", leave_script(size)) for size in screens.SIZES}.items():
		result, message = result.result(), "leave at {}x{}".format(*size)
		found, shots = keys.races(result, message), race.load(result, message)
		if not found:
			continue
		check(ship(found["away"])[2] > 15, f"{message}: the first race did not go on")
		check(result.state["browser.json"]["screen"] == "browser", f"{message}: Escape does not go back to the Browser")
		for page in ("report", "ships"):
			before, after = shots[f"before-{page}"], shots[f"after-{page}"]
			check(ImageChops.difference(before, after).getbbox() is None, f"{message}: the page {page} is not the same after the race, it differs in {ImageChops.difference(before, after).getbbox()}")
		check(race.difference(shots["before-report"], shots["before-ships"]) > 5, f"{message}: the two pages look the same")
		begin, again = found["begin"], found["again"]
		check(again["clock"] < 100 and again["lap"] == 1 and again["bestLap"] is None and again["checkpoint"] == 0 and again["turbos"] == begin["turbos"],
			f"{message}: the second race does not begin at the start: {again}")
		check(math.dist(ship(begin)[0], ship(again)[0]) < 0.5, f"{message}: the second race begins {math.dist(ship(begin)[0], ship(again)[0]):.1f} m from the start")
		check(found["second"]["clock"] - again["clock"] >= 95, f"{message}: the clock of the second race does not go")
		check(race.check_pictures({name: shots[name] for name in ("first", "second")}, size) and race.difference(shots["first"], shots["second"]) < 5,
			f"{message}: the second race does not look like the first one")


# --- pause

def stands(paused, later, message):
	"""The ship, the clock and all that the race shows are the same."""
	if not check(paused and later, f"{message}: the race is over"):
		return False
	moved = math.dist(paused["ships"][0]["position"], later["ships"][0]["position"])
	return check(paused == later, f"{message}: the race goes on, the clock by {(later['clock'] - paused['clock']) / 100:.2f} s and the ship by {moved:.1f} m")


def check_pause(result, free, message):
	found, shots = keys.races(result, message), race.load(result, message)
	if not found:
		return
	moving, paused, later, gone_on, on = (found[name] for name in ("moving", "paused", "later", "gone-on", "on"))
	check(ship(moving)[2] > 10, f"{message}: the ship is too slow to see it stop, {ship(moving)[2]:.1f} m/s")
	if not stands(paused, later, message):
		return
	check(0 <= paused["clock"] - moving["clock"] <= 15, f"{message}: the race stops {(paused['clock'] - moving['clock']) / 100:.2f} s after the key")
	race.check_pictures(shots, SMALL)
	check(race.difference(shots["moving"], shots["paused"]) < 40 and race.difference(shots["paused"], shots["later"]) < 5, f"{message}: the window does not show the race")
	# The press is 6 ticks long, and a frame 3
	check(0 <= gone_on["clock"] - later["clock"] <= 20, f"{message}: the clock jumps by {(gone_on['clock'] - later['clock']) / 100:.2f} s after the pause")
	check(90 <= on["clock"] - gone_on["clock"] <= 110, f"{message}: the clock goes on by {(on['clock'] - gone_on['clock']) / 100:.2f} s in one second after the pause")
	check((on["turbos"], on["turbo"]) == (moving["turbos"], False), f"{message}: a key pressed during the pause takes a turbo")
	# The same race without a pause, at the same time of its clock
	for before, after in zip(free, free[1:]):
		if before["clock"] <= on["clock"] <= after["clock"]:
			part = (on["clock"] - before["clock"]) / (after["clock"] - before["clock"])
			place = [a + (b - a) * part for a, b in zip(ship(before)[0], ship(after)[0])]
			apart, went = math.dist(place, ship(on)[0]), math.dist(ship(moving)[0], ship(on)[0])
			check(went > 10 and apart < 0.05 * went, f"{message}: the ship is {apart:.1f} m from where it is without a pause, {went:.0f} m after it")
			return
	check(False, f"{message}: no time to compare, {on['clock']}")


def check_leave_paused(result, message):
	found = race.load(result, message) is not None and {name.removesuffix(".json"): content for name, content in result.state.items()}
	if not found:
		return
	stands(found["paused"].get("race"), found["later"].get("race"), message)
	check(found["browser"]["screen"] == "browser", f"{message}: the paused race does not end")
	again, second = found["again"].get("race"), found["second"].get("race")
	check(again and second and second["clock"] - again["clock"] >= 90, f"{message}: the race after it is paused")
	stands(found["paused-2"].get("race"), found["later-2"].get("race"), f"{message}, second race")


def pause(run, folder, save):
	# If there is no pause, the other scripts would say the same, slowly
	first, free = run("pause-p", pause_script("", P, P)), run("free", NO_PAUSE)
	free = keys.races(free.result(), "no pause")
	if not free:
		return
	free = [free[f"{i:02}"] for i in range(STATES)]
	before = screens.failures
	check_pause(first.result(), free, "P")
	if screens.failures > before:
		return
	pads = {name: run(f"pause-{name}", pause_script("plug\n", *keys)) for name, keys in {"start": (START, START), "p-start": (P, START), "start-p": (START, P)}.items()}
	leaves = {"P, Escape": run("leave-p", leave_paused_script("", P, "key Escape\n")),
		"Start, Back": run("leave-start", leave_paused_script("plug\n", START, "button back 1\nticks 6\nbutton back 0\n"))}
	repeat, timed = run("repeat", REPEAT), run("time-race", TIME_RACE_PAUSE)
	for name, result in pads.items():
		check_pause(result.result(), free, name)
	for name, result in leaves.items():
		check_leave_paused(result.result(), name)
	found = keys.races(repeat.result(), "repeat")
	if found:
		stands(found["paused"], found["later"], "P held for 2 s")
	found = keys.races(timed.result(), "Time race")
	if found and stands(found["paused"], found["later"], "Time race, 60 s of pause"):
		check(60 <= found["on"]["clock"] - found["later"]["clock"] <= 130, "Time race: the clock does not go on after the pause")


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--save", type=Path, metavar="DIR")
	parser.add_argument("case", choices=("hud", "lap", "leave", "pause"))
	parser.add_argument("game", type=Path)
	args = parser.parse_args()
	game = args.game.resolve()
	if args.save:
		args.save.mkdir(parents=True, exist_ok=True)
	with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp, ThreadPoolExecutor(6) as pool:
		def run(name, script, **options):
			# HOME: a screenshot may go to the player's folder
			return pool.submit(lambda: play(copy_game(game, Path(tmp) / name / "game"), script, Path(tmp) / name / "run", 850, HOME=str(Path(tmp) / name), **options))

		globals()[args.case](run, Path(tmp), args.save)


if __name__ == "__main__":
	try:
		main()
	except Exception as error:  # a state that is not there: CTest takes only 1 as a failure
		check(False, f"{type(error).__name__}: {error}")
		raise
	if screens.failures:
		sys.exit(f"{screens.failures} failure(s)")
	print("OK")
