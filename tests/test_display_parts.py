"""The display-pass joint table (src/melee/ft/ftdisplayparts.c, tools/data/display_parts.py)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tools.data import display_parts as dp

TABLE = Path(dp.OUT)


def _table() -> dict[str, str]:
    return dict(re.findall(r'\{ "(\w+\.dat)", "([01]+)" \}', TABLE.read_text(encoding="utf-8")))


def test_display_parts_table_is_the_models_own():
    """The committed table is what the costume models give (regenerated from data/raw)."""
    raw = dp.ROOT / "data" / "raw"
    if not (raw / "PlFeNr.dat").is_file():
        pytest.skip("no extracted game data (%s)" % raw)
    assert dp.main(["--check"]) == 0


def test_display_parts_capes():
    """Roy's cape chains end in joints with no mesh and no envelope (parts 50, 55, 60): the display pass
    leaves their matrices; Marth's end in envelope joints (48, 53, 58). The viewer's own list of drawn and
    envelope-weighted joints (its Skeleton drawables) gives the same strings for every kind's normal costume."""
    t = _table()
    roy, marth = t["PlFeNr.dat"], t["PlMsNr.dat"]
    assert [roy[p] for p in (47, 48, 49, 50, 52, 53, 54, 55, 57, 58, 59, 60)] == list("111011101110")
    assert [marth[p] for p in (45, 46, 47, 48, 50, 51, 52, 53, 55, 56, 57, 58)] == list("1" * 12)


def test_display_parts_every_kind():
    """Every kind's normal costume is in the table, and every costume of a kind has the same joint count."""
    t = _table()
    for code in dp.KINDS:
        assert "Pl%sNr.dat" % code in t, code
        sizes = {len(v) for k, v in t.items() if re.fullmatch(r"Pl%s[A-Z][a-z]\.dat" % code, k)}
        assert len(sizes) == 1, (code, sizes)
