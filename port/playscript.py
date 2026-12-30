"""Plays the game with a test script (#86), headless.

play(GAME, SCRIPT, FOLDER) writes the text SCRIPT to FOLDER/script, runs "GAME --test-script script" in FOLDER, and returns:
- code: the exit code. A crash, or a game that does not exit in time, gives 1;
- killed: "" if the game exited by itself, else the signal that ended it ("SIGABRT", ...), or "timeout";
- log: what the game printed (stdout and stderr);
- snapshots: name -> path of each .png the script wrote. state: name -> content of each .json it wrote.

A script is one command per line: wait SCREEN, ticks N, click X Y, move X Y, press X Y, release X Y, key NAME, hold NAME N,
down NAME, up NAME, azerty, unfocus, plug, unplug, axis NAME PERCENT, button NAME 0|1, type TEXT, burst TEXT, close, window W H,
refresh N, snapshot FILE.png, state FILE.json, quit. What the tests rely on:
- SCREEN is the rest of the line: "wait main menu". A relative FILE is in the directory the game was started from;
- wait takes the next time that SCREEN gets ready and that no earlier wait has used: at once if it came while the script did
  something else (#87);
- N is in ticks (1/60 s) of virtual time. NAME is SDL's name of the key ("Escape");
- press, release, down, up, burst, unfocus and close take no time: what they send, and what the next such command sends, arrives in the same
  event poll. burst presses and releases each key in turn. type and click wait after each event, as a slow user;
- down presses a key until up releases it, so that several can be down. down again before up is the repeat of a held key;
- after azerty, the digit keys send the characters of a French keyboard ("&" for 1). NAME is still the place of the key (#77);
- unfocus is a window that loses the keyboard focus. The keys that are down get no event of their own (#77);
- plug connects a gamepad (a virtual one of SDL), and unplug takes away the last one that is connected. axis and button move the
  last one, and take no time. NAME is SDL's: axis leftx from -100 (left) to 100, righttrigger from 0 to 100; button a, b, x, y,
  back, start, dpleft..., 1 pressed or 0 released. The game sees no other pad, not even a real one of the computer (#80);
- close is a closed window: the quit event. refresh N makes the display show N frames per second instead of 60;
- a state file is a JSON object with at least "screen", the name of the last screen that was ready, "ticks", the virtual time
  since the start as an integer, and "ns", the same in nanoseconds;
- in the race it also has "race" (#77): the time "clock" in 1/100 s and "lap", the lap counter, which starts at 1, "bestLap" in
  1/100 s or null, "checkpoint", the number of the last one that was passed (#78), "camera", its number "onboard" and its position "eye", "target", the number of the ship that
  the camera follows, "text", the message to the player, "turbo", whether it is on, "turbos", how many are left, the volumes "music"
  and "effects", and "ships", each with "position", "ahead", the direction of its bow, and "speed" in m/s. Ship 0 is the player's;
- deadline N gives the game N more seconds of real time, instead of the driver's own limit: for a script that must fail;
- window W H is only the first command: the game opens a window of that size, in pixels, instead of 640 480. The positions
  of the mouse are in the window (#88);
- the end of the script does not end the game: the script says quit, or makes the game exit. Otherwise the deadline ends it,
  and the exit code is 1.
"""
import collections
import json
import os
import shutil
import signal
import subprocess
import threading
from pathlib import Path

Result = collections.namedtuple("Result", "code killed log snapshots state")


# Tests play several games at once. A process started while another thread writes a copy of the game holds that file open
# for a moment, and Linux refuses to run the copy: "Text file busy".
starting = threading.Lock()


def copy_game(game, folder):
	"""Copies the game to FOLDER, with links to its data but no saved pilot, which would change the menus. Returns the copy."""
	game, folder = Path(game).resolve(), Path(folder)
	(folder / "WaterRace Data").mkdir(parents=True)
	with starting:
		shutil.copy(game, folder)
	for path in [*game.parent.glob("*.rsrc"), *(game.parent / "WaterRace Data").iterdir()]:
		if path.name not in ("Pilots", "Add ons"):
			(folder / path.relative_to(game.parent)).symlink_to(path)
	return folder / game.name


def play(game, script, folder, timeout=400, started=None, **variables):
	"""started: a function called with the process once it runs. variables: more environment variables for the game.
	script None: FOLDER/script is a pipe, and started writes the script to it line by line, after what it reads in the state files.
	The game stands still while it waits for a line. The first command must be window: a pipe does not go back (#78)."""
	folder = Path(folder)
	config = folder / "config"  # no preferences from another run
	config.mkdir(parents=True)
	if script is None:
		os.mkfifo(folder / "script")
	else:
		(folder / "script").write_text(script)
	env = {name: value for name, value in os.environ.items()
		if name not in ("DISPLAY", "WAYLAND_DISPLAY") and not name.startswith("WATERRACE_")}
	env.update(SDL_VIDEO_DRIVER="offscreen", SDL_AUDIO_DRIVER="dummy", LIBGL_ALWAYS_SOFTWARE="1",
		XDG_CONFIG_HOME=str(config), XDG_DATA_HOME=str(config), **variables)
	with open(folder / "log", "wb") as out:
		with starting:
			process = subprocess.Popen([os.path.abspath(game), "--test-script", "script"], cwd=folder, env=env,
				stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
		try:
			if started:
				started(process)
			code = process.wait(timeout)
			killed = signal.Signals(-code).name if code < 0 else ""
		except subprocess.TimeoutExpired:
			killed = "timeout"
		finally:
			process.kill()
			process.wait()
	return Result(1 if killed else code, killed, (folder / "log").read_text(errors="replace"),
		{path.name: path for path in folder.glob("*.png")},
		{path.name: json.loads(path.read_text()) for path in folder.glob("*.json")})
