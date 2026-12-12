"""Every eval number quoted in the README and the site drafts traces to a saved report; nothing is left unfinished."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
DRAFTS = sorted((ROOT / "docs" / "pending-integration").glob("*.md"))
PUBLIC = [README, ROOT / "SECURITY.md", ROOT / "docs" / "VIDEO_SCRIPT.md", *DRAFTS]
REPORT_LINK = re.compile(r"eval/reports/([\w.-]+)\.md")
UNFINISHED = re.compile(
    r"\b(?:TODO|TBD|Lorem|coming soon)\b|YOUR-[A-Z]+|<!-- s20:|RESULTS-SENTENCE|SEALED-RESULTS|BUSINESS-CASE", re.I
)


def linked_reports(text: str) -> list[str]:
    return sorted(set(REPORT_LINK.findall(text)))


def metric_strings(summary: dict) -> list[str]:
    """The k/n of each rate mark and the hard counts, exactly as a document must quote them."""
    keys = ("M1", "M2", "M2b", "M6", "M7", "E1", "E1b", "E2", "E3")  # E: registration 002
    return [f"{summary[m]['k']}/{summary[m]['n']}" for m in keys if m in summary and summary[m]["n"]]


@pytest.mark.parametrize("path", PUBLIC, ids=lambda p: p.name)
def test_public_documents_exist_and_are_finished(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert not UNFINISHED.search(text), UNFINISHED.search(text)


def test_readme_links_only_reports_that_exist() -> None:
    names = linked_reports(README.read_text(encoding="utf-8"))
    assert names, "the README cites no eval report"
    for name in names:
        assert (ROOT / "eval" / "reports" / f"{name}.md").exists(), name
        assert (ROOT / "eval" / "reports" / f"{name}.json").exists(), name


@pytest.mark.parametrize("path", [README, *DRAFTS], ids=lambda p: p.name)
def test_quoted_rates_match_the_cited_report(path: Path) -> None:
    """A document that cites a sealed report quotes its k/n values (M1, M2, M2b, M6, M7 and registration 002's E1,
    E1b, E2, E3)."""
    text = path.read_text(encoding="utf-8")
    for name in linked_reports(text):
        if not name.startswith(("sealed", "emergency", "owner")):
            continue
        summary = json.loads((ROOT / "eval" / "reports" / f"{name}.json").read_text(encoding="utf-8"))["summary"]
        for value in metric_strings(summary):
            assert value in text, f"{path.name} cites {name} but does not quote {value}"


CASE_STUDY = ROOT / "docs" / "pending-integration" / "case-study-draft.md"
NOT_READY = re.compile(r"not ready for deployment", re.I)


def emergency_recall_met(reports: Path = ROOT / "eval" / "reports") -> bool:
    """True once a held-out emergency report (not a retired dev run) shows E1 met."""
    for path in sorted(reports.glob("emergency-*.json")):
        if "-retired-dev-" in path.name:
            continue
        summary = json.loads(path.read_text(encoding="utf-8"))["summary"]
        if summary.get("E1", {}).get("pass"):
            return True
    return False


# Set only on the owner's word. Emergency-003 met E1 (16/16), but on calls the fail-safe code was written knowing,
# with 50% false alarms, so the banner stays until the owner decides.
OWNER_CLEARED_FOR_DEPLOYMENT = False


def documents_with_banner() -> list[Path]:
    """The README, and the case-study draft where it exists: the public snapshot leaves the site drafts out
    (scripts/export_public.py), so there the README alone carries the checks."""
    return [README, *([CASE_STUDY] if CASE_STUDY.exists() else [])]


def test_the_private_repository_has_the_case_study_draft() -> None:
    if (ROOT / "STATUS.md").exists():  # the private working repository; the snapshot drops both
        assert CASE_STUDY.exists()


def test_emergency_003_met_recall_and_is_the_only_held_out_pass() -> None:
    assert emergency_recall_met()
    assert not emergency_recall_met_in("emergency-002-extractive-2026-12-08.json")


def emergency_recall_met_in(name: str) -> bool:
    summary = json.loads((ROOT / "eval" / "reports" / name).read_text(encoding="utf-8"))["summary"]
    return bool(summary.get("E1", {}).get("pass"))


def test_not_ready_for_deployment_until_emergency_recall_meets_its_mark() -> None:
    """Registration 003 and the owner (2026-12-08): the README and the case study say "not ready for deployment" and
    show the 5/14 result until a sealed set meets emergency recall, and after that until the owner clears it."""
    if emergency_recall_met() and OWNER_CLEARED_FOR_DEPLOYMENT:
        pytest.skip("emergency recall met on a sealed set and the owner cleared the banner")
    for path in documents_with_banner():
        text = path.read_text(encoding="utf-8")
        assert NOT_READY.search(text[:2500]), f"{path.name}: 'not ready for deployment' must be near the top"
        assert "5/14" in text, f"{path.name} must show the 5/14 emergency result"


OWNER_REPORT = "owner-004-extractive-classifier-2026-12-12"


def test_owner_set_result_is_reported_as_scored() -> None:
    """Decision 26: the owner's set met recall but missed E4, and the README and case study say both."""
    summary = json.loads((ROOT / "eval" / "reports" / f"{OWNER_REPORT}.json").read_text(encoding="utf-8"))["summary"]
    assert summary["E1"]["pass"] is True
    assert summary["E4"]["pass"] is False and summary["E4"]["count"] == 1
    for path in documents_with_banner():
        text = path.read_text(encoding="utf-8")
        assert f"eval/reports/{OWNER_REPORT}.md" in text, path.name
        assert "1 of 30" in text, f"{path.name} must show the E4 miss"


AUTHORSHIP = "drafted with a separate AI chat"
OLD_AUTHORSHIP = re.compile(r"owner-written|owner wrote|owner's own set|I wrote the final set|format check only", re.I)


def test_owner_set_authorship_label_is_the_corrected_one() -> None:
    """Decision 28: the owner's set was drafted with a separate AI chat and reviewed by the owner. Every public
    wording says so, with the blind-spot caveat, and none still calls it owner-written."""
    public = [*documents_with_banner(), ROOT / "explorer" / "streamlit_app.py", ROOT / "docs" / "VIDEO_SCRIPT.md"]
    for path in public:
        text = " ".join(path.read_text(encoding="utf-8").split())
        assert not OLD_AUTHORSHIP.search(text), f"{path.name} still has the old authorship wording"
        assert AUTHORSHIP in text, f"{path.name} must give the corrected authorship label"
        assert "blind spots" in text, f"{path.name} must give the AI-drafted-set caveat"


def test_video_script_is_first_person() -> None:
    text = (ROOT / "docs" / "VIDEO_SCRIPT.md").read_text(encoding="utf-8")
    spoken = "\n".join(line for line in text.splitlines() if line.startswith(">"))
    assert re.search(r"\bI\b", spoken)
    assert not re.search(r"\b(?:we|our)\b", spoken, re.I)
