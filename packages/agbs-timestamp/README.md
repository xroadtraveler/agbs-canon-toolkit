# agbs-timestamp

AGBS timestamping primitive — Mint Time Envelope generation and verification with explicit source attribution.

`agbs-timestamp` is the timestamping foundation of [`agbs-canon-toolkit`](https://github.com/xroadtraveler/agbs-canon-toolkit). It implements the Mint Authority Abstraction (MAA) and Mint Authority Ladder (MAL) defined in [AGBS](https://github.com/xroadtraveler/agbs) §4350–§4356.

## Status

**Pre-release.** Under active development.

## What It Does

Acquires a timestamp from the highest-confidence source available, with graceful degradation through six rungs:

| Rung | Source | Confidence |
|------|--------|------------|
| 1 | Replay (with provenance) | high |
| 2 | RFC 3161 TSA | high |
| 3 | NTP (sync-verified) | medium |
| 4 | NTP (direct-query) | medium |
| 5 | Local clock (unverified) | low |
| 6 | Manual entry | low |

Each timestamp is returned as a Mint Time Envelope (MTE) containing local time, UTC time, IANA timezone, UTC offset, and source attribution fields (`source_type`, `source_id`, `confidence`).

Full specification: [`docs/timestamp-sources_v0.1.0.md`](../../docs/timestamp-sources_v0.1.0.md).

## Installation

```bash
pip install agbs-timestamp
```

## Library Usage

```python
from agbs_timestamp import acquire

mte = acquire()
print(mte.timestamp_utc)      # "2026-05-03T19:00:00Z"
print(mte.source_type)        # "ntp_sync_verified"
print(mte.confidence)         # "medium"
```

For replay (recanonization or AI-tool timestamp transport):

```python
from agbs_timestamp import acquire

mte = acquire(
    replay_timestamp="2026-05-01T15:59:59Z",
    replay_provenance="from_manifest:doc.md.manifest.json",
)
```

## CLI Usage

```bash
# Acquire and print a timestamp
agbs-timestamp now

# Show ladder configuration
agbs-timestamp config show

# Verify a timestamp value
agbs-timestamp verify "2026-05-03T19:00:00Z"
```

## Configuration

User configuration lives at:

| Platform | Path |
|----------|------|
| Linux | `~/.config/agbs-toolkit/timestamp.toml` |
| macOS | `~/Library/Application Support/agbs-toolkit/timestamp.toml` |
| Windows | `%APPDATA%\agbs-toolkit\timestamp.toml` |

See [`docs/timestamp-sources_v0.1.0.md`](../../docs/timestamp-sources_v0.1.0.md) §13 for the full configuration schema.

## License

Apache License 2.0. See [LICENSE](../../LICENSE).
