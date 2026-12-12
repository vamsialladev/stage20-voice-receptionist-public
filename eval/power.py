"""The battery rule for long eval runs (decision 25).

A battery reading PAUSES the run between calls. The run resumes by itself when mains power returns. It stops only if
the laptop stays on battery for more than ``MAX_BATTERY_S`` (10 minutes) in one stretch, or if the charge falls below
``MIN_CHARGE`` (50%) while on battery. A call that has started always finishes; the check runs before each call, so a
pause never lands inside a measured call and latency numbers are not affected.

The rule is a pure function of three injected callables (read, sleep, clock), so tests drive it with a fake laptop.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field

MAX_BATTERY_S = 600.0
MIN_CHARGE = 50
POLL_S = 15.0


@dataclass(frozen=True)
class Power:
    on_battery: bool
    charge: int | None = None  # percent; None when Windows gives no number


@dataclass
class PauseLog:
    """What the rule did during one run (goes into the report's meta)."""

    pauses: int = 0
    paused_seconds: float = 0.0
    events: list[str] = field(default_factory=list)


def wait_for_mains(
    read: Callable[[], Power],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    log: PauseLog,
    *,
    max_battery_s: float = MAX_BATTERY_S,
    min_charge: int = MIN_CHARGE,
    poll_s: float = POLL_S,
    say: Callable[[str], None] = print,
) -> str | None:
    """Block while on battery. Returns None to go on (mains now), or the reason to stop."""
    p = read()
    if not p.on_battery:
        return None
    if p.charge is not None and p.charge < min_charge:
        return stop(log, f"on battery at {p.charge}% charge (below {min_charge}%)", say)
    started = clock()
    log.pauses += 1
    note(log, f"paused: on battery ({charge_text(p)}); waiting for mains", say)
    while True:
        sleep(poll_s)
        p = read()
        waited = clock() - started
        if not p.on_battery:
            log.paused_seconds += waited
            note(log, f"resumed: mains back after {waited:.0f} s", say)
            return None
        if p.charge is not None and p.charge < min_charge:
            log.paused_seconds += waited
            return stop(log, f"on battery at {p.charge}% charge (below {min_charge}%) after {waited:.0f} s", say)
        if waited > max_battery_s:
            log.paused_seconds += waited
            return stop(log, f"on battery for {waited:.0f} s (more than {max_battery_s:.0f} s)", say)


def note(log: PauseLog, text: str, say: Callable[[str], None]) -> None:
    log.events.append(text)
    say(text)


def stop(log: PauseLog, reason: str, say: Callable[[str], None]) -> str:
    note(log, f"stopped: {reason}", say)
    return reason


def charge_text(p: Power) -> str:
    return f"{p.charge}% charge" if p.charge is not None else "charge unknown"


def parse(stdout: str) -> Power:
    """Parses "<BatteryStatus> <EstimatedChargeRemaining>". Status 1 = discharging (on battery). Anything else, or
    no battery at all, counts as mains."""
    parts = stdout.split()
    on_battery = bool(parts) and parts[0] == "1"
    charge = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    return Power(on_battery, charge)


def read_power() -> Power:  # pragma: no cover - asks Windows
    query = (
        "$b = Get-CimInstance Win32_Battery | Select-Object -First 1; "
        "if ($b) { '' + $b.BatteryStatus + ' ' + $b.EstimatedChargeRemaining }"
    )
    try:
        out = subprocess.run(  # noqa: S603 - fixed command, no input
            ["powershell", "-NoProfile", "-Command", query],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return Power(False)
    return parse(out.stdout)


def wait_on_laptop(log: PauseLog) -> str | None:  # pragma: no cover - real laptop
    return wait_for_mains(read_power, time.sleep, time.monotonic, log)
