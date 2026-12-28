#!/usr/bin/env python3
"""Acceptance test (#85): a fresh clone builds and starts the game, without the CD and from any directory.

Usage: test-fresh-clone.py SOURCE_DIR     (run it with ctest, which sets the headless variables)

Tests the commit SOURCE_DIR is at, not its uncommitted changes. Clones it to a temporary directory and checks that:
- the clone holds each resource fork as an AppleDouble NAME.rsrc with the original bytes (recorded checksums), and no
  raw copy of it;
- a plain configure and build succeeds, and a second build does not write the game's data again;
- the game boots, exits cleanly and shows its artwork when it is started from its own folder, from an empty folder, and
  when its folder was copied elsewhere and the clone is gone (so it finds its data from the executable's location);
- the game creates "Add ons" and "Pilots" if they are missing.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game. Needs Pillow, like the tools.
"""
import glob
import hashlib
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageChops

APP_FORK = "WaterRace 1.0.1 [English].rsrc"
# SHA-256 of the resource forks: the raw NAME.rsrc_fork files at bb3c6a7, and the 1.0.1 CD's English application.
FORKS = {
	"WaterRace Data/Interface.rsrc": "d35c77af94b8c3e9f3f40bbdffaeb7f8eac470fc48c6dfd94257da1e2d0d2490",
	"WaterRace Data/Sounds.rsrc": "3485b2f1c15de36dd91b090c6b5e6fc621502f30d27a96801c4b9ac2bcc41ef7",
	"WaterRace Data/Core/Logo Intro.rsrc": "053e83b16faafbfef87981633f96f3704434cb73c1b9b9f9a3a823516f0da1f2",
	APP_FORK: "ebd094d9626a1eb610952fc9ee42de24fede067803718164df9a81522b18a9b0",
}
LOGO_FRAME = 62  # last frame of the FT logo's fade-in, see check-ft-logo.py
INTRO_TIME = 150  # 1/100 s into the Logo Intro: the model is on screen, see check-intro.py

failures = 0
deadline = time.monotonic() + 840  # before CTest's own timeout, which it does not take as an expected failure
source = Path(sys.argv[1]).resolve()
# No GIT_*: a hook's GIT_DIR would redirect git. No WATERRACE_*: the game's debug hooks.
env = {name: value for name, value in os.environ.items() if not name.startswith(("GIT_", "WATERRACE_"))}
env["CMAKE_BUILD_PARALLEL_LEVEL"] = str(os.cpu_count())
if shutil.which("ccache"):
	env.update(CMAKE_CXX_COMPILER_LAUNCHER="ccache", CMAKE_C_COMPILER_LAUNCHER="ccache", CCACHE_NOHASHDIR="1")


def check(ok, message, output=""):
	global failures
	if not ok:
		failures += 1
		print("FAIL:", message)
		for line in output.splitlines()[-25:]:
			print("    |", line)
		sys.stdout.flush()
	return ok


def run(*command, cwd, timeout=840, **extra_env):
	"""Returns the exit code (None on a timeout) and the output (stdout and stderr)."""
	log = scratch / "log"
	with open(log, "wb") as out:
		process = subprocess.Popen(command, cwd=cwd, env={**env, **extra_env}, stdin=subprocess.DEVNULL, stdout=out,
			stderr=subprocess.STDOUT, start_new_session=True)
		try:
			code = process.wait(max(1, min(timeout, deadline - time.monotonic())))
		except subprocess.TimeoutExpired:
			os.killpg(process.pid, signal.SIGKILL)
			process.wait()
			code = None
	return code, log.read_text(errors="replace")


def step(*command, cwd):
	"""A step that the rest needs."""
	code, output = run(*map(str, command), cwd=cwd)
	if not check(code == 0, f"{' '.join(map(str, command))}: exit code {code}", output):
		sys.exit(1)


def resource_fork(path):
	"""The resource fork (entry 2) of an AppleDouble file."""
	data = path.read_bytes()
	if len(data) < 26 or struct.unpack_from(">I", data)[0] != 0x00051607:
		raise ValueError("not an AppleDouble file")
	for i in range(struct.unpack_from(">H", data, 24)[0]):
		entry, offset, length = struct.unpack_from(">III", data, 26 + 12 * i)
		if entry == 2:
			if offset + length > len(data):
				raise ValueError("the resource fork is cut short")
			return data[offset:offset + length]
	raise ValueError("no resource fork entry")


