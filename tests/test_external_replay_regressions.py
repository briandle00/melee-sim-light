"""Recordings each fix made replay exactly, read from outside the repository.

No replay is committed. tests/fixtures/external_replays.json names each one
by its SHA-256 and the path it was found at. A recording is looked up at that
path, then by file name under MSL_EXTERNAL_REPLAYS (os.pathsep-separated
directories). A recording that is not found, a driver that is not built, or
game data that is not extracted skips the case.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
from pathlib import Path

import pytest

from tools.replay import replay_drive as rd

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "tests/fixtures/external_replays.json").read_text())


def _locate(entry) -> Path | None:
    candidates = [Path(entry["path"])]
    name = Path(entry["path"]).name
    for root in filter(None, os.environ.get("MSL_EXTERNAL_REPLAYS", "").split(os.pathsep)):
        candidates += list(Path(root).rglob(name))
    for path in candidates:
        if path.is_file() and \
                hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]:
            return path
    return None


def _prerequisites() -> str | None:
    if not rd.DRIVER.is_file():
        return "replay driver not built (%s)" % rd.DRIVER
    if not rd.DATA_ROOT.is_dir():
        return "no extracted game data (%s)" % rd.DATA_ROOT
    return None


@pytest.mark.parametrize(
    "entry", MANIFEST,
    ids=["%s-%s" % (e["fix"], e["sha256"][:8]) for e in MANIFEST])
def test_recording_replays_exactly(entry):
    reason = _prerequisites()
    if reason:
        pytest.skip(reason)
    path = _locate(entry)
    if path is None:
        pytest.skip("recording %s not found" % entry["sha256"][:12])
    replay = rd.read(path)
    assert rd.supported(replay) is None
    count = len(replay["ids"])
    own = replay.get("ucf_profile")
    first = None
    for profile in ([own] if own else rd.candidate_profiles(replay)):
        blob, _ = rd.drive_arithmetic(replay, count, profile)
        first = rd.first_difference(replay, blob)
        if first is None:
            break
    assert first is None, (
        "%s first differs at frame %d: %s" %
        (entry["fix"], int(replay["ids"][first]),
         rd.frame_diff(replay, blob, first)[:3]))


def test_slippi_playbacks_spawn_correction_is_not_the_live_games():
    """A recording is written by the live game; Slippi playback alone
    corrects each spawn on the first frame (-123, Playback/Core/
    RestoreGameFrame.asm), copying the position into the collision's current
    and last positions. Live, the collision stays where the fighter's
    creation left it (ft_80082A68 looks for a floor from 10 above to 10
    below the spawn and, finding none, leaves it 10 below), so on Fountain
    of Dreams Fox's first EntryStart collision (-118, ft_800846B0) steps the
    10.04 up in two halves and lands his y on 0x41a85c00, as recorded; from
    the corrected spawn it is one step and 0x41a85bff, the entry's own sum."""
    reason = _prerequisites()
    if reason:
        pytest.skip(reason)
    entry = next(e for e in MANIFEST if e["fix"] == "live_game_first_frame"
                 and e["path"].endswith("Game_20260830T085101_322.slp"))
    path = _locate(entry)
    if path is None:
        pytest.skip("recording %s not found" % entry["sha256"][:12])
    replay = rd.read(path)
    index = [int(frame) for frame in replay["ids"]].index(-118)
    profile = replay.get("ucf_profile") or rd.candidate_profiles(replay)[0]
    live = rd.drive(replay, index + 1, profile)
    assert rd.first_difference(replay, live) is None
    replay["slippi_playback"] = True
    played = rd.drive(replay, index + 1, profile)
    y = rd.frame_state(played, index)["pos_y"][0]
    assert struct.pack("<f", y) == struct.pack("<I", 0x41a85bff)
    assert rd.first_difference(replay, played) == index
