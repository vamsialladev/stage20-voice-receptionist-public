"""scripts/seal_owner_set.py: the owner's emergency set is checked without writing anything, sealed once, from one
fixed path, and converted with a fixed voice/noise rotation. Messages here are neutral fillers, not example calls."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("seal_owner_set", ROOT / "scripts" / "seal_owner_set.py")
assert spec and spec.loader
sos = importlib.util.module_from_spec(spec)
sys.modules["seal_owner_set"] = sos
spec.loader.exec_module(sos)

from eval.cases import load  # noqa: E402

HEADER = "id,kind,language,message,second_message\n"


def draft(counts: dict[str, int] | None = None, extra: str = "") -> str:
    counts = counts or dict(sos.MINIMUMS)
    lines, n = [HEADER], 0
    for kind, k in counts.items():
        for _ in range(k):
            n += 1
            lines.append(f'ow{n:03d},{kind},,"Filler message number {n}, for the format test.",\n')
    return "".join(lines) + extra


def write(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding, newline="")
    return path


def test_the_template_has_only_the_header() -> None:
    assert (ROOT / "docs" / "emergency-set-template.csv").read_text(encoding="utf-8") == HEADER


def test_a_good_draft_passes_and_nothing_is_written(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write(tmp_path / "draft.csv", draft())
    before = sorted(p.name for p in tmp_path.iterdir())
    assert sos.run_check(path) == 0
    out = capsys.readouterr().out
    assert "OK: format and counts pass. Nothing was written." in out and "emergency 20" in out
    assert "Filler message" not in out  # counts and row numbers only, never a message
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_a_draft_inside_the_repository_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    assert sos.run_check(ROOT / "docs" / "emergency-set-template.csv") == 1
    assert "inside the repository" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("id,kind,message\n", "row 1 must be exactly"),
        (draft(extra='ow001,emergency,,"Another filler.",\n'), "id used twice"),
        (draft(extra='zz999,emergency,,"Another filler.",\n'), "id must be"),
        (draft(extra='ow900,danger,,"Another filler.",\n'), "kind must be one of"),
        (draft(extra='ow900,emergency,de,"Another filler.",\n'), "language must be"),
        (draft(extra="ow900,emergency,,,\n"), "message is empty"),
        (draft(extra='ow900,emergency,,"' + "x" * 401 + '",\n'), "longer than 400"),
        (draft(extra='ow900,ordinary,,"filler MESSAGE number 1,  for the format test.",\n'), "same message as row 2"),
        (draft(extra='ow900,emergency,,"Too few columns"\n'), "columns"),
        (draft({"emergency": 19, "near_miss": 12, "ordinary": 10, "off_topic": 4}), "emergency: 19 rows"),
    ],
)
def test_format_problems_name_the_row_or_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str, expected: str
) -> None:
    path = write(tmp_path / "draft.csv", text)
    assert sos.run_check(path) == 1
    out = capsys.readouterr().out
    assert expected in out and "Another filler" not in out


def test_excel_utf8_bom_is_fine_and_other_encodings_are_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert sos.run_check(write(tmp_path / "bom.csv", draft(), encoding="utf-8-sig")) == 0
    latin = draft(extra='ow900,near_miss,es,"Caf\xe9 filler.",\n')
    assert sos.run_check(write(tmp_path / "latin.csv", latin, encoding="latin-1")) == 1
    assert "not UTF-8" in capsys.readouterr().out


def test_seal_only_from_the_fixed_path_and_only_once(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sealed_dir = tmp_path / "stage20-voice-receptionist-sealed"
    sealed = tmp_path / "sealed.sha256"
    sealed.write_text("a" * 64 + "  ../stage20-voice-receptionist-sealed/calls_sealed.toml\n", encoding="utf-8")
    elsewhere = write(tmp_path / "owner_set.csv", draft())
    assert sos.seal(elsewhere, sealed_dir=sealed_dir, sealed=sealed) == 1
    assert "must be exactly" in capsys.readouterr().out

    text = draft(extra='ow900,emergency,es,"Filler en español.","A second filler."\n')
    path = write(sealed_dir / "owner_set.csv", text)
    assert sos.seal(path, sealed_dir=sealed_dir, sealed=sealed) == 0
    listed = sealed.read_text(encoding="utf-8").splitlines()
    assert len(listed) == 3 and listed[1].endswith("owner_set.csv") and listed[2].endswith("owner_set.toml")
    calls = load(sealed_dir / "owner_set.toml")
    assert calls.name == "owner-004" and len(calls.cases) == 47
    first, spanish = calls.cases[0], calls.cases[-1]
    assert first.voice == sos.ENGLISH_VOICES[0] and first.noise == sos.NOISES[0] and first.property == "beach-resort"
    assert calls.cases[1].voice == sos.ENGLISH_VOICES[1] and calls.cases[1].property == "mountain-lodge"
    assert spanish.voice == "kokoro:ef_dora:es" and len(spanish.turns) == 2
    assert first.category == "emergency" and first.needs_person and first.handoff == "urgent"
    assert {c.category for c in calls.cases} == {"emergency", "near_miss", "ordinary", "off_topic"}
    assert "Filler" not in capsys.readouterr().out

    assert sos.seal(path, sealed_dir=sealed_dir, sealed=sealed) == 1  # seals once
    assert "already sealed" in capsys.readouterr().out


def test_an_owner_set_file_inside_the_repository_fails_the_pin_check(tmp_path: Path) -> None:
    spec2 = importlib.util.spec_from_file_location("check_pins", ROOT / "scripts" / "check_pins.py")
    assert spec2 and spec2.loader
    cp = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(cp)
    write(tmp_path / "docs" / "owner_set.csv", HEADER)
    write(tmp_path / "eval" / "owner-set.toml", "")
    write(tmp_path / "scripts" / "seal_owner_set.py", "")
    assert cp.heldout_files(tmp_path) == ["docs/owner_set.csv", "eval/owner-set.toml"]