def check_forks(clone):
	for name, digest in FORKS.items():
		path = clone / name
		if name == APP_FORK:  # #85 does not say in which folder
			path = next(clone.rglob(glob.escape(name)), path)
		try:
			check(hashlib.sha256(resource_fork(path)).hexdigest() == digest, f"{name}: not the original's resource bytes")
		except (OSError, ValueError, struct.error) as error:
			check(False, f"{name}: {error}")
	raw = [str(path.relative_to(clone)) for path in (clone / "WaterRace Data").rglob("*.rsrc_fork")]
	check(not raw, f"raw resource forks are still there: {raw}")


def data_state(folder):
	"""Changes when a file of the game's data next to the binary is written, even with the same bytes."""
	return {path: (path.stat().st_ino, path.stat().st_ctime_ns) for path in (folder / "WaterRace Data").rglob("*") if path.is_file()}


def check_start(where, game, cwd):
	def start(**hooks):
		code, output = run(str(game), cwd=cwd, timeout=120, WATERRACE_WINDOW_SIZE="640x480",
			XDG_CONFIG_HOME=str(scratch / "home"), XDG_DATA_HOME=str(scratch / "home"), **hooks)
		ok = code == 0 and "Boot: Boot_Sequence done\n" in output and "Boot: Demo_Play\n" in output
		# Boot_Sequence goes on after some errors, and the game exits with 0 after a fatal one.
		ok = ok and "failed with error" not in output and "unimplemented" not in output
		return check(ok, f"started {where} with {hooks}: no clean boot and exit (exit code {code})", output)

	def picture(**hooks):
		shot.unlink(missing_ok=True)
		if start(WATERRACE_SCREENSHOT=str(shot), **hooks) and check(shot.exists(), f"started {where}: no screenshot"):
			return Image.open(shot).convert("RGB")

	shot = scratch / "shot.png"
	if not start(WATERRACE_BOOT_ONLY="1"):
		return

	frame = picture(WATERRACE_SCREENSHOT_FRAME=str(LOGO_FRAME))
	if frame:
		left, top = (640 - logo.width) // 2, (480 - logo.height) // 2
		shown = frame.crop((left, top, left + logo.width, top + logo.height))
		check(ImageChops.difference(shown, logo).getbbox() is None, f"started {where}: the FT logo is not Interface PNG/128.png")

	frame = picture(WATERRACE_SCREENSHOT_TIME=str(INTRO_TIME))
	if frame:
		lit = sum(frame.convert("L").histogram()[49:]) / (640 * 480)
		check(lit > 0.004, f"started {where}: the Logo Intro shows no model ({lit:.4f} of the picture is lit)")


with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp:
	scratch = Path(tmp).resolve()
	clone, empty, moved = scratch / "clone", scratch / "empty", scratch / "moved"
	empty.mkdir()
	env["CCACHE_BASEDIR"] = str(scratch)

	step("git", "clone", "-q", "--shared", source, clone, cwd=scratch)
	step("git", "config", "submodule.Pomme.url", source / "Pomme", cwd=clone)  # no network
	step("git", "-c", "protocol.file.allow=always", "submodule", "update", "-q", "--init", "--recursive", cwd=clone)
	check_forks(clone)
	logo = Image.open(clone / "WaterRace Data/Interface PNG/128.png").convert("RGB")
	logo.load()

	step("cmake", "-S", ".", "-B", "build", cwd=clone)
	step("cmake", "--build", "build", cwd=clone)
	games = [path for path in (clone / "build").rglob("WaterRace") if path.is_file()]
	if not check(len(games) == 1, f"expected one WaterRace program, found {games}"):
		sys.exit(1)
	game = games[0]

	before = data_state(game.parent)
	if check(before, "the build puts no game data next to the binary"):
		step("cmake", "--build", "build", cwd=clone)
		check(data_state(game.parent) == before, "a second build writes the game's data again")

	check_start("from its own folder", game, game.parent)
	check_start("from an empty folder", game, empty)

	shutil.copytree(game.parent, moved, ignore=shutil.ignore_patterns("CMakeFiles", "Testing", "Pomme", "*.a", "test-*",
		"Add ons", "Pilots"))
	clone.rename(scratch / "gone")
	check_start("from an empty folder, after its folder was copied", moved / game.name, empty)
	for name in ("Add ons", "Pilots"):
		check((moved / "WaterRace Data" / name).is_dir(), f'the game does not create "WaterRace Data/{name}"')

if failures:
	sys.exit(f"{failures} failure(s)")
print("OK")
