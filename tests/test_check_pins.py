from __future__ import annotations

import hashlib
from pathlib import Path

from scripts import check_pins


def _repo(tmp_path: Path, body: bytes = b"marks") -> Path:
    (tmp_path / "eval").mkdir()
    (tmp_path / "eval" / "preregistration.md").write_bytes(body)
    digest = hashlib.sha256(b"marks").hexdigest()
    (tmp_path / "eval" / "pins.sha256").write_text(f"{digest}  eval/preregistration.md\n", encoding="utf-8")
    return tmp_path


def test_real_repo_passes() -> None:
    assert check_pins.main() == 0


def test_unchanged_pin_passes(tmp_path: Path) -> None:
    assert check_pins.main(_repo(tmp_path)) == 0


def test_changed_preregistration_fails(tmp_path: Path) -> None:
    root = _repo(tmp_path, body=b"marks lowered")
    assert any("changed" in p for p in check_pins.check_pins(root))
    assert check_pins.main(root) == 1


def test_missing_pins_file_fails(tmp_path: Path) -> None:
    assert check_pins.check_pins(tmp_path) == ["eval/pins.sha256 is missing"]


def test_missing_pinned_file_fails(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "eval" / "preregistration.md").unlink()
    assert check_pins.check_pins(root) == ["pinned file missing: eval/preregistration.md"]


def test_malformed_pin_line_fails(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "eval" / "pins.sha256").write_text("not a hash line\n", encoding="utf-8")
    assert "not '<sha256>  <path>'" in check_pins.check_pins(root)[0]


def test_empty_pins_fails(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "eval" / "pins.sha256").write_text("# nothing\n", encoding="utf-8")
    assert check_pins.check_pins(root) == ["eval/pins.sha256 pins nothing"]


def test_heldout_file_in_tree_fails(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "data").mkdir()
    (root / "data" / "calls_heldout.jsonl").write_text("{}", encoding="utf-8")
    assert check_pins.heldout_files(root) == ["data/calls_heldout.jsonl"]
    assert check_pins.main(root) == 1


def test_malformed_sealed_file_fails(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "eval" / "sealed.sha256").write_text("abc  x\n", encoding="utf-8")
    assert check_pins.check_sealed(root)
