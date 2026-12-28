#!/usr/bin/env python3
"""Acceptance test of the build (#84): the three presets, the registered tests and waterrace_add_test().

Usage: test-presets.py SOURCE_DIR SCRATCH_DIR

Works on a copy of the tree (links to SOURCE_DIR) in SCRATCH_DIR, which it deletes first, so it never touches a build
in use. It builds the game once per preset. Checks, with no display and none of the headless variables set:
- cmake --preset X, cmake --build --preset X and ctest --preset X pass for debug, release and sanitize. Only TESTS run
  here: three more runs of the full suite take over ten minutes. The gate runs it in a debug and in a sanitize build;
- every test that existed before #84 is registered, is not PENDING, has a timeout, does not use xvfb-run, and passes;
- the sanitize build of the game, Pomme and the tests is instrumented, and its tests print no sanitizer report;
- a configure that finds no Python is an error about Python;
- waterrace_add_test(NAME name COMMAND command [arg...] [PENDING]), called like add_test(): the environment is headless,
  and a PENDING test that passes, or crashes, makes CTest fail.
Prints one line per failure. Exits 0 or 1, also on a timeout.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree
from pathlib import Path

TESTS = ["texture-loader", "textures", "ogl-support", "metafile", "text-engine", "terrain", "datacheck", "player", "fx"]

# name, shell command, PENDING, does CTest accept it
PROBES = [
	("probe-pass", "exit 0", False, True),
	("probe-fail", "exit 1", False, False),
	("probe-pending-fail", "exit 1", True, True),
	("probe-pending-pass", "exit 0", True, False),
	("probe-pending-crash", "kill -SEGV $$", True, False),
	("probe-headless", 'test "$SDL_VIDEO_DRIVER,$SDL_AUDIO_DRIVER,$LIBGL_ALWAYS_SOFTWARE,$DISPLAY" = offscreen,dummy,1,',
		False, True),
]

source, scratch = (Path(arg).resolve() for arg in sys.argv[1:])
tree = scratch / "tree"
deadline = time.monotonic() + 1100  # below the CTest timeout, which would not count as an expected failure
failures = 0

env = {name: value for name, value in os.environ.items() if name not in (
	"DISPLAY", "WAYLAND_DISPLAY", "SDL_VIDEO_DRIVER", "SDL_VIDEODRIVER", "SDL_AUDIO_DRIVER", "SDL_AUDIODRIVER",
	"LIBGL_ALWAYS_SOFTWARE", "ASAN_OPTIONS", "UBSAN_OPTIONS", "MAKEFLAGS", "MFLAGS", "MAKELEVEL")}
env.setdefault("CMAKE_BUILD_PARALLEL_LEVEL", str(os.cpu_count()))
env["CCACHE_BASEDIR"] = str(scratch)
env["XDG_RUNTIME_DIR"] = str(scratch / "runtime")  # no Wayland socket to find there
env["LC_ALL"] = "C"


def check(ok, message, output=""):
	global failures
	if not ok:
		failures += 1
		print("FAIL:", message)
		for line in output.splitlines()[-25:]:
			print("    |", line)
		sys.stdout.flush()
	return ok


def run(*command, **extra_env):
	"""Returns the exit code and the output (stdout and stderr)."""
	log = scratch / "log"
	with open(log, "wb") as out:
		process = subprocess.Popen(command, cwd=tree, env={**env, **extra_env}, stdin=subprocess.DEVNULL, stdout=out,
			stderr=subprocess.STDOUT, start_new_session=True)
		try:
			code = process.wait(max(1, deadline - time.monotonic()))
		except subprocess.TimeoutExpired:
			os.killpg(process.pid, signal.SIGKILL)
			process.wait()
			sys.exit(f"FAIL: out of time in: {' '.join(command)}")
	return code, log.read_text(errors="replace")


def step(*command):
	code, output = run(*command)
	return check(code == 0, f"{' '.join(command)}: exit code {code}", output), output


def registered(*ctest_args):
	"""The tests CTest knows: name -> (command, properties)."""
	code, output = run("ctest", *ctest_args, "--show-only=json-v1")
	if not check(code == 0, f"ctest {' '.join(ctest_args)} --show-only: exit code {code}", output):
		return {}
	tests = json.loads(output[output.index("{"):])["tests"]
	return {t["name"]: (t.get("command", []), {p["name"]: p["value"] for p in t.get("properties", [])}) for t in tests}


def instrumented(binary):
	symbols = subprocess.run(["nm", str(binary)], capture_output=True, text=True, env=env).stdout
	return "__asan_" in symbols and "__ubsan_handle_" in symbols


def check_preset(preset):
	ok, output = step("cmake", "--preset", preset)
	if not ok:
		return
	build = Path(re.search(r"Build files have been written to: (.*)", output)[1])
	if not step("cmake", "--build", "--preset", preset)[0]:
		return

	tests = registered("--preset", preset)
	junit = scratch / "junit.xml"
	junit.unlink(missing_ok=True)
	step("ctest", "--preset", preset, "-R", f"^({'|'.join(TESTS)})$", "--output-on-failure", "--output-junit", str(junit))
	status = {}
	if check(junit.exists(), f"{preset}: ctest ran no test"):
		status = {case.get("name"): case.get("status") for case in xml.etree.ElementTree.parse(junit).iter("testcase")}
	for name in TESTS:
		if not check(name in tests, f"{preset}: test {name} is not registered"):
			continue
		command, properties = tests[name]
		check(status.get(name) == "run", f"{preset}: test {name} did not run and pass (status {status.get(name)})")
		check(not properties.get("WILL_FAIL"), f"{preset}: test {name} is PENDING")
		check(properties.get("TIMEOUT", 0) > 0, f"{preset}: test {name} has no timeout")
		check("xvfb-run" not in " ".join(command), f"{preset}: test {name} needs xvfb-run")

	games = [path for path in build.rglob("WaterRace") if path.is_file()]
	if not check(len(games) == 1, f"{preset}: expected one WaterRace program, found {games}"):
		return
	if preset != "sanitize":
		check(not instrumented(games[0]), f"{preset}: the game is built with sanitizers")
		return
	pomme = list(build.rglob("libPomme*.*"))
	check(pomme, "sanitize: no Pomme library found")
	programs = {Path(arg) for name in TESTS if name in tests for arg in tests[name][0] if Path(arg).is_relative_to(build)}
	programs = {path for path in programs if path.is_file()}
	check(len(programs) >= len(TESTS), f"sanitize: expected a program for each test, found {sorted(programs)}")
	for binary in games + pomme + sorted(programs):
		check(instrumented(binary), f"sanitize: {binary.name} is not built with ASan and UBSan")
	log = (build / "Testing/Temporary/LastTest.log").read_text(errors="replace")
	reports = [line for line in log.splitlines() if "runtime error:" in line or "Sanitizer:" in line]
	check(not reports, "sanitize: the tests print sanitizer reports", "\n".join(reports))


def check_missing_python():
	code, output = run("cmake", "-S", ".", "-B", str(scratch / "no-python"),
		"-DCMAKE_DISABLE_FIND_PACKAGE_Python3=TRUE", "-DCMAKE_DISABLE_FIND_PACKAGE_Python=TRUE")
	check(code != 0, "a configure without Python succeeds")
	check(code == 0 or re.search(r"CMake Error[^\0]*Python", output), "a configure without Python fails for another reason", output)


def check_helper():
	build = str(scratch / "probes")
	cmakelists = tree / "CMakeLists.txt"
	original = cmakelists.read_text()
	calls = "".join(f"waterrace_add_test(NAME {name} COMMAND sh -c [=[{command}]=]{' PENDING' if pending else ''})\n"
		for name, command, pending, _ in PROBES)
	cmakelists.unlink()  # a link to the real file
	cmakelists.write_text(original + "\n" + calls)
	if not step("cmake", "-S", ".", "-B", build)[0]:
		return
	tests = registered("--test-dir", build)
	for name, _, pending, accepted in PROBES:
		if not check(name in tests, f"waterrace_add_test did not register {name}"):
			continue
		check(tests[name][1].get("TIMEOUT", 0) > 0, f"waterrace_add_test gives {name} no timeout")
		code, output = run("ctest", "--test-dir", build, "-R", f"^{name}$", "--no-tests=error", "--output-on-failure", DISPLAY=":99")
		check((code == 0) == accepted, f"{name}: CTest should {'pass' if accepted else 'fail'}, exit code {code}", output)


shutil.rmtree(scratch, ignore_errors=True)
tree.mkdir(parents=True)
(scratch / "runtime").mkdir(mode=0o700)
for entry in source.iterdir():
	if entry.name != "build" and not entry.name.startswith("."):
		(tree / entry.name).symlink_to(entry)

for name in ("debug", "release", "sanitize"):
	check_preset(name)
check_missing_python()
check_helper()  # last: it changes the CMakeLists.txt of the copy
if failures:
	sys.exit(f"{failures} failure(s)")
shutil.rmtree(scratch)
print("OK")
