#!/usr/bin/env python3
"""P3 FT logo check (issue #38): runs the game with a test script (playscript.py) and takes a snapshot after
Demo_Play's fade-in over the FT logo (PICT 128, drawn from "Interface PNG/128.png"). In a 640x480
window the logo's rect must be pixel-identical to the PNG.

The two fades before it last 18 ticks each, and the logo stays for 3 s. Needs a build with WATERRACE_TESTING.

Usage: port/check-ft-logo.py BINARY GAME_ROOT     (GAME_ROOT: the folder of BINARY)
"""
import os
import sys
import tempfile

from PIL import Image, ImageChops

from playscript import play


def main():
    binary, root = sys.argv[1:3]
    logo = Image.open(os.path.join(root, "WaterRace Data", "Interface PNG", "128.png")).convert("RGB")
    with tempfile.TemporaryDirectory() as tmp:
        result = play(binary, "ticks 60\nsnapshot logo.png\nquit\n", os.path.join(tmp, "run"))
        if result.code != 0:
            print(result.log)
            return 1
        shot = Image.open(result.snapshots["logo.png"]).convert("RGB")

    # Demo_Play centres the picture on the 640x480 interface.
    left, top = (640 - logo.width) // 2, (480 - logo.height) // 2
    diff = ImageChops.difference(shot.crop((left, top, left + logo.width, top + logo.height)), logo).getbbox()
    if shot.size != (640, 480) or diff is not None:
        print(f"FAIL FT logo: screenshot {shot.size}, differing box {diff}")
        return 1
    print("ok   FT logo pixel-identical to Interface PNG/128.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
