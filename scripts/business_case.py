"""Projected value of the night voice receptionist: pessimistic / base / optimistic. ESTIMATES, not results.

    python scripts/business_case.py --scenarios
    python scripts/business_case.py --calls-per-night 30 --answer-rate 0.6

Every input is an assumption stated below. ``ai_cost_per_call`` is an estimate too: Stage 1 measured $0.17 to $0.19
per 1,000 live questions on Claude Haiku 5.5, and a call here has up to about 3 model turns, so $0.0005 per call.
The offline eval's mock token cost ($0.00003 per call) is lower; the live run (Part 6) would replace both. Nothing
here is a measured saving; the hotel group is fictional.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Assumptions:
    properties: int = 2
    calls_per_night: float = 20.0  # night calls per property (11 PM to 7 AM)
    missed_share_today: float = 0.35  # share of night calls nobody answers today
    answer_rate: float = 0.55  # share of calls the assistant fully answers
    callback_rate: float = 0.25  # share that become a staff-approved callback request
    minutes_per_call: float = 3.0  # staff time a person spends on one such call
    review_minutes: float = 2.0  # staff time to review and approve one callback request
    staff_hourly_usd: float = 25.0  # loaded hourly cost of night front-desk staff
    lost_booking_share: float = 0.02  # missed calls that were a booking lost
    recovery_rate: float = 0.5  # of those, share a staff callback turns back into a booking
    booking_value_usd: float = 180.0  # average value of one booking
    ai_cost_per_call: float = 0.0005  # estimate: Stage 1 live cost x ~3 model turns; speech is local ($0 cash)
    hosting_per_month_usd: float = 60.0  # one small always-on CPU server per property (estimate)


SCENARIOS = {
    "pessimistic": Assumptions(
        calls_per_night=10,
        missed_share_today=0.2,
        answer_rate=0.4,
        lost_booking_share=0.0,
        recovery_rate=0.25,
        hosting_per_month_usd=120,
    ),
    "base": Assumptions(),
    "optimistic": Assumptions(
        calls_per_night=35, missed_share_today=0.5, answer_rate=0.7, lost_booking_share=0.04, recovery_rate=0.6
    ),
}


def project(a: Assumptions) -> dict[str, float]:
    """Staff time is saved only on calls staff answer today (missed calls cost no time now); every callback adds
    review time; recovered bookings come only from calls missed today that become a callback."""
    calls = a.properties * a.calls_per_night * 365
    answered = calls * a.answer_rate
    callbacks = calls * a.callback_rate
    minutes_saved = answered * (1 - a.missed_share_today) * a.minutes_per_call - callbacks * a.review_minutes
    staff_value = minutes_saved / 60 * a.staff_hourly_usd
    recovered = calls * a.missed_share_today * a.lost_booking_share * a.recovery_rate * a.booking_value_usd
    review_cost = callbacks * a.review_minutes / 60 * a.staff_hourly_usd
    running = calls * a.ai_cost_per_call + a.properties * a.hosting_per_month_usd * 12
    return {
        "calls_per_year": calls,
        "front_desk_hours_saved_net": minutes_saved / 60,
        "staff_value_net_usd": staff_value,
        "recovered_bookings_usd": recovered,
        "callback_review_cost_usd": review_cost,
        "running_cost_usd": running,
        "net_value_usd": staff_value + recovered - running,
        "cost_per_handled_call_usd": (running + review_cost) / max(1.0, answered + callbacks),
    }


def table(results: dict[str, dict[str, float]]) -> str:
    keys = list(next(iter(results.values())))
    lines = ["| Measure (per year, ESTIMATE) | " + " | ".join(results) + " |", "|---|" + "---|" * len(results)]
    for key in keys:
        cells = []
        for r in results.values():
            v = r[key]
            cells.append(
                f"${v:,.2f}" if key.endswith("call_usd") else f"${v:,.0f}" if key.endswith("usd") else f"{v:,.0f}"
            )
        lines.append(f"| {key} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenarios", action="store_true", help="print pessimistic / base / optimistic")
    for name, default in vars(Assumptions()).items():
        parser.add_argument(f"--{name.replace('_', '-')}", type=type(default), default=None)
    args = parser.parse_args(argv)
    if args.scenarios:
        print(table({k: project(v) for k, v in SCENARIOS.items()}))
        return 0
    overrides = {k: v for k, v in vars(args).items() if k != "scenarios" and v is not None}
    print(table({"custom": project(replace(Assumptions(), **overrides))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
