"""Read-only access to the Whirlpool cloud through whirlpool-sixth-sense 1.3.0 (HTTP backend).

1.3.0 is the last release that runs on Python < 3.14; newer AWS IoT appliances need 2.x.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import aiohttp
from jarvis_command_sdk import IJarvisSecret, JarvisSecret, JarvisStorage
from whirlpool.appliancesmanager import AppliancesManager
from whirlpool.auth import AccountLockedError, Auth
from whirlpool.backendselector import BackendSelector
from whirlpool.types import Brand, Region

_storage = JarvisStorage("whirlpool")

# Every sidecar call runs in a fresh event loop, so no session survives between calls; the
# library's token dict does, so a call refreshes a token instead of logging in with the password.
_auth_cache: dict = {}
# After a failed login, wait before sending the password again: Whirlpool locks the account (423).
_LOGIN_BACKOFF_S = 1800
_login_blocked_until = 0.0

# MachineState names (washer and dryer share them) -> our state.
_STATES = {
    "Standby": "idle", "Setting": "idle", "Cancelled": "idle",
    "DelayCountdownMode": "delayed", "DelayPause": "delayed", "SmartDelay": "delayed",
    "Pause": "paused", "SmartGridPause": "paused",
    "RunningMainCycle": "running", "RunningPostCycle": "running",
    "Complete": "complete",
    "Exceptions": "error", "PowerFailure": "error", "HardStopOrError": "error",
}


@dataclass
class LaundryStatus:
    said: str
    name: str
    domain: str  # "washer" | "dryer"
    model: str
    online: bool
    state: str  # idle | delayed | paused | running | complete | error | unknown
    door_open: bool | None
    remaining_minutes: int | None

    @property
    def entity_id(self) -> str:
        return f"{self.domain}.{slugify(self.name) or slugify(self.said)}"


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def whirlpool_secrets() -> list[IJarvisSecret]:
    return [
        JarvisSecret("WHIRLPOOL_USERNAME", "Email of your Whirlpool app account", "integration", "string",
                     is_sensitive=False, required=True, friendly_name="Whirlpool email"),
        JarvisSecret("WHIRLPOOL_PASSWORD", "Password of your Whirlpool app account", "integration", "string",
                     is_sensitive=True, required=True, friendly_name="Whirlpool password"),
    ]


def credentials() -> tuple[str | None, str | None]:
    return (_storage.get_secret("WHIRLPOOL_USERNAME", scope="integration"),
            _storage.get_secret("WHIRLPOOL_PASSWORD", scope="integration"))


def status_of(domain: str, appliance) -> LaundryStatus:
    st = appliance.get_machine_state()
    state = _STATES.get(st.name, "unknown") if st is not None else "unknown"
    # Idle machines report the selected cycle's full length, not time left.
    remaining = appliance.get_time_remaining() if state in ("running", "paused", "delayed") else None
    return LaundryStatus(
        said=appliance.said, name=appliance.name or domain.title(), domain=domain,
        model=appliance.appliance_info.model_number or "", online=bool(appliance.get_online()),
        state=state, door_open=appliance.get_door_open(),
        remaining_minutes=None if remaining is None else remaining // 60,
    )


async def read_laundry() -> list[LaundryStatus]:
    """The account's washers and dryers with their current state. Raises on a failure."""
    global _login_blocked_until
    username, password = credentials()
    if not username or not password:
        raise ValueError("Whirlpool username and password are not configured")

    async with aiohttp.ClientSession() as session:
        # shortcut: Whirlpool brand, US region only; add brand/region settings for Maytag/KitchenAid/EU accounts.
        selector = BackendSelector(Brand.Whirlpool, Region.US)
        auth = Auth(selector, username, password, session)
        auth._auth_dict = dict(_auth_cache)  # 1.3.0 has no public way to restore tokens
        try:
            if not auth.is_access_token_valid():
                if time.monotonic() < _login_blocked_until:
                    raise RuntimeError("Whirlpool login failed recently; waiting before trying again")
                try:
                    ok = await auth.do_auth()
                except AccountLockedError:
                    ok = False
                if not ok:
                    _login_blocked_until = time.monotonic() + _LOGIN_BACKOFF_S
                    raise RuntimeError("Whirlpool login failed (check the username and password)")

            manager = AppliancesManager(selector, auth, session)
            if not await manager.fetch_appliances():
                raise RuntimeError("Could not list Whirlpool appliances")
            out = []
            for domain, appliances in (("washer", manager.washers), ("dryer", manager.dryers)):
                for appliance in appliances:
                    if await appliance.fetch_data():
                        out.append(status_of(domain, appliance))
            return out
        finally:
            _auth_cache.clear()
            _auth_cache.update(auth._auth_dict)
