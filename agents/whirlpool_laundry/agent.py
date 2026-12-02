"""Polls the Whirlpool washer and dryer and reports them on the Signal Bus.

- appliance.state: one line per machine for Jarvis's ambient context ("The Dryer is running,
  done around 3:40 PM."); a blank summary when idle or done, so nothing renders.
- appliance.finished: when a machine goes from running/paused to complete. Watches and signal
  automations react to it ("tell me when the dryer is done").
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from jarvis_command_sdk import AgentSchedule, IJarvisAgent, IJarvisSecret, JarvisSignals

from whirlpool_shared.client import LaundryStatus, credentials, read_laundry, whirlpool_secrets

_signals = JarvisSignals("whirlpool_laundry")
_ACTIVE = ("running", "paused", "delayed")
_FINISHED_TTL_S = 3 * 3600


def _clock(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def state_summary(s: LaundryStatus, now: datetime) -> str:
    """The ambient line for a machine ("" renders nothing)."""
    left = s.remaining_minutes
    if s.state == "running" and left is not None:
        # Rounded to 5 minutes so the line (and the signal) doesn't change every poll.
        end = now + timedelta(minutes=left)
        end = end.replace(second=0, microsecond=0) + timedelta(minutes=(5 - end.minute % 5) % 5)
        return f"The {s.name} is running, done around {_clock(end)}."
    if s.state == "running":
        return f"The {s.name} is running."
    if s.state == "paused":
        return f"The {s.name} is paused" + (f" with about {left} minutes left." if left is not None else ".")
    if s.state == "delayed":
        return f"The {s.name} is set for a delayed start."
    if s.state == "error":
        return f"The {s.name} reports an error."
    return ""


def finished(prev: str | None, now_state: str) -> bool:
    return prev in _ACTIVE and now_state == "complete"


class WhirlpoolLaundryAgent(IJarvisAgent):
    def __init__(self) -> None:
        self._last_state: dict[str, str] = {}  # said -> state; empty after a restart (no alert then)
        self._last_summary: dict[str, str] = {}
        self._context: dict[str, Any] = {}

    @property
    def name(self) -> str:
        return "whirlpool_laundry"

    @property
    def description(self) -> str:
        return "Watches the Whirlpool washer and dryer and reports when a cycle finishes"

    @property
    def schedule(self) -> AgentSchedule:
        return AgentSchedule(interval_seconds=60, run_on_startup=True)

    @property
    def required_secrets(self) -> list[IJarvisSecret]:
        return whirlpool_secrets()

    @property
    def include_in_context(self) -> bool:
        return False  # the prompt reads appliance.state signals instead

    def get_context_data(self) -> dict[str, Any]:
        return self._context

    async def run(self) -> None:
        if not all(credentials()):
            return  # not set up yet: not a failure
        statuses = await read_laundry()
        now = datetime.now().astimezone()
        for s in statuses:
            self._report(s, now)
            self._last_state[s.said] = s.state
        self._context = {s.name: s.state for s in statuses}

    def _report(self, s: LaundryStatus, now: datetime) -> None:
        summary = state_summary(s, now)
        if summary != self._last_summary.get(s.said):
            ttl = (s.remaining_minutes or 0) * 60 + 900 if s.state == "running" else 6 * 3600
            tag = _signals.emit(kind="appliance.state", source_key=f"whirlpool:{s.said}:state", subject=s.name,
                          summary=summary, facts={"appliance": s.name, "domain": s.domain,
                                                  "entity_id": s.entity_id, "state": s.state},
                          ttl_seconds=ttl)
            if tag == "ok":  # otherwise retried next run
                self._last_summary[s.said] = summary
        if finished(self._last_state.get(s.said), s.state):
            _signals.emit(kind="appliance.finished", source_key=f"whirlpool:{s.said}:finished", subject=s.name,
                          summary=f"The {s.name} finished at {_clock(now)}.",
                          facts={"appliance": s.name, "domain": s.domain, "entity_id": s.entity_id,
                                 "finished_at": now.astimezone(timezone.utc).isoformat(timespec="seconds")},
                          ttl_seconds=_FINISHED_TTL_S)

