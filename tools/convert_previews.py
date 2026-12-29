#!/usr/bin/env python3
"""Convert the ship and location previews ('imag' Enbl/Dsbl of the MetaFiles with a 'shds' or 'trds' tag) to PNG (PORTING.md 5.3).

Usage: convert_previews.py DATA_DIR OUT_DIR
Writes OUT_DIR/<path of the MetaFile in DATA_DIR>/Enbl.png and Dsbl.png. The game reads them from "WaterRace Data/Previews".
For add-ons, run it on the data folder that holds "Add ons". Failures go to stderr, exit 1.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import convert_textures  # noqa: E402
import pict2png  # noqa: E402

PREVIEWS = (b"Enbl", b"Dsbl")  # kEnablePreviewID, kDisablePreviewID


def convert(d, entry):
    if entry is None:
        raise ValueError("no imag tag")
    pict = d[entry[7]:entry[7] + entry[6]]
    img = pict2png.decode(pict).convert("RGB")  # DrawPicture ignores the alpha plane of 32-bit PICTs
    top, left, bottom, right = struct.unpack(">4h", pict[2:10])
    if img.size != (right - left, bottom - top):
        raise ValueError(f"size {img.size} != picFrame {(right - left, bottom - top)}")
    return img


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    data, out = argv[1:]
    done, fails = 0, 0
    for root, _dirs, files in sorted(os.walk(data)):
        for name in sorted(files):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, data)
            with open(path, "rb") as f:
                d = f.read()
            try:
                entries = convert_textures.metafile_entries(d)
            except struct.error as ex:
                fails += 1
                print(f"FAIL {rel}: damaged MetaFile: {ex}", file=sys.stderr)
                continue
            tags = {(e[4], e[5]): e for e in entries or [] if e[3] == b"data"}
            if not any(sub in (b"shds", b"trds") for sub, _id in tags):
                continue
            for preview in PREVIEWS:
                png = os.path.join(out, rel, preview.decode() + ".png")
                try:
                    img = convert(d, tags.get((b"imag", preview)))
                except Exception as ex:  # noqa: BLE001 - log every outlier, keep going
                    fails += 1
                    print(f"FAIL {rel} {preview.decode()}: {ex}", file=sys.stderr)
                    continue
                os.makedirs(os.path.dirname(png), exist_ok=True)
                img.save(png)
                done += 1
    print(f"{done} previews converted, {fails} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
