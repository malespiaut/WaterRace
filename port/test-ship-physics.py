#!/usr/bin/env python3
"""Acceptance test of the physics parameters of the ships (#109). In a build with WATERRACE_TESTING.

Usage: test-ship-physics.py GAME SOURCE_DIR     (GAME: test-ship-physics.cpp, the game that installs ships in a race)

- "tools/metadump.py DATA_DIR" prints one line for each 'shpp', with the names of Data_ShipPhysicParameter:
    physics <path of the file in DATA_DIR> <name>=<value> <name>=<value> ...
  A vector is x,y,z. Numbers have 9 significant digits (%.9g), enough for each float. It may print more than the parameters
  that the game reads. They are the values at the offsets of PARAMS below, taken from the original header;
- for the 9 ships of the game, each parameter that the game reads, after World_InstallShip, is the one of metadump.py, and is
  plausible for a boat;
- World_InstallShip gives an error for a 'shpp' of another size, with a parameter that is not finite, or with a propulsion,
  steering or rudder type that does not exist. There is no crash, no ship in the race, and the error has a text in the resources;
- it still takes a ship whose parameters were changed to other good values, before and after those.
Prints one line per failure. Exits 0 or 1, also on a timeout or a crash of the game.
"""
import math
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from playscript import copy_game, play

SIZE = 704
ANGLE = math.pi / 2
# What the game reads: name, format on disk, lowest and highest plausible value. None: a field that it does not read.
# In the order of Data_ShipPhysicParameter. kg, m, s, W and radians; times in ticks (1/60 s).
PARAMS = [
	(None, "H2x", 0, 0),  # version, and the padding of the PowerPC compiler
	("propulsionType", "i", 0, 2), ("propulsionSteering", "i", 0, 1), ("turboSteering", "i", 0, 1), ("rudderType", "i", 0, 1),
	("area_frontal", "f", 0.1, 20), ("area_lateral", "f", 0.1, 50), ("area_floor", "f", 0.1, 100),
	("Cx_H", "f", 0.001, 10), ("Cx_L", "f", 0.001, 10), ("Cx_V", "f", 0.001, 10), ("Cw", "f", 0.001, 10), ("Cf", "f", 0.001, 10),
	("archimedeCorrectionFactor_front", "f", 0.01, 2), ("archimedeCorrectionFactor_back", "f", 0.01, 2),
	("area_rotationnal", "f", 0.1, 50), ("Cx_R", "f", 0.001, 10),
	("mass", "f", 100, 10000),
	("inertia_roll", "f", 10, 50000), ("inertia_pitch", "f", 10, 50000), ("inertia_yaw", "f", 10, 50000),
	("power_Max", "f", 1e4, 1e7), ("power_Turbo", "f", 1e4, 1e7), ("power_MaxReverse", "f", 1e4, 1e7),
	("power_ChangePerSec", "f", 1e4, 1e7), ("power_idle", "f", 100, 1e5),
	("propulsion_position", "3f", -10, 10), ("propulsion_MaxRotate", "f", 0.01, ANGLE), ("propulsion_Angle", "f", -ANGLE, ANGLE),
	("turbo_position", "3f", -10, 10), ("turbo_MaxRotate", "f", 0, ANGLE), ("turbo_Angle", "f", -ANGLE, ANGLE),
	(None, "I", 0, 0),  # flags
	("propulsion_fakePosition", "3f", -10, 10),
	(None, "3f", 0, 0),  # turbo_fakePosition
	("rudder_position", "3f", -10, 10), ("rudder_width", "f", 0.01, 5), ("rudder_MaxRotate", "f", 0.01, ANGLE),
	("rudder_fakePosition", "3f", -10, 10), ("rudder_height", "f", 0.01, 5),
	("stabilityCorrection", "f", 0, 1),
	("turbo_duration", "i", 60, 3600),
	("power_MaxSoundPitchRatio", "f", 0.5, 10), ("turbo_SoundPitch", "f", 0, 10),
	("wakeHalfWidth", "f", 0.1, 10), ("wakeMinDistance", "f", 0.1, 10), ("wakeLength", "f", 0.1, 20),
	("wakeShipInWaterOffset", "f", -5, 5), ("wakePositionOffset", "f", -10, 10), ("wakeLifeTime", "I", 1, 600),
	("bot_flags", "I", 0, 7),
	("bot_Turn_Target", "f", 0.01, 1), ("bot_Turn_TargetToleranceAngle", "f", 0.001, ANGLE), ("bot_Turn_MinTargetAngle", "f", 0.001, ANGLE),
	("bot_Turn_Max", "f", 0.01, 1), ("bot_Turn_Opposite", "f", 0, 1), ("bot_Turn_MaxRotationSpeed", "f", 0.01, 7),
	("bot_Power_Max", "f", 0.1, 1), ("bot_Power_Min", "f", 0, 1), ("bot_Power_LowPowerTurnAngle", "f", 0.01, ANGLE), ("bot_Power_InAir", "f", 0, 1),
	("bot_Turbo_TargetToleranceAngle", "f", 0.001, ANGLE), ("bot_Turbo_MinDistance", "f", 1, 500), ("bot_Turbo_MaxAngle", "f", 0.001, ANGLE),
	("bot_Turbo_CollisionDistance", "f", 1, 500), ("bot_Turbo_CollisionAngle", "f", 0.001, ANGLE),
	("bot_Anticipation", "f", 1, 100),
	("autoPilotThrottle", "f", 0.01, 1),
	("power_MinSoundPitchRatio", "f", 0.1, 10), ("power_SoundVolume", "f", 0.01, 1),
]
# Physic_InitShip replaces these with their cosines, and the highest pitch with its distance from the lowest
COSINES = {"bot_Turn_TargetToleranceAngle", "bot_Turn_MinTargetAngle", "bot_Power_LowPowerTurnAngle",
	"bot_Turbo_TargetToleranceAngle", "bot_Turbo_MaxAngle", "bot_Turbo_CollisionAngle"}
