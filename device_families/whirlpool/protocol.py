"""Whirlpool washer/dryer device protocol (cloud, read-only)."""

from __future__ import annotations

from typing import Any

from jarvis_command_sdk import (
    DeviceControlResult,
    DiscoveredDevice,
    IJarvisButton,
    IJarvisDeviceProtocol,
    IJarvisSecret,
    JarvisSecret,
)

from whirlpool_shared.client import read_laundry


def whirlpool_secrets() -> list[IJarvisSecret]:
    return [
        JarvisSecret("WHIRLPOOL_USERNAME", "Email of your Whirlpool app account", "integration", "string",
                     is_sensitive=False, required=True, friendly_name="Whirlpool email"),
        JarvisSecret("WHIRLPOOL_PASSWORD", "Password of your Whirlpool app account", "integration", "string",
                     is_sensitive=True, required=True, friendly_name="Whirlpool password"),
    ]


class WhirlpoolProtocol(IJarvisDeviceProtocol):
    """Whirlpool washers and dryers through the Whirlpool app's cloud."""

    protocol_name: str = "whirlpool"
    friendly_name: str = "Whirlpool laundry"
    supported_domains: list[str] = ["washer", "dryer"]
    connection_type: str = "cloud"
    setup_guide: str = """## Whirlpool laundry

Shows your Whirlpool washer and dryer (state, time left, door) and tells Jarvis when a cycle
finishes.

1. Set the machines up in the Whirlpool app first.
2. Enter the email and password of that Whirlpool account.

Read-only: Whirlpool offers no remote start for these machines yet."""

    @property
    def required_secrets(self) -> list[IJarvisSecret]:
        return whirlpool_secrets()

    @property
    def supported_actions(self) -> list[IJarvisButton]:
        return []  # read-only

    async def discover(self, timeout: float = 10.0) -> list[DiscoveredDevice]:
        return [
            DiscoveredDevice(
                entity_id=s.entity_id, name=s.name, domain=s.domain, protocol=self.protocol_name,
                manufacturer="Whirlpool", model=s.model, cloud_id=s.said, is_controllable=False,
            )
            for s in await read_laundry()
        ]

    async def control(self, device: DiscoveredDevice, action: str,
                      params: dict[str, Any] | None = None) -> DeviceControlResult:
        return DeviceControlResult(success=False, entity_id=device.entity_id, action=action,
                                   error="Whirlpool laundry is read-only")

    async def get_state(self, device: DiscoveredDevice) -> dict[str, Any]:
        try:
            statuses = await read_laundry()
        except Exception as e:
            return {"error": str(e)}
        for s in statuses:
            if s.said == device.cloud_id:
                return {"state": s.state, "online": s.online, "door_open": s.door_open,
                        "remaining_minutes": s.remaining_minutes}
        return {"error": "Appliance not found in the Whirlpool account"}
