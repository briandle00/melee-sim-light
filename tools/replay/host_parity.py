"""Same bits on every host: run the replay driver over committed tapes and
compare its output, row by row, with what the reference build wrote.

    python3 tools/replay/host_parity.py --driver <replay_drive> --data <data dir>
    python3 tools/replay/host_parity.py --driver <replay_drive> --data <data dir> --write

The tapes (tools/replay/host_parity/*.tape.gz) are replay_drive.py's tapes of
public replays, each the whole game as the replay check drives it, plus two
run-mode cases (one replayed position, 16 lanes, seeded inputs: the batched
step simulations use). cases.json names each case and the reference output:
its SHA-256 and, per output row (a frame; in run mode a step of every lane),
the first 8 bytes of the row's SHA-256 (<case>.rows.gz). The reference is the
Windows x86-64 build; a port of the driver (another OS or processor) is
right when every row matches.

--data is the folder holding raw/manifest.json (MSL_DATA_DIR), extracted
from the player's own ISO: it is never in the repository.

--write makes cases.json and the .rows.gz files from this driver's output
(on the reference build only).

Standard library only. Exit 0 when every case matches, 1 otherwise.
"""

import argparse
import gzip
import hashlib
import json
import os
import random
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "host_parity")
OUT_ROW = 888                    # replay_drive.c OutFrame (replay_drive --sizes "out")
RUN_ROW = 288 + 664 + 284        # RunOut + RunItems + RunFollowers, a lane
TAPE_INPUT = struct.Struct("<HbbbbBBBffff")
BUTTONS = (0x0100, 0x0200, 0x0400, 0x0800, 0x0010, 0x0040, 0x0020)


def run_inputs(seed, lanes, steps):
    """Run mode's stdin: steps x lanes x 4 ports of seeded pad states."""
    rngs = [random.Random(seed * 100003 + lane) for lane in range(lanes)]
    out = bytearray()
    for _ in range(steps):
        for lane in range(lanes):
            rng = rngs[lane]
            for _port in range(4):
                buttons = 0
                for bit in BUTTONS:
                    if rng.random() < 0.12:
                        buttons |= bit
                mx = rng.choice((0, 0, rng.randint(-128, 127), 127, -128))
                my = rng.choice((0, 0, rng.randint(-128, 127), 127, -128))
                cx = rng.choice((0, 0, 0, rng.randint(-128, 127)))
                cy = rng.choice((0, 0, 0, rng.randint(-128, 127)))
                lt = rng.choice((0, 0, 0, rng.randint(0, 255)))
                rt = rng.choice((0, 0, 0, rng.randint(0, 255)))
                out += TAPE_INPUT.pack(buttons, mx, my, cx, cy, lt, rt, 0,
                                       0.0, 0.0, 0.0, 0.0)
    return bytes(out)


def run_case(driver, data_raw, case, folder):
    tape = os.path.join(folder, "tape.bin")
    with gzip.open(os.path.join(HERE, case["tape"]), "rb") as src, \
            open(tape, "wb") as dst:
        dst.write(src.read())
    out = os.path.join(folder, "out.bin")
    env = dict(os.environ)
    # (MSL_SOFT_FMA=1 from the caller is kept: the x86-64 baseline driver's
    # software fma, which must give the same rows)
    for key in ("MSL_RECORDED", "MSL_RESYNC_LOG", "MSL_VIEWER_TRACK",
                "MSL_RUN_ITEMS", "MSL_RUN_FOLLOWERS"):
        env.pop(key, None)
    started = time.perf_counter()
    if case["kind"] == "run":
        env["MSL_RUN_ITEMS"] = "1"
        env["MSL_RUN_FOLLOWERS"] = "1"
        result = subprocess.run(
            [driver, data_raw, tape, out, "--run", str(case["lanes"])],
            input=run_inputs(case["seed"], case["lanes"], case["steps"]),
            capture_output=True, env=env)
        blob = result.stdout
        row = RUN_ROW * case["lanes"]
    else:
        result = subprocess.run([driver, data_raw, tape, out],
                                capture_output=True, env=env)
        blob = b""
        if os.path.exists(out):
            with open(out, "rb") as handle:
                blob = handle.read()
        row = OUT_ROW
    seconds = time.perf_counter() - started
    if result.returncode != 0:
        raise RuntimeError("%s: driver exit %d: %s" % (
            case["name"], result.returncode,
            result.stderr.decode(errors="replace").strip()[:300]))
    digests = b"".join(hashlib.sha256(blob[i:i + row]).digest()[:8]
                       for i in range(0, len(blob), row))
    return hashlib.sha256(blob).hexdigest(), digests, len(blob) // row, seconds


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--driver", required=True)
    parser.add_argument("--data", required=True,
                        help="the folder holding raw/manifest.json")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--only", help="run the cases whose name has this")
    args = parser.parse_args(argv)
    data_raw = os.path.join(args.data, "raw")
    if not os.path.isfile(os.path.join(data_raw, "manifest.json")):
        parser.error("no raw/manifest.json under --data")
    with open(os.path.join(HERE, "cases.json")) as handle:
        spec = json.load(handle)
    cases = [c for c in spec["cases"]
             if not args.only or args.only in c["name"]]
    bad = 0
    rows_total = 0
    for case in cases:
        with tempfile.TemporaryDirectory(prefix="host_parity_") as folder:
            sha, digests, rows, seconds = run_case(
                os.path.abspath(args.driver), data_raw, case, folder)
        rows_path = os.path.join(HERE, case["name"] + ".rows.gz")
        if args.write:
            case["sha256"] = sha
            case["rows"] = rows
            with gzip.GzipFile(rows_path, "wb", mtime=0) as handle:
                handle.write(digests)
            print("%-28s %7d rows  %s  %.1f s" % (case["name"], rows,
                                                  sha[:16], seconds))
            rows_total += rows
            continue
        with gzip.open(rows_path, "rb") as handle:
            want = handle.read()
        mismatched = [i for i in range(max(len(want), len(digests)) // 8)
                      if want[i * 8:i * 8 + 8] != digests[i * 8:i * 8 + 8]]
        rows_total += rows
        if sha == case["sha256"] and not mismatched:
            print("same     %-28s %7d rows  %.1f s" % (case["name"], rows,
                                                       seconds))
        else:
            bad += 1
            print("DIFFERS  %-28s %7d rows (reference %d), %d differ, "
                  "first at row %s" % (case["name"], rows, case["rows"],
                                       len(mismatched),
                                       mismatched[0] if mismatched else "-"))
    if args.write:
        with open(os.path.join(HERE, "cases.json"), "w") as handle:
            json.dump(spec, handle, indent=1)
            handle.write("\n")
        print("wrote %d cases, %d rows" % (len(cases), rows_total))
        return 0
    print("%d cases, %d rows, %d differ" % (len(cases), rows_total, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