WRONG_TYPES = {"propulsionType": (3, -1, 0x7FFFFFFF), "propulsionSteering": (2, -1), "turboSteering": (2, -1), "rudderType": (2, -1)}
CHANGED = {"mass": 1234.5, "propulsionType": 2, "propulsion_position": (0.25, -0.5, -1.75), "turbo_duration": 321, "power_SoundVolume": 0.75}

OFFSETS = {}  # name -> (offset, format)
offset = 0
for _name, _format, _, _ in PARAMS:
	if _name:
		OFFSETS[_name] = offset, ">" + _format
	offset += struct.calcsize(">" + _format)
assert offset == 328  # then unused[376]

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


def find_physics(blob):
	"""(position of the entry in the tag table, position of the data) of the 'shpp' of a MetaFile."""
	table = struct.unpack_from(">i", blob, 8)[0]
	for i in range(struct.unpack_from(">I", blob, table)[0]):
		entry = table + 4 + 24 * i
		tag, sub, _, size, position = struct.unpack_from(">4s4s4sii", blob, entry + 4)
		if (tag, sub) == (b"data", b"shpp"):
			assert size == SIZE
			return entry, position
	raise ValueError("no shpp")


def decode(blob):
	position = find_physics(blob)[1]
	return {name: struct.unpack_from(form, blob, position + start) for name, (start, form) in OFFSETS.items()}


def changed(blob, values):
	blob = bytearray(blob)
	position = find_physics(blob)[1]
	for name, value in values.items():
		start, form = OFFSETS[name]
		struct.pack_into(form, blob, position + start, *(value if isinstance(value, tuple) else (value,)))
	return blob


def resized(blob, size):
	blob = bytearray(blob)
	struct.pack_into(">i", blob, find_physics(blob)[0] + 16, size)
	return blob


