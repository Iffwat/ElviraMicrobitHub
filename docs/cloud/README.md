# Cloud Integration

This document describes the planned cloud extension for Microbit Hub. The desktop application remains the primary controller for the micro:bit and Motion:bit; cloud features add remote visibility and, later, carefully permissioned remote management.

## Goals

- Keep USB serial and Bluetooth Low Energy (BLE) control working without an internet connection.
- Add optional remote telemetry and device status.
- Provide a web dashboard for viewing device data.
- Introduce remote commands only after authentication, authorization, rate limiting, and safety behavior are implemented.
- Keep motor safety and emergency stop behavior local to the desktop/device path.

## Existing architecture to preserve

The current application has a GUI, a core `DeviceSession`, protocol v2, transport implementations for serial/BLE/simulation, and a transport abstraction. The cloud integration should be an additional adapter that observes the core session—not a replacement for physical transports.

Suggested future package:

```text
src/microbithub/cloud/
├── __init__.py
├── config.py       # cloud endpoint and opt-in settings
├── client.py       # authenticated HTTP client
├── telemetry.py    # telemetry mapping and upload queue
├── device.py       # device identity / registration
└── sync.py         # session-to-cloud coordination
```

The package can be introduced incrementally. Do not add network calls to the serial or BLE transport classes.

## Data flow

```text
micro:bit / Motion:bit
        │ USB serial or BLE
        ▼
Transport → DeviceSession → Desktop UI
                         │
                         ▼
                  Cloud adapter
                         │ HTTPS
                         ▼
                 Cloud API → storage
                         │
                         ▼
                   Web dashboard
```

The cloud adapter should subscribe to core session signals and convert them into a stable cloud data model. Do not expose raw internal protocol messages as the public cloud API.

## Implementation roadmap

### Stage 1 — Cloud package foundation

**Status:** implemented (`config.py`, `telemetry.py`); not connected to the GUI yet.

- Only numeric values of explicitly selected cards are included. Text cards and labels never are.
- The endpoint must be HTTPS. `enabled` needs an endpoint and a device ID.
- The token is never saved with the settings. For now it is read from `MICROBITHUB_CLOUD_TOKEN`; storing it in Windows Credential Manager is planned for Stage 3, when tokens are issued.

- Add the `microbithub.cloud` package.
- Add configuration for endpoint, device identifier, opt-in state, and credentials.
- Keep cloud integration disabled by default.
- Add unit tests for configuration and telemetry mapping.
- Ensure importing the package does not require a network connection.

**Exit criteria:** existing desktop, simulator, serial, BLE, and test workflows continue to work with cloud disabled.

### Stage 2 — Local remote viewer

- Add an optional local service using FastAPI and WebSocket.
- Support read-only device status and permitted card values first.
- Require a generated access token.
- Check permissions on the host for every requested action.
- Add rate limits and clear service start/stop controls.

**Exit criteria:** a second browser/device can view approved live values on the local network, and unauthorized clients cannot connect or control hardware.

### Stage 3 — AWS telemetry MVP

Suggested AWS components:

- API Gateway for HTTPS endpoints.
- AWS Lambda for validation and ingestion.
- DynamoDB for device metadata and recent telemetry.
- Amazon S3 for longer-term exports if needed.
- IAM roles and least-privilege permissions for service-to-service access.

Initial API shape:

- `POST /devices/register`
- `POST /devices/{device_id}/telemetry`
- `GET /devices/{device_id}/telemetry`

Example telemetry payload:

```json
{
  "device_id": "school-kit-01",
  "timestamp": "2026-01-01T12:00:00Z",
  "connection": "ble",
  "values": {
    "temperature": 25.4,
    "left_motor": 0,
    "right_motor": 0
  }
}
```

Validate device identity, payload size, timestamp, and allowed value types on the server. Avoid sending student or personal information in telemetry.

**Exit criteria:** an opted-in desktop client can upload validated telemetry over HTTPS and retrieve its own device history.

### Stage 4 — Cloud dashboard

- Build a responsive dashboard for registered devices.
- Show online/offline state, last-seen time, and selected telemetry.
- Use a secure sign-in and device ownership model.
- Host static frontend assets with S3 and CloudFront, or another approved hosting option.
- Keep dashboard access separate from physical hardware control.

**Exit criteria:** an authenticated user can view only devices they are authorized to access.

### Stage 5 — Remote command support (optional, later)

Remote control is a separate milestone, not part of the telemetry MVP.

- Define an explicit allowlist of remotely controllable cards/actions.
- Enforce authorization and rate limits at the desktop host.
- Require a visible local opt-in and clear remote-control status.
- Reject commands when the device is disconnected or safety state is not valid.
- Keep emergency stop available locally and independent of cloud connectivity.
- Never rely on cloud connectivity for the device watchdog or motor stop behavior.

**Exit criteria:** only authorized, allowlisted commands can be forwarded, with local safety checks and auditable results.

### Stage 6 — Deployment and operations

- Add infrastructure as code for cloud resources.
- Store secrets in GitHub Actions secrets or AWS Secrets Manager; never commit credentials.
- Add CI checks for cloud package tests and API validation.
- Deploy through a controlled GitHub Actions workflow.
- Add logs, error handling, retention policy, and cost limits.
- Document how to disable cloud features and remove a registered device.

## Reliability and security principles

- **Local-first:** core device functionality works offline.
- **Opt-in:** cloud upload is disabled until configured by the user.
- **Non-blocking:** uploads run outside the GUI thread.
- **Resilient:** queue a bounded amount of telemetry and retry with backoff; discard or summarize stale data according to a documented policy.
- **Least privilege:** each user/device receives only necessary access.
- **Safety first:** local watchdog and emergency stop remain authoritative.
- **Privacy:** collect only the telemetry required for the feature.

## Suggested first implementation

Start with Stage 1 and a small telemetry model. Then implement a read-only local viewer before introducing AWS. This lets the cloud data contract and permission model be tested without risking remote motor control.
