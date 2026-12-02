import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

import agents.whirlpool_laundry.agent as agent_mod
import whirlpool_shared.client as client
from agents.whirlpool_laundry.agent import WhirlpoolLaundryAgent, finished, state_summary
from device_families.whirlpool.protocol import WhirlpoolProtocol
from whirlpool_shared.client import LaundryStatus, status_of

NOW = datetime(2026, 12, 1, 14, 2)


def laundry(state="running", left=38, name="Dryer", domain="dryer"):
    return LaundryStatus(said="SAID1", name=name, domain=domain, model="WGD8127LC", online=True,
                         state=state, door_open=False, remaining_minutes=left)


def test_state_summary():
    assert state_summary(laundry(left=38), NOW) == "The Dryer is running, done around 2:40 PM."
    assert state_summary(laundry(left=None), NOW) == "The Dryer is running."
    assert state_summary(laundry("paused", 12), NOW) == "The Dryer is paused with about 12 minutes left."
    assert state_summary(laundry("idle"), NOW) == ""
    assert state_summary(laundry("complete"), NOW) == ""


def test_finished_only_from_an_active_cycle():
    assert finished("running", "complete")
    assert finished("paused", "complete")
    assert not finished(None, "complete")  # first poll after a restart
    assert not finished("complete", "complete")
    assert not finished("idle", "complete")


def test_status_maps_library_values():
    a = SimpleNamespace(said="S", name="Washer", appliance_info=SimpleNamespace(model_number="WTW8127LC"),
                        get_machine_state=lambda: SimpleNamespace(name="RunningMainCycle"),
                        get_time_remaining=lambda: 3180, get_online=lambda: True, get_door_open=lambda: False)
    s = status_of("washer", a)
    assert (s.state, s.remaining_minutes, s.entity_id, s.model) == ("running", 53, "washer.washer", "WTW8127LC")
    a.get_machine_state = lambda: SimpleNamespace(name="Standby")
    assert status_of("washer", a).remaining_minutes is None  # idle: the cycle's length, not time left


class FakeSignals:
    def __init__(self):
        self.sent = []

    def emit(self, **kw):
        self.sent.append(kw)
        return "ok"


@pytest.fixture
def signals(monkeypatch):
    fake = FakeSignals()
    monkeypatch.setattr(agent_mod, "_signals", fake)
    return fake


def run_with(monkeypatch, agent, statuses):
    monkeypatch.setattr(agent_mod, "credentials", lambda: ("u", "p"))

    async def fake_read():
        return statuses
    monkeypatch.setattr(agent_mod, "read_laundry", fake_read)
    asyncio.run(agent.run())


def test_agent_emits_finished_once_and_state_on_change(monkeypatch, signals):
    agent = WhirlpoolLaundryAgent()
    run_with(monkeypatch, agent, [laundry("running", 38)])
    run_with(monkeypatch, agent, [laundry("running", 38)])  # same line: no re-emit
    run_with(monkeypatch, agent, [laundry("complete", 0)])
    run_with(monkeypatch, agent, [laundry("complete", 0)])
    kinds = [s["kind"] for s in signals.sent]
    assert kinds == ["appliance.state", "appliance.state", "appliance.finished"]
    done = signals.sent[-1]
    assert done["facts"]["appliance"] == "Dryer" and done["facts"]["entity_id"] == "dryer.dryer"
    assert signals.sent[1]["summary"] == ""  # complete clears the ambient line


def test_protocol_state_and_discovery(monkeypatch):
    async def fake_read():
        return [laundry("running", 20)]
    import device_families.whirlpool.protocol as proto
    monkeypatch.setattr(proto, "read_laundry", fake_read)
    p = WhirlpoolProtocol()
    [dev] = asyncio.run(p.discover())
    assert (dev.domain, dev.cloud_id, dev.is_controllable) == ("dryer", "SAID1", False)
    assert asyncio.run(p.get_state(dev))["remaining_minutes"] == 20
    assert not asyncio.run(p.control(dev, "turn_on")).success


def test_failed_login_backs_off(monkeypatch):
    calls = []

    class FakeAuth:
        def __init__(self, *a):
            self._auth_dict = {}

        def is_access_token_valid(self):
            return False

        async def do_auth(self):
            calls.append(1)
            return False

    monkeypatch.setattr(client, "credentials", lambda: ("u", "p"))
    monkeypatch.setattr(client, "Auth", FakeAuth)
    monkeypatch.setattr(client, "_login_blocked_until", 0.0)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            asyncio.run(client.read_laundry())
    assert len(calls) == 1  # the second call doesn't send the password again


def test_agent_without_credentials_does_nothing(monkeypatch, signals):
    monkeypatch.setattr(agent_mod, "credentials", lambda: (None, None))
    asyncio.run(WhirlpoolLaundryAgent().run())
    assert signals.sent == []