def damaged(blob):
	"""name -> content of the files that the game must reject."""
	files = {f"size {size}": resized(blob, size) for size in (0, 4, SIZE // 2, SIZE - 4, SIZE - 1, SIZE + 4)}
	good = decode(blob)
	for name, (_, form) in OFFSETS.items():
		if form.endswith("f"):
			for i in range(len(good[name])):
				files[f"nan {name} {i}"] = changed(blob, {name: good[name][:i] + (math.nan,) + good[name][i + 1:]})
	files["inf mass"] = changed(blob, {"mass": math.inf})
	files["-inf turbo_Angle"] = changed(blob, {"turbo_Angle": -math.inf})
	for name, values in WRONG_TYPES.items():
		for value in values:
			files[f"type {name} {value}"] = changed(blob, {name: value})
	return files


def same(a, b):
	return len(a) == len(b) and all(math.isclose(x, y, rel_tol=1e-6, abs_tol=1e-6) for x, y in zip(a, b))


def numbers(text):
	return tuple(float(number) for number in text.split(","))


def after_init(params):
	"""What Physic_InitShip makes of the parameters of a file."""
	params = {name: tuple(map(math.cos, value)) if name in COSINES else value for name, value in params.items()}
	params["power_MaxSoundPitchRatio"] = (params["power_MaxSoundPitchRatio"][0] - params["power_MinSoundPitchRatio"][0],)
	return params


def install(name, files):
	"""Runs the game with these ships: file -> (the ship whose textures it uses, content). Returns file -> (error, number of ships, parameters), and the log."""
	copy = copy_game(game, scratch / name / "game")  # the script waits for a screen that never comes: the game exits by itself
	ships, textures = (copy.parent / "WaterRace Data" / folder for folder in ("Test ships", "Textures"))
	originals = textures.resolve()
	textures.unlink()
	textures.mkdir()
	for path in originals.iterdir():
		(textures / path.name).symlink_to(path)
	(textures / ships.name).mkdir()
	ships.mkdir()
	for file, (original, blob) in files.items():
		(textures / ships.name / file).symlink_to(originals / original)
		(ships / file).write_bytes(blob)
	result = play(copy, "wait the end\n", scratch / name / "run")
	check(result.code == 0 and "\ndone\n" in result.log,
		f"{name}: a crash, a hang or an error ({result.killed or result.code})", result.log)
	check("Sanitizer" not in result.log and "runtime error:" not in result.log, f"{name}: a sanitizer report", result.log)
	installed = {}
	for line in result.log.splitlines():
		fields = line.split("\t")
		if fields[0] == "install":
			installed[fields[1]] = int(fields[2]), int(fields[3]), {}
		elif fields[0] == "param":
			installed[fields[1]][2][fields[2]] = numbers(fields[3])
	return installed, result.log


def metadump():
	"""path -> parameters, as tools/metadump.py prints them."""
	result = subprocess.run([sys.executable, source / "tools/metadump.py", data], capture_output=True, timeout=120)
	check(result.returncode == 0, f"metadump.py: exit code {result.returncode}", result.stderr.decode(errors="replace"))
	ships = {}
	for line in result.stdout.decode("latin-1").splitlines():
		if line.startswith("physics "):
			words = line[len("physics "):].split(" ")
			first = next(i for i, word in enumerate(words) if "=" in word)  # the path may have spaces
			ships[" ".join(words[:first])] = {name: numbers(value) for name, _, value in (word.partition("=") for word in words[first:])}
	return ships


def check_params(message, found, expected):
	for name, value in expected.items():
		got = found.get(name)
		check(got is not None and same(got, value), f"{message}: {name} is {got}, expected {value}")


def main():
	paths = sorted(path.relative_to(data).as_posix() for path in (data / "Ships").iterdir()) + ["Core/G-Boat"]
	check(len(paths) == 9, f"expected 9 ships, found {paths}")
	blobs = {path: (data / path).read_bytes() for path in paths}

	dumped = metadump()
	check(set(dumped) == set(paths), f"metadump.py: physics lines for {sorted(dumped)}, expected {paths}")
	installed, _ = install("ships", {path.split("/")[1]: (path, blob) for path, blob in blobs.items()})
	for path, blob in blobs.items():
		file = path.split("/")[1]
		if path in dumped:
			check_params(f"metadump.py, {path}", dumped[path], decode(blob))
		params = dumped.get(path) or decode(blob)
		for name, _, low, high in PARAMS:
			if name:
				check(all(low <= number <= high for number in params.get(name, (math.nan,))), f"{path}: {name} is {params.get(name)}, not in {low}..{high}")
		error, ships, found = installed.get(file, ("missing", 0, {}))
		if check((error, ships) == (0, 1), f"{path}: World_InstallShip gives {error}, {ships} ships") and all(name in params for name in OFFSETS):
			check_params(f"game, {path}", found, after_init({name: params[name] for name in OFFSETS}))

	original = "Ships/Offshore Racer"
	blob = blobs[original]
	bad, good = damaged(blob), changed(blob, CHANGED)
	installed, log = install("damaged", {file: (original, content) for file, content in {"0 good": good, **bad, "~ good": good}.items()})  # they are read in order of name
	for file in ("0 good", "~ good"):
		error, ships, found = installed.get(file, ("missing", 0, {}))
		if check((error, ships) == (0, 1), f"\"{file}\": World_InstallShip gives {error}, {ships} ships"):
			check_params(f"game, \"{file}\"", found, after_init(decode(good)))
	for file in bad:
		error, ships, _ = installed.get(file, ("missing", 0, {}))
		if check(error not in (0, "missing"), f"damaged ship \"{file}\" is not rejected: {'not reached' if error == 'missing' else 'no error'}"):
			check(ships == 0, f"damaged ship \"{file}\": rejected, but in the race")
	check("Unknown error" not in log, "damaged ships: an error without a text in the resources", log)


game, source = (Path(arg).resolve() for arg in sys.argv[1:])
data = source / "WaterRace Data"
with tempfile.TemporaryDirectory(prefix="waterrace-") as tmp:
	scratch = Path(tmp)
	main()

if failures:
	sys.exit(f"{failures} failure(s)")
print("OK")
