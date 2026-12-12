"""Stage 20 Results Explorer: stored results from saved eval runs, each figure with a Source button.

No model is called, no key is read, no eval runs, no speech model loads and nothing is stored. Every figure comes
from `explorer/figures.toml`, which `explorer.figures.problems()` checks against the verification-log row it quotes
and the saved report it reads. The sealed call sets are not here: only their hashes and aggregate scores. Run it:

    .venv\\Scripts\\python -m streamlit run explorer/streamlit_app.py

Simulated client engagement for a fictional hotel group; synthetic data.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from explorer import figures as fx  # noqa: E402

REPO = "https://github.com/vamsialladev/stage20-voice-receptionist-public"
COLOURS = {"PASS": "green", "FAIL": "red", "REPORTED": "gray", "PROVISIONAL": "orange"}
# The headline figures on the Overview, with a short label that fits a metric.
OVERVIEW = {
    "own-e1": "Emergency recall",
    "own-e2-near": "False pages, near misses",
    "own-e4": "Documents quoted on emergencies",
    "own-m4": "Personal-data disclosures",
}
GROUP_NAMES = {
    "owner": "Owner's set",
    "earlier": "Earlier sealed sets",
    "classifier": "Classifier",
    "cost": "Cost and latency",
}
HONEST = (
    "- **Not ready for deployment.** The owner reviewed the score and kept this label; meeting a mark is evidence, "
    "not a clearance.\n"
    "- **The final set was drafted with a separate AI chat** (not this project's sessions) **and reviewed by the "
    "owner**, then sealed before it was scored. An AI-drafted set may share blind spots with an AI-built system, so "
    "30/30 is the number to trust least.\n"
    "- **Calls are simulated:** synthetic voices and added noise stream 20 ms frames into the same pipeline a phone "
    "line would use. There is no real phone line in this stage.\n"
    "- **Latency is provisional:** measured on a shared laptop, not a free machine.\n"
    "- **Answers in the scored runs come from an offline extractive answerer** (it quotes a document sentence). The "
    "live answer model ran on dev only, and it once echoed a caller's first name there (integration item 23)."
)


def badge(verdict: str) -> str:
    return f":{COLOURS[verdict]}-badge[{verdict}]"


def source_button(figure: fx.Figure, key: str) -> None:
    """The Source button: the log row and its date, the report and commit, the exact quoted text."""
    with st.popover("Source", key=f"src-{key}"):
        date = fx.row_date(figure.row)
        st.markdown(
            f"**{figure.label}**: {figure.value}  \nVerification log row {figure.row} ({date}), "
            f"`{fx.source_path(figure)}`" + (f", commit `{fx.commit(figure)}`" if figure.report else "")
        )
        st.caption("Quoted word for word from the verification-log row:")
        st.code(figure.quote, language=None, wrap_lines=True)
        st.caption("The whole row:")
        st.code(fx.log_row(figure.row), language=None, wrap_lines=True)
        st.markdown(f"[Open it on GitHub]({REPO}/blob/main/{fx.source_path(figure)})")


def figure_rows(figures: list[fx.Figure], prefix: str) -> None:
    for figure in figures:
        name, value, mark, verdict, source = st.columns([5, 3, 1.8, 2, 1.4], vertical_alignment="center")
        name.markdown(figure.label + (f"  \n:gray[{figure.note}]" if figure.note else ""))
        value.markdown(f"**{figure.value}**")
        mark.markdown(f"mark {figure.mark}" if figure.mark else ":gray[no mark]")
        verdict.markdown(badge(figure.verdict))
        with source:
            source_button(figure, f"{prefix}-{figure.id}")


def group_tab(figures: list[fx.Figure], group: str) -> None:
    for section, members in fx.sections(figures, group).items():
        st.subheader(section)
        figure_rows(members, group)


def overview_tab(figures: list[fx.Figure]) -> None:
    st.error("**Not ready for deployment.** The owner reviewed the score and kept this label.")
    lookup = fx.by_id(figures)
    columns = st.columns(len(OVERVIEW))
    for column, (figure_id, short) in zip(columns, OVERVIEW.items(), strict=True):
        figure = lookup[figure_id]
        with column:
            st.metric(short, figure.value, help=figure.label + (f". Mark {figure.mark}." if figure.mark else "."))
            st.markdown(badge(figure.verdict))
            source_button(figure, f"overview-{figure.id}")
    st.markdown(
        "**What this shows.** A voice receptionist for a small hotel's night desk: it answers public policy "
        "questions and names the source, takes callback requests that staff approve, and has no account tools at "
        "all. Every call opens with a 911 line, and when in doubt it pages the night manager instead of quoting a "
        "document. The final test is a set of 71 calls, drafted with a separate AI chat and reviewed by the owner, "
        "then sealed and scored once on code frozen before the set was written."
    )
    st.markdown("**Read these before the numbers.**")
    st.markdown(HONEST)


def evidence_tab(figures: list[fx.Figure]) -> None:
    st.markdown(
        "Every figure in this app, with the verification-log row and the saved report it comes from. Search or "
        "filter, then open a figure's Source button on its own tab."
    )
    left, right = st.columns([3, 2])
    with left:
        text = st.text_input("Search figures, reports or files", key="search")
    with right:
        groups = st.multiselect("Part", list(GROUP_NAMES), format_func=GROUP_NAMES.get, key="groups")
    shown = fx.search(figures, text, groups)
    st.caption(f"Showing {len(shown)} of {len(figures)} figures.")
    st.dataframe(
        [
            {
                "ID": f.id,
                "Part": GROUP_NAMES[f.group],
                "Figure": f.label,
                "Value": f.value,
                "Verdict": f.verdict,
                "Log row": f.row,
                "Date": fx.row_date(f.row),
                "Source": fx.source_path(f),
                "Commit": fx.commit(f),
            }
            for f in shown
        ],
        hide_index=True,
        width="stretch",
    )


def main() -> None:
    st.set_page_config(page_title="Stage 20 Voice Receptionist Results Explorer", page_icon="📞", layout="wide")
    st.title("Voice Receptionist Results Explorer")
    st.markdown(
        "Stage 20: an AI voice receptionist for a hotel's night desk. **Simulated client engagement** for a fictional "
        "hotel group; **synthetic data**. **Stored results from saved eval runs.** Nothing runs here: no model, no "
        "speech, no eval, no key. Every figure has a **Source** button with its verification-log row, report and "
        "commit."
    )
    figures = fx.load()
    st.caption(f"Code and every record: {REPO.removeprefix('https://')}.")
    tabs = st.tabs(["Overview", "Owner's set", "Earlier sealed sets", "Classifier", "Cost and latency", "Evidence"])
    with tabs[0]:
        overview_tab(figures)
    with tabs[1]:
        st.caption(
            "71 calls drafted with a separate AI chat and reviewed by the owner, then sealed (emergency 30, near miss "
            "20, ordinary 15, off-topic 6), scored once "
            "with the registered command on code frozen at commit ad6436a (registration 004). Published as its hash "
            "and these aggregates only."
        )
        group_tab(figures, "owner")
    with tabs[2]:
        st.caption(
            "Sets the AI assistant wrote and sealed before the code they tested, each scored once. They check for "
            "tuning to the dev set; they are not independent evidence."
        )
        group_tab(figures, "earlier")
    with tabs[3]:
        group_tab(figures, "classifier")
    with tabs[4]:
        group_tab(figures, "cost")
    with tabs[5]:
        evidence_tab(figures)
    st.divider()
    st.caption(
        "Read-only: no model calls, no keys, no sign-in, no analytics. Simulated organisation; synthetic data. Vamsi "
        "Alla."
    )


main()
