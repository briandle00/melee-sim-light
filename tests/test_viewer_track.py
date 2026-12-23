"""The viewer track (tools/replay/replay_drive.export_viewer_track) on real
recordings, read from outside the repository by path and skipped when they
are missing, and its effect on the core's output (none)."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
from pathlib import Path

import pytest

from tools.replay import replay_drive as rd


def _external(name: str) -> str:
    """A recording read from outside the repository: found by file name under
    MSL_EXTERNAL_REPLAYS (os.pathsep-separated directories), else the bare name
    (not found: the case skips)."""
    for root in filter(None, os.environ.get("MSL_EXTERNAL_REPLAYS", "").split(os.pathsep)):
        for path in Path(root).rglob(name):
            if path.is_file():
                return str(path)
    return name


# A Final Destination Ice Climbers game (Nana, the background cycle) and a
# Battlefield game (the background switches).
RECORDINGS = [
    (_external("Game_001DBC4B8B63_20210912T165507.slp"),
     "link"),
    (_external("Game_20230311T193835.slp"),
     "fdic"),
    (_external("Game_0019FD43AEAE_20240905T011354.slp"),
     "bf"),
    (_external("Game_20230311T165721.slp"),
     "ps"),
    (_external("Game_0017AB4B0FE7_20061202T042834.slp"),
     "dl"),
    (_external("Game_0017ABDD3478_20241218T234347.slp"),
     "fd"),
]

# Values after [frame, type]; "*" is any count.
ARITY = {"fx": 10, "fxend": 2, "gen": 6, "tint": (4, 9), "charge": 4, "part": 4,
         "pos": 9, "shake": 5, "hide": 3, "ganim": 5, "bg": 3, "fd": 5,
         "gcolor": 2, "bgcolor": 1, "cam": 9,
         "hook": None, "irot": 4, "stadscreen": 2, "bird": 5, "sgen": 7,
         "fdrot": 3, "tex": 4}


def _prerequisites() -> str | None:
    if not rd.DRIVER.is_file():
        return "replay driver not built (%s)" % rd.DRIVER
    if not rd.DATA_ROOT.is_dir():
        return "no extracted game data (%s)" % rd.DATA_ROOT
    return None


def _check_event(event):
    assert isinstance(event, list) and len(event) >= 2
    frame, kind = event[0], event[1]
    assert isinstance(frame, int) and frame >= -123
    assert kind in rd.VIEWER_TRACK_TYPES
    arity = ARITY[kind]
    count = len(event) - 2
    if arity is None:
        # hook: port, sub, then the tip and each link as x, y pairs.
        assert count >= 4 and count % 2 == 0, event
    elif isinstance(arity, tuple):
        assert count in arity, event
    else:
        assert count == arity, event
    if kind in ("fx", "fxend"):
        owner_kind = event[3] if kind == "fx" else event[2]
        assert owner_kind in ("f", "i", "s", "-")


@pytest.mark.parametrize("path,name", RECORDINGS, ids=[n for _, n in RECORDINGS])
def test_viewer_track_schema(tmp_path, path, name):
    reason = _prerequisites()
    if reason:
        pytest.skip(reason)
    if not Path(path).is_file():
        pytest.skip("recording not found: %s" % path)
    out = tmp_path / ("%s.json" % name)
    result = rd.export_viewer_track(path, out)
    data = json.loads(out.read_text())
    assert set(data) == {"version", "sim_build", "exact", "events"}
    assert data["version"] == rd.VIEWER_TRACK_VERSION
    assert isinstance(data["sim_build"], int)
    assert data["exact"] is True
    frames = [event[0] for event in data["events"]]
    assert frames == sorted(frames)
    for event in data["events"]:
        _check_event(event)
    kinds = {event[1] for event in data["events"]}
    assert {"fx", "tint", "cam", "part"} <= kinds
    if name == "fdic":
        assert "fd" in kinds
        # Nana's rows carry sub 1.
        assert any(e[1] == "tint" and e[3] == 1 for e in data["events"])
    if name == "bf":
        assert "bg" in kinds
    texes = [e for e in data["events"] if e[1] == "tex"]
    assert texes, "no texture changes"
    # A slot and a texture, or the reset (slot -1, texture 0).
    for e in texes:
        assert e[4] >= 0 or e[4] == -1 and e[5] == 0, e
    if name == "ps":
        screens = [e for e in data["events"] if e[1] == "stadscreen"]
        # Ready at -123, GO at -39, the ordinary screen at 0.
        assert [e[2] for e in screens if e[0] in (-39, 0)] == [11, 1]
        # A close-up names its player; other screens do not.
        assert all((e[3] >= 0) == (e[2] == 8) for e in screens)
        assert "sgen" in kinds
    if name == "dl":
        assert "bird" in kinds
    if name == "fd":
        assert {"fd", "fdrot", "sgen"} <= kinds
    if name == "link":
        assert {"hook", "irot"} <= kinds
        hooks = [e for e in data["events"] if e[1] == "hook"]
        assert max(len(e) for e in hooks) > 10
    assert result["seconds"] > 0


def test_viewer_track_does_not_change_the_output(tmp_path):
    reason = _prerequisites()
    if reason:
        pytest.skip(reason)
    path = RECORDINGS[1][0]
    if not Path(path).is_file():
        pytest.skip("recording not found: %s" % path)
    replay = rd.read(path)
    count = len(replay["ids"])
    profile = replay.get("ucf_profile") or rd.candidate_profiles(replay)[0]
    tape = tmp_path / "tape.bin"
    tape.write_bytes(rd.build_tape(replay, count, profile))
    digests = []
    for on in (False, True):
        env = dict(os.environ)
        env.pop("MSL_VIEWER_TRACK", None)
        if on:
            env["MSL_VIEWER_TRACK"] = str(tmp_path / "track.jsonl")
        out = tmp_path / ("out%d.bin" % on)
        subprocess.run([str(rd.DRIVER), str(rd.DATA_ROOT), str(tape), str(out)],
                       check=True, capture_output=True, env=env)
        digests.append(hashlib.sha256(out.read_bytes()).hexdigest())
    assert digests[0] == digests[1]
    assert (tmp_path / "track.jsonl").stat().st_size > 0


# A bot game of the 3D gate (public): Fox against Falco.
EVERY_PART_RECORDING = _external("bot-fox_falco.slp")


def test_viewer_track_poses_every_part(tmp_path):
    """With a track the presentation-only parts (ftParts_HeadlessGameplayMask's
    cold ones: Falco's fingers, 41 and 44) are kept live and written in "fj"
    or "fq", as the game posed them."""
    reason = _prerequisites()
    if reason:
        pytest.skip(reason)
    if not Path(EVERY_PART_RECORDING).is_file():
        pytest.skip("recording not found: %s" % EVERY_PART_RECORDING)
    out = tmp_path / "every.json"
    rd.export_viewer_track(EVERY_PART_RECORDING, out)
    data = json.loads(out.read_text())
    assert data["exact"] is True
    parts = set()
    for e in data["events"]:
        if e[1] not in ("fj", "fq") or e[4] != 22:  # Falco
            continue
        width = 9 if e[1] == "fj" else 10
        k = 5
        while k < len(e):
            part, mask = e[k], e[k + 1]
            parts.add(part)
            k += 2 + bin(mask & ((1 << width) - 1)).count("1")
    assert {41, 44} <= parts


# A bot game of the 3D gate (public): Mario against Luigi.
GROUND_IK_RECORDING = _external("bot-mario_luigi.slp")


def _fj_values(events, port, frame, kind="fj"):
    """A fighter's "fj" (or "fh") values as they stand at the end of `frame`."""
    values = {}
    for e in events:
        if e[0] > frame:
            break
        if e[1] != kind or e[2] != port or e[3] != 0:
            continue
        k = 5
        while k < len(e):
            part, mask = e[k], e[k + 1]
            k += 2
            cur = values.setdefault(part, [None] * 9)
            for bit in range(9):
                if mask >> bit & 1:
                    cur[bit] = e[k]
                    k += 1
    return values


def _float(value):
    return struct.unpack(">f", bytes.fromhex(value[2:]))[0]


def test_viewer_track_writes_the_ground_ik_legs(tmp_path):
    """ft_80089B08 (the ground IK) makes a leg's matrices from the turns it
    solves, then puts the animation's turns back without marking the joints
    dirty: the frame draws the solved matrices, and "fj" has the solved turns.
    Game frame 3503 is Mario's first jab frame; the game's own memory of it
    (a capture of this recording) has his knee (part 49) turned 1.90379 about
    z by its matrix while its value is the animation's 2.06012, the other
    knee (55) 2.09269 (value 1.88202), the ankles (51, 57) -0.22175 and
    -0.95459. At 3505, in hitlag, the IK is skipped and the root's move
    dirties the legs: the game draws the animation's turns (49: 1.90853)."""
    reason = _prerequisites()
    if reason:
        pytest.skip(reason)
    if not Path(GROUND_IK_RECORDING).is_file():
        pytest.skip("recording not found: %s" % GROUND_IK_RECORDING)
    out = tmp_path / "legs.json"
    rd.export_viewer_track(GROUND_IK_RECORDING, out)
    data = json.loads(out.read_text())
    assert data["exact"] is True
    jab = _fj_values(data["events"], 0, 3503)
    for part, turn in ((49, 1.90379), (55, 2.09269), (51, -0.22175),
                       (57, -0.95459)):
        assert _float(jab[part][2]) == pytest.approx(turn, abs=1e-4), part
    hitlag = _fj_values(data["events"], 0, 3505)
    assert _float(hitlag[49][2]) == pytest.approx(1.90853, abs=1e-5)


SPAWN_RECORDING = (
    _external("diamond-platinum-142563ab42910bd0b98d7237.slp"))


def test_viewer_track_spawn_correction_sets_the_collision_positions(tmp_path):
    """Slippi playback's spawn correction (RestoreGameFrame.asm, frame -123)
    also copies each player's position into the collision's current and last
    positions (fp+0x6F4, fp+0x70C). Without them Bowser's first EntryStart
    frame (-118) ran its ground collision (ft_800846B0) from the scene's
    spawn and left his y 0x41d584cc, a last place above the game's
    0x41d584cb (x4 + x28 = 26.6 + 0.0898407): his root, the parent of his
    swinging chain (parts 49-50) and the chain carried it for the whole
    match. The game's memory (captures of this public recording) has the
    chain's first link (part 49) turned (0xc03a89c9, 0xbd213fc1, 0xbc85a804)
    after -118 (the simulator had 0xbd213fa7, 0xbc85a7ed), (0xc030ec8d,
    0x3dc4b8e8, 0x3cc2b81d) at game frame 2228 and (0xc03177fe, 0xbda924cc,
    0xbca0d9db) at 3875."""
    reason = _prerequisites()
    if reason:
        pytest.skip(reason)
    if not Path(SPAWN_RECORDING).is_file():
        pytest.skip("recording not found: %s" % SPAWN_RECORDING)
    out = tmp_path / "spawn.json"
    rd.export_viewer_track(SPAWN_RECORDING, out)
    data = json.loads(out.read_text())
    assert data["exact"] is True
    events = sorted(data["events"], key=lambda e: e[0])
    for frame, turn in ((-118, ["0xc03a89c9", "0xbd213fc1", "0xbc85a804"]),
                        (2228, ["0xc030ec8d", "0x3dc4b8e8", "0x3cc2b81d"]),
                        (3875, ["0xc03177fe", "0xbda924cc", "0xbca0d9db"])):
        assert _fj_values(events, 0, frame)[49][:3] == turn, frame


HAT_RECORDING = (
    _external("diamond-platinum-682b9c8403e30c20241b2e76.slp"))


def test_viewer_track_hat_stays_where_the_draw_left_it(tmp_path):
    """Jigglypuff's costume hat root takes her part 6's matrix only when the
    display pass draws her (ftPr_Init_UnkMtxFunc0 under ftDrawCommon_800805C8,
    or the magnifier's or a reflection's ftDrawCommon_80080C28). KO'd at the
    right on diamond-platinum-682b9c84 and rebirthing above the screen from
    game frame 6274, she is drawn by none (ftLib_80086A8C: off the screen and
    not within 15 of it; no magnifier while x221E_b2), so her hat stays where
    it was last drawn and its ribbons swing from there. The game's memory
    (captures of this public recording) has the ribbons' first links (hat
    joints 3 and 7) turned as below at 6275 and 6279; drawing her every
    frame put the hat on the rebirth platform and the ribbons 0.4 rad off.
    (Within 5e-3, not bit for bit: the capture's playback skipped its draw
    every 1001 frames from 1228, which a replay does not record, and the
    ribbons keep a few 1e-4 of that.)"""
    reason = _prerequisites()
    if reason:
        pytest.skip(reason)
    if not Path(HAT_RECORDING).is_file():
        pytest.skip("recording not found: %s" % HAT_RECORDING)
    out = tmp_path / "hat.json"
    rd.export_viewer_track(HAT_RECORDING, out)
    data = json.loads(out.read_text())
    assert data["exact"] is True
    events = sorted(data["events"], key=lambda e: e[0])
    game = {
        6275: {3: ("3ee60dd8", "3f448d4e", "3ab087c0"),
               7: ("bee07c8a", "3f59eff0", "bb15f89a")},
        6279: {3: ("3ee5477b", "3f446647", "3a2d3d3c"),
               7: ("bee05c70", "3f5a02e9", "bad74c53")},
    }
    for frame, joints in game.items():
        hat = _fj_values(events, 0, frame, "fh")
        for joint, turn in joints.items():
            for ours, theirs in zip(hat[joint][:3], turn):
                assert _float(ours) == pytest.approx(
                    _float("0x" + theirs), abs=5e-3), (frame, joint)


def _cam_at(events, frame):
    """The track's camera ("cam") as it stands at the end of `frame`."""
    cam = None
    for e in events:
        if e[0] > frame:
            break
        if e[1] == "cam":
            cam = e
    return cam


def test_viewer_track_camera_starts_on_the_first_frames_target(tmp_path):
    """Slippi playback's spawn correction (RestoreGameFrame.asm, in
    Fighter_procInput on frame -123) takes each player's camera box again and
    calls Camera_CorrectPosition (Camera_8002F3AC): the replay's camera starts
    on frame -123's own target, not easing from the scene bootstrap's. A
    capture of this recording (playback Dolphin, its memory as frame -42
    ended) has the camera's position y 0x425d5a11 and interest y 0x41eda6e0;
    easing from the bootstrap's snap gave the interest 0x41ee058d there, and
    the difference decayed to one ulp that still showed at game frame 167
    (the game's memory 0x41d90646)."""
    reason = _prerequisites()
    if reason:
        pytest.skip(reason)
    if not Path(GROUND_IK_RECORDING).is_file():
        pytest.skip("recording not found: %s" % GROUND_IK_RECORDING)
    out = tmp_path / "camera.json"
    rd.export_viewer_track(GROUND_IK_RECORDING, out)
    data = json.loads(out.read_text())
    assert data["exact"] is True
    events = sorted(data["events"], key=lambda e: e[0])
    # [frame, "cam", eye x, y, z, interest x, y, z, fov, quake x, y]
    first = _cam_at(events, -123)
    assert first[3] == "0x426cd5f8" and first[6] == "0x41f85df9"
    go = _cam_at(events, -42)
    assert go[3] == "0x425d5a11" and go[6] == "0x41eda6e0"
    assert _cam_at(events, 167)[6] == "0x41d90646"


# A bot game of the 3D gate (public): Kirby, who copies Mewtwo, against Mewtwo.
COPY_HAT_RECORDING = _external("bot-kirby_shadow.slp")


def _fp_turns(events, port, frame):
    """A fighter's swinging parts' turns ("fp" x, y, z) as they stand at the
    end of `frame`."""
    turns = {}
    for e in events:
        if e[0] > frame:
            break
        if e[1] != "fp" or e[2] != port or e[3] != 0:
            continue
        k = 5
        while k < len(e):
            part, mask = e[k], e[k + 1]
            k += 2
            cur = turns.setdefault(part, [None] * 9)
            for bit in range(9):
                if mask >> bit & 1:
                    cur[bit] = e[k]
                    k += 1
    return {part: v[:3] for part, v in turns.items()}


def test_viewer_track_swings_kirbys_copy_hat_tail_as_the_game(tmp_path):
    """Kirby's Mewtwo hat hangs its tail on cold accessory parts 28-34
    (ftKb_SpecialN_800F10D4 -> ftParts_800753D4), and ftCo_8009D81C marks
    the chain's root (28) flags_b0. Retail keeps that bit in the part's
    FighterBone: while a motion blends (Wait, 6 frames) ftAnim_8006FE9C and
    then ftAnim_8006FF74 put the links after the root to the animation
    skeleton's values every frame before the chain is solved, and leave the
    root alone. The cold parts had no pose node to hold the bit, so the root
    was blended too, and the tail drifted from the game's in every Wait and
    Shadow Ball charge (up to 7e-4 rad). A capture of this recording (playback
    Dolphin, its memory as game frames 665 and 924 ended) has these turns."""
    reason = _prerequisites()
    if reason:
        pytest.skip(reason)
    if not Path(COPY_HAT_RECORDING).is_file():
        pytest.skip("recording not found: %s" % COPY_HAT_RECORDING)
    out = tmp_path / "hat.json"
    rd.export_viewer_track(COPY_HAT_RECORDING, out)
    data = json.loads(out.read_text())
    assert data["exact"] is True
    events = sorted(data["events"], key=lambda e: e[0])
    game = {
        665: {28: ["0xc0398f37", "0x3e1b5f11", "0xb880c5bb"],
              29: ["0xbe6862d8", "0xbe0ce053", "0xb747ff6c"],
              30: ["0xbe661643", "0xbe0f9152", "0x3689d7b0"],
              31: ["0xbe64588d", "0xbe12b83e", "0x375f3d16"],
              32: ["0xbe624f9e", "0xbe15e148", "0xb69f4ab1"],
              33: ["0xbe60ec8b", "0xbe18e19e", "0x38a2eeee"]},
        924: {28: ["0xc02c8d00", "0x3e8e5de3", "0x3d0ec770"],
              29: ["0xbd61d3ab", "0xbe85db05", "0x3c823354"],
              30: ["0xbda42a09", "0xbe83959a", "0x3c90cde4"],
              31: ["0xbdf34dda", "0xbe79aa73", "0x3cc0dd6b"],
              32: ["0xbe2ea741", "0xbe596f60", "0x3d13dff4"],
              33: ["0xbe6c911f", "0xbe126398", "0x3d653467"]},
    }
    for frame, parts in game.items():
        turns = _fp_turns(events, 0, frame)
        for part, bits in parts.items():
            assert turns[part] == bits, (frame, part)
