#!/usr/bin/env python3
"""Convert every PICT in a resource fork (Interface.rsrc menu artwork) to PNG (see PORTING.md 5.3).

Usage: convert_interface.py [--argb] FORK OUT_DIR
Writes OUT_DIR/<id>.png and merges them into OUT_DIR/manifest.json ([{id, name, width, height, png}]). Failures go to stderr, exit 1.
FORK is an AppleDouble file (NAME.rsrc) or a raw fork (NAME.rsrc_fork).
--argb (app-fork textures: Post FX, World.cp turbo/joker/wake, Texture_NewARGB32TextureFromPictResource): keep the PICT's alpha plane.
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pict2png  # noqa: E402


def picts(fork):
    """Yield (id, name, data) for every PICT resource of a raw resource fork."""
    do, mo, _dl, ml = struct.unpack(">4I", fork[:16])
    m = fork[mo:mo + ml]
    to, no = struct.unpack(">HH", m[24:28])
    (n,) = struct.unpack(">H", m[to:to + 2])
    for i in range(n + 1):
        t, k, ro = struct.unpack(">4sHH", m[to + 2 + i * 8:to + 10 + i * 8])
        if t != b"PICT":
            continue
        for j in range(k + 1):
            rid, nameoff, ao = struct.unpack(">hHI", m[to + ro + j * 12:to + ro + j * 12 + 8])
            name = "" if nameoff == 0xFFFF else m[no + nameoff + 1:no + nameoff + 1 + m[no + nameoff]].decode("mac_roman")
            o = do + (ao & 0xFFFFFF)
            (ln,) = struct.unpack(">I", fork[o:o + 4])
            yield rid, name, fork[o + 4:o + 4 + ln]


def main(argv):
    argb = argv[1:2] == ["--argb"]
    if argb:
        argv = argv[:1] + argv[2:]
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    fork, out = pict2png.read_fork(argv[1]), argv[2]
    os.makedirs(out, exist_ok=True)
    manifest, fails = [], 0
    for rid, name, d in sorted(picts(fork)):
        try:
            img = pict2png.decode(d)
            if not argb:  # DrawPicture ignores the alpha plane of 32-bit PICTs: keep the artwork opaque
                img = img.convert("RGB")
            elif img.getchannel("A").getextrema() == (255, 255):
                # No alpha plane (the QuickTime JPEG lens flares, the 3-component wake 250): the GWorld's x byte stayed 0,
                # kQABlend_PreMultiply (LensFlare.cp, Drawing.cp wake) adds them
                # shortcut: a 4-channel PICT with a fully opaque alpha plane would also get 0; none of the app-fork PICTs has one
                img.putalpha(0)
        except Exception as ex:  # noqa: BLE001 - log every outlier, keep going
            fails += 1
            print(f"FAIL PICT {rid} {name!r}: {ex}", file=sys.stderr)
            continue
        img.save(os.path.join(out, f"{rid}.png"))
        manifest.append(dict(id=rid, name=name, width=img.width, height=img.height, png=f"{rid}.png"))
    path = os.path.join(out, "manifest.json")
    ids = {e["id"] for e in manifest}  # several forks share one folder: replace this fork's ids, keep the others
    kept = [e for e in json.load(open(path)) if e["id"] not in ids] if os.path.exists(path) else []
    with open(path, "w") as f:
        json.dump(sorted(manifest + kept, key=lambda e: e["id"]), f, indent=1)
    print(f"{len(manifest)} converted, {fails} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
