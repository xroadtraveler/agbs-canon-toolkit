# Changelog

All notable changes to `agbs-timestamp` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

Targeting v0.1.0.

### Added

- Mint Time Envelope (MTE) dataclass conforming to the AGBS MTE Structure
  rule, frozen for latching discipline per the AGBS Latch Once Rule and
  extended with toolkit-specific source attribution fields (`source_type`,
  `source_id`, `confidence`, `extra`).
- `SourceType` and `Confidence` string-valued enumerations for JSON-safe
  serialization and unambiguous source classification.
- Six-rung Mint Authority Ladder (MAL) with graceful degradation across
  replay, RFC 3161 TSA, NTP sync verified, NTP direct verified, local clock,
  and manual entry sources.
- `acquire()` orchestrator implementing the AGBS Mint Authority Abstraction
  with keyword-only arguments for replay and manual overrides.
- `verify()` function accepting either an MTE dict or a bare timestamp
  string, returning a structured `VerifyResult` with warnings and errors.
- `LadderConfig` dataclass and `load_default_config()` loader supporting
  optional TOML configuration files.
- Windows IANA timezone resolution via `tzlocal`, addressing the `UNKNOWN`
  timezone gap in Python's stdlib `zoneinfo` on Windows.
- 50ms tolerance window for NTP direct-query verification.
- Anonymous `"local"` `source_id` default to avoid leaking hostnames or
  user identifiers into artifact provenance.
- CLI with `now`, `config show`, and `verify` subcommands.
- Structured Comment Protocol (SCP) compliance throughout source files, with
  pure-numeric beacon identifiers.
- Function Scope Declaration Convention (FSDC) compliance throughout source
  files, using scope declaration and contract block variants per function
  characteristics.

### Known Limitations

- The macOS `systemsetup` parser in `sources.py` has an unresolved bug
  affecting one edge case; the corresponding test is marked `xfail` and
  will be fixed in a future release.
- The RFC 3161 TSA rung is stubbed to fail through to lower rungs. Full
  TSA client implementation is deferred beyond v0.1.0.