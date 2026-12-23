"""tools/replay/replay_drive: the replay lane's tape, output rows and checks.

Pure-Python pieces run everywhere; the driver smoke needs a built
replay_drive and extracted game data, and skips without them.
"""
from __future__ import annotations

import json
import struct
import subprocess

import numpy as np
import pytest

from tools.replay import replay_drive as rd


def test_output_row_layout_matches_the_driver():
    if not rd.DRIVER.is_file():
        pytest.skip("replay_drive is not built")
    sizes = json.loads(subprocess.run([str(rd.DRIVER), "--sizes"],
                                      capture_output=True, text=True,
                                      check=True).stdout)
    assert sizes["out"] == rd.OUT_SIZE
    assert sizes["config"] == rd.CONFIG_SIZE
    assert sizes["frame"] == rd.FRAME_SIZE


def _run_mode(args, steps, lanes, run_out, run_in):
    """A run-mode driver's rows: the start and one per step of `steps`."""
    proc = subprocess.Popen([str(rd.DRIVER), str(rd.DATA_ROOT)] + args,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    rows = [proc.stdout.read(run_out * lanes)]
    for step in steps:
        proc.stdin.write(step)
        proc.stdin.flush()
        rows.append(proc.stdout.read(run_out * lanes))
    proc.stdin.close()
    err = proc.stderr.read()
    assert proc.wait() == 0, err
    return rows


def test_a_saved_state_plays_as_the_replayed_one(tmp_path):
    # --save writes the position run mode forks its lanes from; --load starts
    # there without the tape: the same rows, step for step, lane for lane
    recordings = sorted((rd.ROOT / "replays" / "validation").rglob("*.slp"))
    if not rd.available() or not recordings:
        pytest.skip("replay_drive, the extracted data or a recording is missing")
    sizes = json.loads(subprocess.run([str(rd.DRIVER), "--sizes"],
                                      capture_output=True, text=True,
                                      check=True).stdout)
    if not sizes.get("save_load"):
        pytest.skip("this replay_drive has no --save/--load")
    replay = rd.read(recordings[0])
    count = min(900, len(replay["ids"]))
    tape = tmp_path / "tape.bin"
    tape.write_bytes(rd.build_tape(replay, count))
    state = tmp_path / "state.bin"
    lanes, run_out, run_in = 3, sizes["run_out"], sizes["run_in"]
    rng = np.random.default_rng(0)
    steps = [rng.integers(0, 256, run_in * lanes, dtype=np.uint8).tobytes()
             for _ in range(40)]
    replayed = _run_mode([str(tape), str(tmp_path / "a.out"), "--run", str(lanes),
                          "--save", str(state)], steps, lanes, run_out, run_in)
    loaded = _run_mode([str(tape), str(tmp_path / "b.out"), "--load", str(state),
                        "--run", str(lanes)], steps, lanes, run_out, run_in)
    assert state.stat().st_size > 0
    assert replayed == loaded
    # a state this build cannot take is exit code 3, for the caller to replay
    bad = tmp_path / "bad.bin"
    blob = bytearray(state.read_bytes())
    blob[100] ^= 0xFF
    bad.write_bytes(bytes(blob))
    got = subprocess.run([str(rd.DRIVER), str(rd.DATA_ROOT), str(tape),
                          str(tmp_path / "c.out"), "--load", str(bad), "--run", "1"],
                         capture_output=True, input=b"")
    assert got.returncode == 3


def test_a_serving_driver_plays_several_positions_as_run_mode_does(tmp_path):
    # --serve: the game data read once, runs one after another, each run's
    # lanes from several positions (a tape replayed and kept, or its state)
    recordings = sorted((rd.ROOT / "replays" / "validation").rglob("*.slp"))
    if not rd.available() or len(recordings) < 2:
        pytest.skip("replay_drive, the extracted data or recordings are missing")
    sizes = json.loads(subprocess.run([str(rd.DRIVER), "--sizes"],
                                      capture_output=True, text=True,
                                      check=True).stdout)
    if not sizes.get("serve"):
        pytest.skip("this replay_drive has no --serve")
    run_out, run_in = sizes["run_out"], sizes["run_in"]
    tapes = []
    for k, path in enumerate(recordings[:2]):
        replay = rd.read(path)
        tape = tmp_path / ("tape%d.bin" % k)
        tape.write_bytes(rd.build_tape(replay, min(700 + 200 * k, len(replay["ids"]))))
        tapes.append(tape)
    lanes = [2, 3]
    rng = np.random.default_rng(1)
    steps = [rng.integers(0, 256, run_in * sum(lanes), dtype=np.uint8).tobytes()
             for _ in range(30)]
    # each position on its own, in run mode
    alone = []
    at = 0
    for tape, n in zip(tapes, lanes):
        mine = [s[at * run_in:(at + n) * run_in] for s in steps]
        alone.append(_run_mode([str(tape), str(tmp_path / "x.out"), "--run", str(n)],
                               mine, n, run_out, run_in))
        at += n
    proc = subprocess.Popen([str(rd.DRIVER), str(rd.DATA_ROOT), "--serve"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    total = sum(lanes)
    for attempt in range(2):          # the first replays and keeps, the second loads
        groups = ["%d\t%s\t%s\t%s" % (n, tape, tmp_path / ("s%d.bin" % k),
                                      tmp_path / ("o%d.out" % k))
                  for k, (tape, n) in enumerate(zip(tapes, lanes))]
        proc.stdin.write(("run %d\n" % len(groups) + "\n".join(groups) + "\n").encode())
        proc.stdin.flush()
        rows = [proc.stdout.read(run_out * total)]
        for step in steps:
            proc.stdin.write(b"S" + step)
            proc.stdin.flush()
            rows.append(proc.stdout.read(run_out * total))
        proc.stdin.write(b"E")
        proc.stdin.flush()
        for f, row in enumerate(rows):
            assert row[:run_out * lanes[0]] == alone[0][f], (attempt, f)
            assert row[run_out * lanes[0]:] == alone[1][f], (attempt, f)
        assert (tmp_path / "s0.bin").stat().st_size > 0
    proc.stdin.write(b"quit\n")
    proc.stdin.close()
    assert proc.wait(timeout=60) == 0, proc.stderr.read()


def test_run_items_layout_matches_the_driver():
    if not rd.DRIVER.is_file():
        pytest.skip("replay_drive is not built")
    sizes = json.loads(subprocess.run([str(rd.DRIVER), "--sizes"],
                                      capture_output=True, text=True,
                                      check=True).stdout)
    if "run_items" not in sizes:
        pytest.skip("this replay_drive does not publish run mode's items")
    assert sizes["run_items"] == rd.RUN_ITEMS_SIZE


def _with_items(path_env="MSL_TEST_ITEM_RECORDINGS"):
    """Recordings with items out (a projectile, a stage's item): the folder
    the variable names, else replays/validation."""
    import os
    from pathlib import Path
    folder = os.environ.get(path_env)
    root = Path(folder) if folder else rd.ROOT / "replays" / "validation"
    out = []
    for path in sorted(root.rglob("*.slp")):
        replay = rd.read(path)
        items = replay.get("items")
        if items is not None and int(np.asarray(items["count"]).sum()) > 0:
            out.append((path, replay))
        if len(out) >= 2:
            break
    return out


def test_run_mode_publishes_the_items_replay_mode_does(tmp_path):
    # MSL_RUN_ITEMS=1: run mode driven by the recording's own inputs from a
    # position has, every frame, the items replay mode has for the same game
    # - the same items in the same order, every byte - and the fighters' rows
    # it has without the variable. The same game: run mode draws its frame
    # seeds itself and has no stage events, so replay mode is given the
    # seeds run mode reports and no events for those frames (with the
    # recording's own seeds, a stage's random items - Yoshi's Story's Shy
    # Guys - part from the run's on the first draw).
    import os
    if not rd.available():
        pytest.skip("replay_drive or the extracted data is missing")
    sizes = json.loads(subprocess.run([str(rd.DRIVER), "--sizes"],
                                      capture_output=True, text=True,
                                      check=True).stdout)
    if "run_items" not in sizes:
        pytest.skip("this replay_drive does not publish run mode's items")
    games = _with_items()
    if not games:
        pytest.skip("no recording with items here")
    run_out, run_in = sizes["run_out"], sizes["run_in"]
    seen = 0
    for path, replay in games:
        counts = np.asarray(replay["items"]["count"])
        busy = np.nonzero(counts > 0)[0]
        start = max(200, int(busy[len(busy) // 2]) - 60)
        steps = min(240, len(replay["ids"]) - start)
        whole = rd.build_tape(replay, start + steps)
        tape = tmp_path / "tape.bin"
        tape.write_bytes(rd.build_tape(replay, start))
        frames = [whole[rd.CONFIG_SIZE + k * rd.FRAME_SIZE:
                        rd.CONFIG_SIZE + (k + 1) * rd.FRAME_SIZE]
                  for k in range(start, start + steps)]
        head = struct.calcsize("<II4B2f")
        inputs = [f[head:] for f in frames]
        assert all(len(x) == run_in for x in inputs)
        # run mode, with and without its items
        env = dict(os.environ, MSL_RUN_ITEMS="1")
        proc = subprocess.Popen([str(rd.DRIVER), str(rd.DATA_ROOT), str(tape),
                                 str(tmp_path / "a.out"), "--run", "1"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env)
        got = [proc.stdout.read(run_out + rd.RUN_ITEMS_SIZE)]
        for x in inputs:
            proc.stdin.write(x)
            proc.stdin.flush()
            got.append(proc.stdout.read(run_out + rd.RUN_ITEMS_SIZE))
        proc.stdin.close()
        assert proc.wait() == 0, proc.stderr.read()
        # --serve publishes them the same way
        proc = subprocess.Popen([str(rd.DRIVER), str(rd.DATA_ROOT), "--serve"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env)
        proc.stdin.write(("run 1\n1\t%s\t-\t-\n" % tape).encode())
        proc.stdin.flush()
        served = [proc.stdout.read(run_out + rd.RUN_ITEMS_SIZE)]
        for x in inputs:
            proc.stdin.write(b"S" + x)
            proc.stdin.flush()
            served.append(proc.stdout.read(run_out + rd.RUN_ITEMS_SIZE))
        proc.stdin.write(b"Equit\n")
        proc.stdin.close()
        assert proc.wait(timeout=60) == 0, proc.stderr.read()
        assert served == got
        env.pop("MSL_RUN_ITEMS")
        plain = _run_mode([str(tape), str(tmp_path / "b.out"), "--run", "1"],
                          inputs, 1, run_out, run_in)
        # replay mode over the same frames with run mode's seeds, no events
        tail = bytearray(whole)
        for k in range(steps):
            at = rd.CONFIG_SIZE + (start + k) * rd.FRAME_SIZE
            seed = struct.unpack_from("<iI", got[k + 1], 0)[1]
            struct.pack_into("<II4B2f", tail, at, seed, 0, 0, 0, 0, 0, 0.0, 0.0)
        (tmp_path / "whole.bin").write_bytes(bytes(tail))
        subprocess.run([str(rd.DRIVER), str(rd.DATA_ROOT), str(tmp_path / "whole.bin"),
                        str(tmp_path / "whole.out")], check=True, capture_output=True)
        replayed = (tmp_path / "whole.out").read_bytes()
        for k, row in enumerate(got):
            assert row[:run_out] == plain[k], k
            items = rd.run_items(row[run_out:], 0)
            state = rd.frame_state(replayed, start - 1 + k)
            assert struct.unpack_from("<2f", row, 8) == (state["pos_x"][0], state["pos_y"][0]), k
            assert items == state["items"], (path.name, k)
            seen += len(items)
    assert seen > 0


def test_run_followers_layout_matches_the_driver():
    if not rd.DRIVER.is_file():
        pytest.skip("replay_drive is not built")
    sizes = json.loads(subprocess.run([str(rd.DRIVER), "--sizes"],
                                      capture_output=True, text=True,
                                      check=True).stdout)
    if "run_followers" not in sizes:
        pytest.skip("this replay_drive does not publish run mode's followers")
    assert sizes["run_followers"] == rd.RUN_FOLLOWERS_SIZE
    assert struct.calcsize("<" + rd.RUN_PLAYER_FMT) == sizes["run_out"] // 4 - 2


def _with_nana(path_env="MSL_TEST_NANA_RECORDINGS"):
    """Ice Climbers recordings (Nana as a port's follower): the folder the
    variable names, else replays/validation."""
    import os
    from pathlib import Path
    folder = os.environ.get(path_env)
    root = Path(folder) if folder else rd.ROOT / "replays" / "validation"
    out = []
    for path in sorted(p for p in root.rglob("*") if p.suffix in (".slp", ".slpz")):
        replay = rd.read(path)
        if any("f_valid" in p and np.asarray(p["f_valid"]).any()
               for p in replay["players"]):
            out.append((path, replay))
        if len(out) >= 2:
            break
    return out


def _driven(env, tape, inputs, size, tmp_path, serve=False):
    """A run-mode (or --serve) driver's records, one lane: `size` bytes after
    the start and after each of `inputs`."""
    import os
    args = (["--serve"] if serve else
            [str(tape), str(tmp_path / "r.out"), "--run", "1"])
    proc = subprocess.Popen([str(rd.DRIVER), str(rd.DATA_ROOT)] + args,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            env=dict(os.environ, **env))
    if serve:
        proc.stdin.write(("run 1\n1\t%s\t-\t-\n" % tape).encode())
        proc.stdin.flush()
    got = [proc.stdout.read(size)]
    for x in inputs:
        proc.stdin.write((b"S" if serve else b"") + x)
        proc.stdin.flush()
        got.append(proc.stdout.read(size))
    if serve:
        proc.stdin.write(b"Equit\n")
    proc.stdin.close()
    assert proc.wait(timeout=120) == 0, proc.stderr.read()
    return got


def test_run_mode_publishes_nana_as_replay_mode_does(tmp_path):
    # MSL_RUN_FOLLOWERS=1: run mode driven by the recording's own inputs from
    # a position has, every frame, the Nana replay mode has for the same game
    # - present on the same frames, and her action, position, percent,
    # shield, facing and stocks bit for bit - while the fighters' rows (and
    # the items, with MSL_RUN_ITEMS=1 too) stay what they are without it.
    # The same game: run mode draws its own frame seeds (her CPU mimic draws
    # from them), so replay mode is given the seeds run mode reports and no
    # stage events. Stretches start before her first death in the recording,
    # so her absence (asleep until Popo's next stock) is compared too.
    import os
    if not rd.available():
        pytest.skip("replay_drive or the extracted data is missing")
    sizes = json.loads(subprocess.run([str(rd.DRIVER), "--sizes"],
                                      capture_output=True, text=True,
                                      check=True).stdout)
    if "run_followers" not in sizes:
        pytest.skip("this replay_drive does not publish run mode's followers")
    games = _with_nana()
    if not games:
        pytest.skip("no Ice Climbers recording here")
    run_out, run_in = sizes["run_out"], sizes["run_in"]
    items_size, nana_size = rd.RUN_ITEMS_SIZE, rd.RUN_FOLLOWERS_SIZE
    names = (("present", None), ("facing", "facing"), ("stocks", "stocks"),
             ("action_id", "action_id"), ("pos_x", "pos_x"),
             ("pos_y", "pos_y"), ("percent", "percent"),
             ("shield_hp", "shield_hp"))
    seen = {True: 0, False: 0}
    for path, replay in games:
        ic = next(i for i, p in enumerate(replay["players"])
                  if "f_valid" in p and np.asarray(p["f_valid"]).any())
        valid = np.asarray(replay["players"][ic]["f_valid"])
        gone = np.flatnonzero(np.diff(valid.astype(int)) == -1)
        starts = [len(valid) // 2]
        if len(gone):
            starts.insert(0, max(200, int(gone[0]) - 60))
        for start in starts:
            steps = min(300, len(replay["ids"]) - start)
            whole = rd.build_tape(replay, start + steps)
            tape = tmp_path / "tape.bin"
            tape.write_bytes(rd.build_tape(replay, start))
            head = struct.calcsize("<II4B2f")
            inputs = [whole[rd.CONFIG_SIZE + k * rd.FRAME_SIZE + head:
                            rd.CONFIG_SIZE + (k + 1) * rd.FRAME_SIZE]
                      for k in range(start, start + steps)]
            nana = _driven({"MSL_RUN_FOLLOWERS": "1"}, tape, inputs,
                           run_out + nana_size, tmp_path)
            served = _driven({"MSL_RUN_FOLLOWERS": "1"}, tape, inputs,
                             run_out + nana_size, tmp_path, serve=True)
            assert served == nana
            both = _driven({"MSL_RUN_FOLLOWERS": "1", "MSL_RUN_ITEMS": "1"},
                           tape, inputs, run_out + items_size + nana_size,
                           tmp_path)
            items = _driven({"MSL_RUN_ITEMS": "1"}, tape, inputs,
                            run_out + items_size, tmp_path)
            plain = _run_mode([str(tape), str(tmp_path / "b.out"), "--run", "1"],
                              inputs, 1, run_out, run_in)
            tail = bytearray(whole)
            for k in range(steps):
                at = rd.CONFIG_SIZE + (start + k) * rd.FRAME_SIZE
                seed = struct.unpack_from("<iI", nana[k + 1], 0)[1]
                struct.pack_into("<II4B2f", tail, at, seed, 0, 0, 0, 0, 0, 0.0, 0.0)
            (tmp_path / "whole.bin").write_bytes(bytes(tail))
            subprocess.run([str(rd.DRIVER), str(rd.DATA_ROOT), str(tmp_path / "whole.bin"),
                            str(tmp_path / "whole.out")], check=True, capture_output=True)
            replayed = (tmp_path / "whole.out").read_bytes()
            for k, row in enumerate(nana):
                assert row[:run_out] == plain[k], k
                assert both[k] == items[k] + row[run_out:], k
                followers = rd.run_followers(row[run_out:], 0)
                state = rd.frame_state(replayed, start - 1 + k)
                for port in range(4):
                    her = followers[port]
                    assert (her is not None) == bool(state["follower_present"][port]), (path.name, k, port)
                    if her is None:
                        continue
                    for name, key in names[1:]:
                        want = state["follower_" + name][port]
                        assert np.float32(her[key]) == np.float32(want), (path.name, k, port, name)
                    assert her["char_id"] == 11 and her["is_dead"] == 0, (path.name, k)
                seen[followers[ic] is not None] += 1
    assert seen[True] > 0 and seen[False] > 0, seen


def test_recorded_profile_comes_first_and_fitted_ones_follow():
    replay = {"ucf_profile": "ucf:000000"}
    assert rd.candidate_profiles(replay) == (
        "ucf:000000", "ucf10", "ucf084", "ucf074", "vanilla")
    # A recorded profile equal to a fitted one is not tried twice.
    replay = {"ucf_profile": "ucf:111110"}
    assert rd.candidate_profiles(replay) == (
        "ucf:111110", "ucf084", "ucf08", "ucf074", "vanilla")
    assert rd.candidate_profiles({}) == rd.PROFILE_ORDER
    # The sixth field is the absent-code mask; the five-field form has none.
    assert rd.profile_bits("ucf:010113") == (0, 1, 0, 1, 1, 3)
    assert rd.profile_bits("ucf:01011") == (0, 1, 0, 1, 1, 0)
    assert rd.profile_bits("ucf08") == (0, 0, 0, 0, 0, 0)
    assert rd.profile_bits("vanilla") == (0, 0, 0, 0, 0, 7)


def test_recorded_profile_names_the_missing_ucf_codes(monkeypatch):
    # UCF 0.74's set: no tumble fix, the others present, the 312-byte drop.
    _codes(monkeypatch, {0xC20C9A44: b"", 0xC20998A4: bytes(312)})
    assert rd.recorded_profile(b"") == "ucf:000001"
    # Nothing UCF at all.
    _codes(monkeypatch, {0xC216E510: b""})
    assert rd.recorded_profile(b"") == "ucf:000007"
    _codes(monkeypatch, {})
    assert rd.recorded_profile(b"") is None


def test_fitting_decides_part_of_a_held_gate_run(monkeypatch):
    # A lane holds -0.9875 on x for frames 3..8. The console read a raw 80
    # (snapped) for 6..8 only. The fake drive diverges at the first frame
    # whose raw value differs from the console's.
    console = np.array([0, 0, 0, -79, -79, -79, -80, -80, -80, 0])
    c_x = np.where(console != 0, -0.9875, 0.0)
    player = {"raw_cx": None, "c_x": c_x, "c_y": np.zeros(10)}
    replay = {"players": [player]}

    def drive(replay, count, profile):
        return player["raw_c_fit"][0].copy()

    def first_difference(replay, blob):
        wrong = np.nonzero(blob != console)[0]
        return int(wrong[0]) + 1 if len(wrong) else None

    monkeypatch.setattr(rd, "drive", drive)
    monkeypatch.setattr(rd, "first_difference", first_difference)
    blob, flips = rd.drive_fitted(replay, 10, "ucf10")
    assert blob.tolist() == console.tolist()
    assert flips >= 1
    # A recording with raw C-stick bytes has nothing to fit.
    player["raw_cx"] = np.zeros(10)
    monkeypatch.setattr(rd, "drive", lambda replay, count, profile: "blob")
    assert rd.drive_fitted(replay, 10, "ucf10") == ("blob", 0)


def _codes(monkeypatch, codes, frozen=False):
    from tools.validation import admission
    monkeypatch.setattr(admission, "gecko_codes", lambda raw: codes)
    monkeypatch.setattr(admission, "stadium_is_frozen",
                        lambda start, codes: frozen)


def test_stadium_patch_set_decides_the_transformations(monkeypatch):
    start = {"stage": 3}
    _codes(monkeypatch, {}, frozen=True)
    assert rd.stadium_transformations(start, b"") == rd.STADIUM_FROZEN
    # Console and pre-3.18 Slippi: Common/Preload Stadium Transformations.
    _codes(monkeypatch, {0xC21D45EC: b""})
    assert rd.stadium_transformations(start, b"") == rd.STADIUM_PRELOADED
    # Slippi Online 3.18+: the synchronous StadiumFileLoad.
    _codes(monkeypatch, {0xC20165AC: b""})
    assert rd.stadium_transformations(start, b"") == rd.STADIUM_ONLINE_LOADED
    # The online toggle's static byte set: frozen after all.
    toggle = bytes.fromhex("c21d457c000000074800000c4e80002101000000")
    _codes(monkeypatch, {0xC20165AC: b"", 0xC21D457C: toggle})
    assert rd.stadium_transformations(start, b"") == rd.STADIUM_FROZEN
    # Neither patch set: the archive was streamed from the disc.
    _codes(monkeypatch, {})
    assert rd.stadium_transformations(start, b"") is None
    assert rd.supported({"players": [{}, {}], "stage": 3,
                         "stadium": None}) == \
        "stadium-unpatched-transformations"
    # Other stages never transform.
    assert rd.stadium_transformations({"stage": 31}, b"") == rd.STADIUM_FROZEN


def test_recording_that_does_not_start_at_zero_percent_is_not_driven():
    # Every match starts each fighter at 0%; a first row with damage on it
    # did not begin at the match's start.
    base = {"stage": 31, "stadium": 0}
    fresh = [{"percent": np.array([0.0, 3.0])}, {"percent": np.array([0.0])}]
    assert rd.supported(dict(base, players=fresh)) is None
    late = [{"percent": np.array([27.0])}, {"percent": np.array([78.0])}]
    assert rd.supported(dict(base, players=late)) == "not-from-match-start"


def _row(**lanes):
    """One OutFrame row, zero but for the named lanes."""
    values = list(struct.unpack(rd.OUT_FMT, bytes(rd.OUT_SIZE)))
    offsets = {"pos_x": 2, "pos_y": 6, "percent": 10, "shield_hp": 14,
               "action_id": 18, "stocks": 34, "facing": 38,
               "follower_present": 66, "follower_facing": 70,
               "follower_stocks": 74, "item_count": 78,
               "stadium_phase": 79, "stadium_kind": 80,
               "follower_action_id": 81, "follower_pos_x": 85,
               "follower_pos_y": 89, "follower_percent": 93,
               "follower_shield_hp": 97}
    items = lanes.pop("items", [])
    for name, value in lanes.items():
        base = offsets[name]
        if isinstance(value, (list, tuple)):
            values[base:base + len(value)] = value
        else:
            values[base] = value
    for slot, item in enumerate(items):
        base = rd.ITEM_BASE + slot * len(rd.ITEM_NAMES)
        for key, value in item.items():
            values[base + rd.ITEM_NAMES.index(key)] = value
    return struct.pack(rd.OUT_FMT, *values)


def _replay(**extra):
    player = {name: np.zeros(1) for name in
              ("post_x", "post_y", "percent", "shield", "state",
               "stocks_now")}
    player["direction"] = np.full(1, -1.0)
    player["valid"] = np.ones(1, dtype=bool)
    replay = {"players": [player], "items": None, "version": (3, 16, 0)}
    replay.update(extra)
    return replay


def test_nana_is_compared_while_the_recording_has_her():
    replay = _replay()
    player = replay["players"][0]
    player.update({"f_valid": np.ones(1, dtype=bool), "f_x": np.full(1, 5.0),
                   "f_y": np.zeros(1), "f_percent": np.zeros(1),
                   "f_shield": np.zeros(1), "f_state": np.zeros(1),
                   "f_stocks": np.zeros(1), "f_direction": np.full(1, -1.0)})
    same = _row(follower_present=[1, 0, 0, 0], follower_pos_x=[5.0, 0, 0, 0])
    assert rd.frame_diff(replay, same, 0) == []
    moved = _row(follower_present=[1, 0, 0, 0], follower_pos_x=[5.5, 0, 0, 0])
    assert rd.frame_diff(replay, moved, 0) == [
        ("follower.pos_x", 0, 5.5, 5.0)]
    asleep = _row()
    assert rd.frame_diff(replay, asleep, 0) == [
        ("follower.present", 0, 0.0, 1.0)]


def test_items_compare_their_gameplay_lanes():
    items = {name: np.zeros(1) for name in rd.ITEM_COMPARED}
    items["type"] = np.full(1, 99)                 # Peach's turnip
    items["misc"] = np.array([[7, 3, 9, 9]])
    items["instance_id"] = np.zeros(1)
    items["start"] = np.zeros(1, dtype=np.int64)
    items["count"] = np.ones(1, dtype=np.int64)
    replay = _replay(items=items)
    # The turnip's face (xDDB, misc1) is gameplay state; its other misc
    # bytes are not, so they may differ.
    turnip = {"exists": 1, "type": 99, "misc_mask": 0b0010,
              "misc0": 1, "misc1": 3, "misc2": 0, "misc3": 0}
    assert rd.frame_diff(replay, _row(item_count=1, items=[turnip]), 0) == []
    turnip["misc1"] = 4
    assert rd.frame_diff(replay, _row(item_count=1, items=[turnip]), 0) == [
        ("item.misc1", 0, 4.0, 3.0)]
    assert rd.frame_diff(replay, _row(), 0) == [("item.count", -1, 0.0, 1.0)]


def test_stadium_events_are_the_state_after_the_frame():
    replay = _replay(stadium_events=[None, (1, 9), (1, 9), (2, 9)])
    blob = _row(stadium_phase=1, stadium_kind=9) * 4
    assert rd.stadium_diff(replay, blob, 0) is None      # before any event
    assert rd.stadium_diff(replay, blob, 2) is None
    assert rd.stadium_diff(replay, blob, 3) == ((1, 9), (2, 9))


def test_ambiguous_cstick_gates_are_the_only_reconstruction_choice():
    player = {"c_x": np.array([0.0, -0.9875, -0.9875, -1.0, 0.5, 0.9875]),
              "c_y": np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0125])}
    exact = rd.reconstructed_cstick(player, rd.GATE_EXACT)
    snap = rd.reconstructed_cstick(player, rd.GATE_SNAP)
    assert exact[0].tolist() == [0, -79, -79, -80, 40, 79]
    assert snap[0].tolist() == [0, -80, -80, -80, 40, 79]
    # One run per held gate position; the off-axis 0.0125 is not a gate.
    assert rd.cstick_gate_segments(player) == [(1, 2, -1)]


def test_neutral_spawn_is_read_from_the_code_list():
    from tools.validation import admission
    assert not admission.slippi_patches({0xC216E510: b""}) & admission.PATCH_RETAIL_SPAWNS
    assert admission.slippi_patches({0xC21D24FC: b""}) & admission.PATCH_RETAIL_SPAWNS
    assert admission.slippi_patches({}) == 0


def test_wobbling_follows_the_code_list_and_never_stops_the_drive():
    # The core prevents wobbling unless MSL_PATCH_ALLOW_WOBBLING is set, which
    # admission sets for a list without PreventWobbling and native.c for teams.
    from tools.validation import admission
    allow = admission.PATCH_ALLOW_WOBBLING
    assert rd.ALLOW_WOBBLING == allow
    assert rd.recorded_patches({0xC21D24FC: b""}, False) & allow
    assert not rd.recorded_patches({}, False) & allow
    assert rd.recorded_patches({}, True) & allow
    # A PreventWobbling the core does not model is refused by admission; the
    # driver plays it with wobbling allowed rather than not at all.
    for codes in ({0xC20DA9DC: b"", 0xC21D24FC: b""},
                  {0xC208F090: bytes(496), 0xC20DB880: bytes(32),
                   0xC20DBBD4: bytes(32)}):
        with pytest.raises(ValueError):
            admission.slippi_patches(codes)
        assert rd.recorded_patches(codes, False) & allow
    # The other bits are admission's either way.
    assert rd.recorded_patches({0xC21D24FC: b""}, False) & admission.PATCH_RETAIL_SPAWNS


def test_three_hit_prevent_wobbling_starts_the_capture_at_the_grab_timer(monkeypatch):
    # The three-hit version's hook at 0x800DA9DC leaves the grab timer as the
    # captured fighter's first animation frame. Without the Ice Climbers its
    # wobbling limit never applies, and the driver models the hook; with
    # them, admission and the driver refuse it.
    import hashlib
    from tools.validation import admission
    codes, bodies = {}, {}
    for address, (size, _) in admission.LEGACY_PREVENT_WOBBLING_BODIES.items():
        body = bytes([address & 0xFF]) * (size - 12)
        codes[address] = (address.to_bytes(4, "big") + bytes(4) + body +
                          bytes.fromhex("48000000"))
        bodies[address] = (size, hashlib.sha256(body).hexdigest())
    monkeypatch.setattr(admission, "LEGACY_PREVENT_WOBBLING_BODIES", bodies)
    codes[0xC21D24FC] = b""
    legacy = admission.PATCH_LEGACY_CAPTURE_START
    allow = admission.PATCH_ALLOW_WOBBLING
    assert legacy == 1 << 9
    with pytest.raises(ValueError):
        admission.slippi_patches(codes)
    assert admission.slippi_patches(
        codes, allow_unused_legacy_wobble=True) & (legacy | allow) == legacy | allow
    assert rd.recorded_patches(codes, False) & (legacy | allow) == legacy | allow
    assert not rd.legacy_wobbling_refused(codes, False)
    # The Ice Climbers, the later version's hooks beside it, or other bodies.
    assert rd.legacy_wobbling_refused(codes, True)
    assert not rd.recorded_patches(codes, False, True) & legacy
    hook = codes[0xC208F090]
    for changed in ({**codes, 0xC20DB880: bytes(32)},
                    {**codes, 0xC208F090: hook[:-5] + bytes(1) + hook[-4:]}):
        with pytest.raises(ValueError):
            admission.slippi_patches(changed, allow_unused_legacy_wobble=True)
        assert rd.legacy_wobbling_refused(changed, False)
        assert not rd.recorded_patches(changed, False) & legacy
    assert not rd.legacy_wobbling_refused({0xC21D24FC: b""}, True)
    base = {"players": [{}, {}], "stage": 2}
    assert rd.supported(base) is None
    assert rd.supported(dict(base, legacy_wobbling_refused=True)) == \
        "unsupported-prevent-wobbling-patch"


def test_tape_carries_the_high_patch_bits():
    # wire.h MslCoreMatchConfig.slippi_patches is 32 bits wide; so is the
    # tape's, which is followed by the arithmetic byte.
    head = struct.calcsize("<IiiIIf15B")
    bits = (1 << 9) | (1 << 18)
    blob = struct.pack(rd.CONFIG_FMT, *([0] * 21 + [bits, 1] + [0] * 33))
    assert struct.unpack_from("<I", blob, head)[0] == bits
    assert blob[head + 4] == 1
    assert rd.CONFIG_SIZE == 80


def test_rollback_rows_and_a_discarded_tail():
    # Frames 0..4 written in order, then a rollback rewrites 2 and 3.
    ids = np.array([0, 1, 2, 3, 2, 3, 4])
    keep, dropped = rd.finalized_rows(ids)
    assert keep.tolist() == [0, 1, 4, 5, 6] and dropped == 0
    # The game ends mid re-simulation: 3 is rewritten before 4 ever was, so
    # 4's only row is from the discarded timeline.
    ids = np.array([0, 1, 2, 3, 4, 2, 3])
    keep, dropped = rd.finalized_rows(ids)
    assert keep.tolist() == [0, 1, 5, 6] and dropped == 1
    keep, dropped = rd.finalized_rows(np.array([], dtype=np.int32))
    assert len(keep) == 0 and dropped == 0


def test_human_level_byte_reaches_the_tape():
    import struct
    # A minimal raw array: the payload-sizes event, then Game Start.
    start = bytearray(1 + 0x74 + 0x24 * 3 + 1)
    start[0] = 0x36
    for port, level in enumerate((1, 0, 3, 9)):
        start[0x74 + 0x24 * port] = level
    sizes = bytes([0x35, 4, 0x36]) + struct.pack(">H", len(start) - 1)
    body = sizes + bytes(start)
    raw = b"{U\x03raw[$U#l" + struct.pack(">I", len(body)) + body
    assert rd.raw_cpu_levels(raw) == [1, 0, 3, 9]
    assert rd.raw_cpu_levels(b"not a replay") is None
    assert rd.tape_level({"type": "Human", "cpu_level": 0, "human_level": 1}) == 0x81
    assert rd.tape_level({"type": "Human", "cpu_level": 0, "human_level": 0}) == 0
    assert rd.tape_level({"type": "Cpu", "cpu_level": 7, "human_level": 0}) == 7


UCF_074_SLIPPI_3_3 = "replays/validation/dk/Game_A45C27B4D631_20200306T215248.slpz"


def test_ucf_routines_a_slippi_3_3_list_lacks_stay_vanilla():
    """The 3.3 console recording behind the absent UCF routines (and the 3.3
    post-frame bit): UCF 0.74's set, no tumble fix. Exact through the end
    with the list's own profile and slippi_patches bits."""
    from pathlib import Path
    from tools.validation import admission
    from tools.validation.slpz import replay_path_for_peppi
    path = Path(__file__).resolve().parents[1] / UCF_074_SLIPPI_3_3
    if not rd.DRIVER.is_file():
        pytest.skip("replay_drive is not built")
    if not rd.DATA_ROOT.is_dir():
        pytest.skip("no extracted game data (%s)" % rd.DATA_ROOT)
    if path.read_bytes()[:8] == b"version ":
        pytest.skip("the recording is a Git LFS pointer here")
    with replay_path_for_peppi(path) as slp:
        try:
            replay = rd.read(slp)
        except BaseException as error:  # peppi_py panics (a BaseException) on 3.3
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            pytest.skip("this peppi_py cannot read Slippi 3.3 (%s)" %
                        type(error).__name__)
    patches = replay["slippi_patches"]
    assert patches & admission.PATCH_POST_FRAME_AT_MAP
    assert patches & admission.PATCH_UCF_TUMBLE_ABSENT
    assert not patches & (admission.PATCH_UCF_DASHBACK_ABSENT |
                          admission.PATCH_UCF_SHIELD_DROP_ABSENT)
    assert replay["ucf_profile"].endswith("1")
    count = len(replay["ids"])
    blob, _ = rd.drive_arithmetic(replay, count, replay["ucf_profile"])
    first = rd.first_difference(replay, blob)
    assert first is None, rd.frame_diff(replay, blob, first)[:3]
