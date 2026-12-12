"""Decision 25: a battery reading pauses a run; mains resumes it; 10 minutes on battery or < 50% charge stops it."""

from __future__ import annotations

from eval import power
from eval.power import PauseLog, Power, parse, wait_for_mains
from eval.run_eval import check_registration_004
from eval.run_eval import main as run_eval_main


class Laptop:
    """A fake laptop: a list of readings, one per poll, on a virtual clock that advances only by sleep()."""

    def __init__(self, readings: list[Power]) -> None:
        self.readings = list(readings)
        self.now = 0.0
        self.reads = 0
        self.said: list[str] = []

    def read(self) -> Power:
        self.reads += 1
        return self.readings.pop(0) if len(self.readings) > 1 else self.readings[0]

    def sleep(self, s: float) -> None:
        self.now += s
        if self.now > 86_400:  # a day of virtual time: the rule never decided (keeps a broken rule from hanging)
            raise AssertionError("the battery rule waited forever")

    def clock(self) -> float:
        return self.now

    def wait(self, log: PauseLog | None = None, **kw: float) -> tuple[str | None, PauseLog]:
        log = log or PauseLog()
        reason = wait_for_mains(self.read, self.sleep, self.clock, log, say=self.said.append, **kw)
        return reason, log


MAINS = Power(False, 100)


def bat(charge: int | None = 90) -> Power:
    return Power(True, charge)


def test_on_mains_goes_on_at_once_without_sleeping() -> None:
    laptop = Laptop([MAINS])
    reason, log = laptop.wait()
    assert reason is None
    assert laptop.now == 0.0
    assert log.pauses == 0
    assert laptop.said == []


def test_battery_pauses_then_mains_resumes() -> None:
    laptop = Laptop([bat(), bat(), bat(), MAINS])
    reason, log = laptop.wait()
    assert reason is None
    assert log.pauses == 1
    assert log.paused_seconds == 3 * power.POLL_S
    assert laptop.said[0].startswith("paused: on battery (90% charge)")
    assert laptop.said[-1] == "resumed: mains back after 45 s"


def test_battery_exactly_ten_minutes_still_waits() -> None:
    polls = int(power.MAX_BATTERY_S / power.POLL_S)  # 40 polls = 600 s
    laptop = Laptop([bat()] * (polls + 1) + [MAINS])
    reason, log = laptop.wait()
    assert reason is None, "600 s is not MORE than 10 minutes"
    assert log.paused_seconds == power.MAX_BATTERY_S + power.POLL_S


def test_battery_more_than_ten_minutes_stops() -> None:
    laptop = Laptop([bat()])
    reason, log = laptop.wait()
    assert reason is not None
    assert "more than 600 s" in reason
    assert power.MAX_BATTERY_S < laptop.now <= power.MAX_BATTERY_S + power.POLL_S
    assert laptop.said[-1].startswith("stopped: on battery for")
    assert log.pauses == 1


def test_low_charge_at_the_first_reading_stops_without_waiting() -> None:
    laptop = Laptop([bat(49)])
    reason, log = laptop.wait()
    assert reason is not None
    assert "49%" in reason
    assert laptop.now == 0.0
    assert log.pauses == 0


def test_fifty_percent_is_not_below_fifty() -> None:
    laptop = Laptop([bat(50), MAINS])
    reason, _ = laptop.wait()
    assert reason is None


def test_charge_falling_below_fifty_while_paused_stops() -> None:
    laptop = Laptop([bat(55), bat(52), bat(49)])
    reason, log = laptop.wait()
    assert reason is not None
    assert "49%" in reason
    assert laptop.now == 2 * power.POLL_S
    assert log.paused_seconds == 2 * power.POLL_S


def test_low_charge_on_mains_is_not_a_stop() -> None:
    laptop = Laptop([Power(False, 20)])
    reason, _ = laptop.wait()
    assert reason is None


def test_unknown_charge_on_battery_still_waits_and_times_out() -> None:
    laptop = Laptop([bat(None)])
    reason, _ = laptop.wait()
    assert reason is not None
    assert "more than" in reason
    assert "charge unknown" in laptop.said[0]


def test_the_ten_minutes_are_per_stretch_not_per_run() -> None:
    log = PauseLog()
    for _ in range(3):  # three 9-minute stretches in one run: each resumes
        laptop = Laptop([bat()] * 36 + [MAINS])
        reason, log = laptop.wait(log)
        assert reason is None
    assert log.pauses == 3
    assert log.paused_seconds == 3 * 36 * power.POLL_S  # 540 s each


def test_events_are_kept_for_the_report() -> None:
    laptop = Laptop([bat(), MAINS])
    _, log = laptop.wait()
    assert log.events == laptop.said


def test_parse_windows_answers() -> None:
    assert parse("1 87\r\n") == Power(True, 87)
    assert parse("2 100") == Power(False, 100)
    assert parse("") == Power(False, None), "no battery at all counts as mains"
    assert parse("1") == Power(True, None)
    assert parse("1 n/a") == Power(True, None)


def test_old_flag_name_still_means_the_new_rule(monkeypatch, tmp_path) -> None:
    seen = {}

    def fake_run(case_set, mode, name, assumptions, classifier, pause):
        seen["pause"] = pause
        return tmp_path / "r.md"

    monkeypatch.setattr("eval.run_eval.run", fake_run)
    monkeypatch.setattr("eval.run_eval.ROOT", tmp_path)
    for flag in ("--pause-on-battery", "--stop-on-battery"):
        seen.clear()
        assert run_eval_main(["--set", "eval/calls_dev.toml", flag]) == 0
        assert seen["pause"] is True
    seen.clear()
    run_eval_main(["--set", "eval/calls_dev.toml"])
    assert seen["pause"] is False


def test_registration_004_scores_the_owner_set_only_as_frozen() -> None:
    import pytest

    check_registration_004("owner-004", "extractive", "live", [])  # the registered way: goes on
    check_registration_004("dev-001", "live", "off", ["anything"])  # other sets: not this rule's business
    for mode, clf in (("extractive", "off"), ("live", "live"), ("live", "off")):
        with pytest.raises(SystemExit, match="--mode extractive --classifier live"):
            check_registration_004("owner-004", mode, clf, [])
    with pytest.raises(SystemExit, match="freeze is broken"):
        check_registration_004("owner-004", "extractive", "live", ["src/voicedesk/dialog.py changed"])
