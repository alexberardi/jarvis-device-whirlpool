# jarvis-device-whirlpool

Whirlpool washer and dryer support for [Jarvis Automation](https://github.com/alexberardi/jarvis-server).
Read-only: Whirlpool has no public API, and its cloud offers no remote start for these machines yet.

- **Devices**: your washer and dryer appear in the app with their state (idle, running, paused,
  delayed, complete, error), time left and door.
- **Voice**: while a machine runs, Jarvis knows "the dryer is running, done around 3:40 PM"
  (needs the household's ambient context setting).
- **Cycle done**: an `appliance.finished` signal when a cycle completes, so you can say
  "tell me when the dryer is done" or set up a signal automation.

## Setup

1. Set the machines up in the Whirlpool app (US account, Whirlpool brand).
2. Install the package on a node from Pantry.
3. Enter your Whirlpool account email and password in the node's integration settings.

## How it works

Uses [whirlpool-sixth-sense](https://github.com/abmantis/whirlpool-sixth-sense) 1.3.0, the
unofficial library behind Home Assistant's Whirlpool integration. It logs in like the Whirlpool
app does, so Whirlpool can break it at any time. 1.3.0 is the last release that runs on Python
below 3.14 and supports the older HTTP backend only (checked with WTW8127LC / WGD8127LC);
appliances on Whirlpool's newer AWS IoT backend are not found.

The `whirlpool_laundry` agent polls every 60 seconds. After a failed login it waits 30 minutes
before sending the password again, since Whirlpool locks accounts after repeated failures.

A cycle that finishes and is unloaded within one poll is missed (the machine goes straight from
running to idle).

## License

Apache-2.0
