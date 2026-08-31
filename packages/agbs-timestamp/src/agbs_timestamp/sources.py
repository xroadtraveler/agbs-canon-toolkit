# SPDX-License-Identifier: Apache-2.0
"""
agbs-timestamp Mint Authority Ladder (MAL) implementations.

Implements the six rungs defined in timestamp-sources_v0.1.0.md:

    Rung 1 — Replay (with provenance)         high confidence
    Rung 2 — RFC 3161 TSA  [STUBBED in v0.1]  high confidence
    Rung 3 — NTP (sync-verified)              medium confidence
    Rung 4 — NTP (direct-query)               medium confidence
    Rung 5 — Local clock (unverified)         low confidence
    Rung 6 — Manual entry                     low confidence

The walk_ladder() function orchestrates rung attempts in configured order
and latches the first successful MTE per AGBS §4355 (agbs-4355).

Specification: docs/timestamp-sources_v0.1.0.md
"""

# [10000] Beacon intent: imports

from __future__ import annotations

import logging
import os
import platform
import re
import socket
import subprocess
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from agbs_timestamp.core import MTE, Confidence, SourceType

# [200] Module-level constants and logger
logger = logging.getLogger(__name__)
_ZERO_OFFSET = timedelta(0)
_ISO_UTC_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})Z$")
# [-----END [200]-----]


# [20000] Beacon intent: error types

# [100] TimestampAcquisitionError — raised when all rungs fail
class TimestampAcquisitionError(RuntimeError):
    """
    Raised when no configured rung successfully produces an MTE.

    Per AGBS §4404 (agbs-4404), timestamp determination failure causes
    fail-closed behavior. The toolkit MUST NOT silently substitute a
    fabricated timestamp.

    Attributes:
        attempted: Ordered list of (rung_name, failure_reason) tuples
                   from each attempted rung. Useful for diagnostic output.
    """

    # [010] __init__ — construct error with attempted-rung diagnostic list
    def __init__(self, attempted: list[tuple[str, str]]) -> None:
        # [SCOPE] initializes exception instance with attempted-rung diagnostic list;
        #         constructs human-readable multi-line message from that list
        # [OUT-OF-SCOPE] logging, retry, network calls, filesystem acces

        # [001] capture diagnostic list as attribute
        self.attempted = attempted
        # [-----END [001]-----]

        # [002] build human-readable message header
        lines = ["No configured Mint Authority rung produced a valid MTE."]
        # [-----END [002]-----]

        # [003] enumerate attempted rungs and their failure reasons
        if attempted:
            lines.append("Attempted rungs:")
            for rung_name, reason in attempted:
                lines.append(f"  - {rung_name}: {reason}")
        # [-----END [003]-----]

        # [004] append remediation guidance
        lines.append(
            "Remediation: configure a TSA, enable network access, "
            "supply a replay_timestamp with replay_provenance, or "
            "supply a manual_timestamp."
        )
        # [-----END [004]-----]

        # [005] delegate final message construction to RuntimeError
        super().__init__("\n".join(lines))
        # [-----END [005]-----]

    # [-----END [010]-----]

# [-----END [100]-----]


# [30000] Beacon intent: configuration types and loader

# [100] LadderConfig dataclass
@dataclass(frozen=True, slots=True)
class LadderConfig:
    """
    Configuration for the Mint Authority Ladder.

    Loaded from TOML or constructed programmatically. Fields correspond to
    the [mal], [rfc3161], [ntp], and [privacy] sections defined in
    timestamp-sources_v0.1.0.md §13.1.
    """

    rung_order: list[str] = field(
        default_factory=lambda: [
            "replay",
            "rfc3161_tsa",
            "ntp_sync_verified",
            "ntp_direct_verified",
            "local_clock",
            "manual_entry",
        ]
    )
    rung_disabled: list[str] = field(default_factory=list)
    rfc3161_endpoints: list[str] = field(default_factory=list)
    rfc3161_timeout_seconds: int = 10
    ntp_servers: list[str] = field(default_factory=lambda: ["pool.ntp.org"])
    ntp_tolerance_ms: int = 50
    ntp_timeout_seconds: int = 5
    privacy_host_token: str = "local"

# [-----END [100]-----]


# [200] _config_path — resolve the platform-appropriate config file location

def _config_path() -> Path:
    """
    Return the platform-appropriate config file path.

    Priority order:
        1. AGBS_TIMESTAMP_CONFIG environment variable
        2. Platform default per spec §13:
           Linux:    $XDG_CONFIG_HOME/agbs-toolkit/timestamp.toml
           macOS:    ~/Library/Application Support/agbs-toolkit/timestamp.toml
           Windows:  %APPDATA%\\agbs-toolkit\\timestamp.toml
    """

    # [010] honor explicit override first
    override = os.environ.get("AGBS_TIMESTAMP_CONFIG")
    if override:
        return Path(override)
    # [-----END [010]-----]

    # [020] resolve platform-default base directory
    system = platform.system()
    if system == "Darwin":
        # [001] macOS Application Support convention
        base = Path.home() / "Library" / "Application Support"
        # [-----END [001]-----]

    elif system == "Windows":
        # [002] Windows APPDATA with home-dir fallback
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        # [-----END [002]-----]

    else:
        # [003] Linux/Unix XDG convention with home-dir fallback
        xdg = os.environ.get("XDG_CONFIG_HOME")
        base = Path(xdg) if xdg else Path.home() / ".config"
        # [-----END [003]-----]

    # [-----END [020]-----]

    # [030] join base with toolkit-specific subpath
    return base / "agbs-toolkit" / "timestamp.toml"
    # [-----END [030]-----]

# [-----END [200]-----]


# [300] _apply_env_overrides — merge AGBS_TIMESTAMP_* env vars into config dict

def _apply_env_overrides(cfg_dict: dict[str, Any]) -> dict[str, Any]:
    """
    Apply AGBS_TIMESTAMP_* environment variable overrides to the config dict.

    Each variable maps to a TOML path with section.key style:
        AGBS_TIMESTAMP_NTP_TOLERANCE_MS=100  →  cfg_dict['ntp']['tolerance_ms'] = 100

    Variables whose section prefix does not match any known section are
    silently ignored (forward-compatible for future config sections).
    """

    # [010] iterate environment variables looking for our prefix
    prefix = "AGBS_TIMESTAMP_"
    for env_key, env_val in os.environ.items():
        # [001] skip non-prefixed and skip the config-path override
        if not env_key.startswith(prefix) or env_key == "AGBS_TIMESTAMP_CONFIG":
            continue
        # [-----END [001]-----]

        # [002] derive lowercase TOML-path string from env key
        path = env_key[len(prefix) :].lower()
        # [-----END [002]-----]

        # [003] match against known section prefixes and assign value
        for section in ("mal", "rfc3161", "ntp", "privacy"):
            if path.startswith(section + "_"):
                key = path[len(section) + 1 :]
                cfg_dict.setdefault(section, {})[key] = _coerce_env_value(env_val)
                break
        # [-----END [003]-----]

    # [-----END [010]-----]

    # [020] return mutated config dict
    return cfg_dict
    # [-----END [020]-----]

# [-----END [300]-----]


# [400] _coerce_env_value — string-to-typed-value coercion for env overrides

def _coerce_env_value(val: str) -> Any:
    """
    Coerce environment-variable string values to int/bool/list when possible.

    Coercion rules (first match wins):
      - All-digit (with optional leading minus): int
      - Literal "true"/"false" (case-insensitive): bool
      - Contains comma: list of stripped strings
      - Otherwise: original string
    """

    # [010] try integer coercion (supports negative)
    if val.isdigit() or (val.startswith("-") and val[1:].isdigit()):
        return int(val)
    # [-----END [010]-----]

    # [020] try boolean coercion (case-insensitive literal match)
    lower = val.lower()
    if lower in ("true", "false"):
        return lower == "true"
    # [-----END [020]-----]

    # [030] try list coercion (comma-separated)
    if "," in val:
        return [v.strip() for v in val.split(",")]
    # [-----END [030]-----]

    # [040] fall through to raw string
    return val
    # [-----END [040]-----]

# [-----END [400]-----]


# [500] load_default_config — top-level config loader entry point

def load_default_config() -> LadderConfig:
    """
    Load LadderConfig from disk, applying environment-variable overrides.

    Falls back to LadderConfig() defaults if no config file is found.
    Logs at INFO level when defaults are used so users can see the path
    that was checked.
    """
    # [FSDC] public config loader for the timestamp CLI and library entry points;
    #        qualifying trigger #1 (persistent I/O — reads TOML config from disk)
    # [PRE] no in-process state assumed; safe to call at any time
    # [POST] returns a fully-constructed LadderConfig; missing config file is
    #        treated as "use defaults", not as an error
    # [SIDE] reads at most one file from disk (path resolved per spec §13); reads
    #        AGBS_TIMESTAMP_* environment variables for overrides; logs the resolved
    #        path at INFO when defaults are used, DEBUG when a file was found
    # [ERR] does NOT raise on missing config file; tomllib parse errors and OSError
    #        propagate unchanged (fail-loud on malformed config)

    # [010] resolve config path
    path = _config_path()
    cfg_dict: dict[str, Any] = {}
    # [-----END [010]-----]

    # [020] load TOML file if present, otherwise log fallback path
    if path.is_file():
        with path.open("rb") as f:
            cfg_dict = tomllib.load(f)
        logger.debug("Loaded timestamp config from %s", path)
    else:
        logger.info("No config file at %s; using built-in defaults", path)
    # [-----END [020]-----]

    # [030] apply environment variable overrides
    cfg_dict = _apply_env_overrides(cfg_dict)
    # [-----END [030]-----]

    # [040] extract per-section dicts with empty-dict defaults
    mal = cfg_dict.get("mal", {})
    rfc3161 = cfg_dict.get("rfc3161", {})
    ntp = cfg_dict.get("ntp", {})
    privacy = cfg_dict.get("privacy", {})
    # [-----END [040]-----]

    # [050] construct LadderConfig with defaults for any missing keys
    defaults = LadderConfig()
    return LadderConfig(
        rung_order=mal.get("order", defaults.rung_order),
        rung_disabled=mal.get("disabled", defaults.rung_disabled),
        rfc3161_endpoints=rfc3161.get("endpoints", defaults.rfc3161_endpoints),
        rfc3161_timeout_seconds=rfc3161.get("timeout_seconds", defaults.rfc3161_timeout_seconds),
        ntp_servers=ntp.get("servers", defaults.ntp_servers),
        ntp_tolerance_ms=ntp.get("tolerance_ms", defaults.ntp_tolerance_ms),
        ntp_timeout_seconds=ntp.get("timeout_seconds", defaults.ntp_timeout_seconds),
        privacy_host_token=privacy.get("host_token", defaults.privacy_host_token),
    )
    # [-----END [050]-----]

# [-----END [500]-----]


# [40000] Beacon intent: helpers

# [100] _build_mte_from_datetime — single point of MTE construction
def _build_mte_from_datetime(
    dt_local: datetime,
    *,
    source_type: SourceType,
    source_id: str,
    confidence: Confidence,
    extra: dict[str, Any] | None = None,
) -> MTE:
    """
    Construct an MTE from a timezone-aware local datetime.

    Truncates to whole-second precision per AGBS §4352 (agbs-4352).
    Validates that the local datetime carries timezone information; raises
    ValueError if naive. Per spec §4: timestamps MUST include seconds and
    sub-second precision is NOT included in the MTE.
    """

    # [010] validate timezone-awareness (fail-closed on naive input)
    if dt_local.tzinfo is None:
        raise ValueError("dt_local must be timezone-aware")
    # [-----END [010]-----]

    # [020] truncate to whole-second precision per AGBS §4352
    dt_local = dt_local.replace(microsecond=0)
    dt_utc = dt_local.astimezone(UTC).replace(microsecond=0)
    # [-----END [020]-----]

    # [030] format UTC offset string as ±HHMM
    offset = dt_local.utcoffset() or _ZERO_OFFSET
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    abs_minutes = abs(total_minutes)
    offset_str = f"{sign}{abs_minutes // 60:02d}{abs_minutes % 60:02d}"
    # [-----END [030]-----]

    # [040] format local and UTC timestamp strings per AGBS §4352
    timestamp_local = dt_local.strftime("%Y-%m-%d %H:%M:%S") + f" GMT{offset_str}"
    timestamp_utc = dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    # [-----END [040]-----]

    # [050] resolve IANA timezone name (best-effort)
    iana = _resolve_iana_name(dt_local)
    # [-----END [050]-----]

    # [060] construct frozen MTE with all derived fields
    return MTE(
        timestamp_local=timestamp_local,
        timestamp_utc=timestamp_utc,
        utc_offset=offset_str,
        timezone_iana=iana,
        source_type=source_type,
        source_id=source_id,
        confidence=confidence,
        extra=extra or {},
    )
    # [-----END [060]-----]

# [-----END [100]-----]


# [200] _resolve_iana_name — best-effort IANA timezone name extraction
def _resolve_iana_name(dt: datetime) -> str:
    """
    Best-effort extraction of an IANA timezone name from a datetime.

    Resolution order:
      1. If the datetime's tzinfo is a ZoneInfo instance, return its key.
      2. Otherwise, query tzlocal for the system's IANA timezone name.
         This is the path used on Windows, where the OS exposes a
         Windows-format timezone name rather than an IANA one.
      3. Fall through to "UNKNOWN" per AGBS §4352 (agbs-4352) if both
         resolution attempts fail.
    """

    # [010] inspect tzinfo for ZoneInfo and return key if present
    tzinfo = dt.tzinfo
    if isinstance(tzinfo, ZoneInfo):
        return tzinfo.key
    # [-----END [010]-----]

    # [020] fall back to tzlocal for system-level IANA name resolution
    try:
        import tzlocal

        resolved = tzlocal.get_localzone_name()
        if resolved:
            return resolved
    except (ImportError, Exception) as e:
        logger.debug("tzlocal IANA name resolution failed: %s", e)
    # [-----END [020]-----]

    # [030] fall through to canonical UNKNOWN value
    return "UNKNOWN"
    # [-----END [030]-----]

# [-----END [200]-----]


# [300] _local_now — current local time as timezone-aware datetime
def _local_now() -> datetime:
    """Return the current local time as a timezone-aware datetime."""

    # [010] derive local time via UTC then astimezone for safety
    return datetime.now(UTC).astimezone()
    # [-----END [010]-----]

# [-----END [300]-----]


# [400] _parse_iso_utc — strict ISO-8601 Zulu parser
def _parse_iso_utc(value: str) -> datetime:
    """
    Parse a strict ISO-8601 Zulu UTC string (YYYY-MM-DDTHH:MM:SSZ).

    Raises ValueError on any deviation from the strict format.
    """

    # [010] validate against strict regex (rejects fractional seconds, etc.)
    if not _ISO_UTC_RE.match(value):
        raise ValueError(f"Expected strict ISO-8601 UTC 'YYYY-MM-DDTHH:MM:SSZ', got {value!r}")
    # [-----END [010]-----]

    # [020] parse validated string into UTC-aware datetime
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    # [-----END [020]-----]

# [-----END [400]-----]


# [50000] Beacon intent: rung implementations

# [100] _try_replay — Rung 1 implementation
def _try_replay(
    *,
    replay_timestamp: str | None,
    replay_provenance: str | None,
) -> MTE | None:
    """
    Attempt Rung 1: replay a supplied timestamp with explicit provenance.

    Returns None if replay data is incomplete or the rung is not applicable.
    Raises ValueError if the timestamp is malformed (caller treats as
    rung failure with diagnostic message).

    Per spec §6.2: both replay_timestamp AND replay_provenance must be
    supplied. Bare timestamp without provenance is NOT a replay; it falls
    through to manual entry (Rung 6).
    """

    # [010] gate on presence of both replay inputs
    if not replay_timestamp or not replay_provenance:
        return None
    # [-----END [010]-----]

    # [020] parse and convert to local timezone
    dt_utc = _parse_iso_utc(replay_timestamp)
    dt_local = dt_utc.astimezone()
    # [-----END [020]-----]

    # [030] construct MTE with replay attribution and high confidence
    return _build_mte_from_datetime(
        dt_local,
        source_type=SourceType.REPLAY,
        source_id=replay_provenance,
        confidence=Confidence.HIGH,
    )
    # [-----END [030]-----]

# [-----END [100]-----]


# [200] _try_rfc3161_tsa — Rung 2 implementation (STUBBED in v0.1)
def _try_rfc3161_tsa(config: LadderConfig) -> MTE | None:
    """
    Attempt Rung 2: query a configured RFC 3161 Time Stamp Authority.

    Status: STUBBED in v0.1. Full implementation deferred to v0.1.1.

    The full implementation will use the rfc3161-client package to:
      1. Construct a TimeStampReq with a per-request nonce hash.
      2. POST to each configured TSA endpoint.
      3. Validate the TimeStampResp signature.
      4. Extract the timestamp from the validated response.

    For now: returns None unconditionally so the ladder falls through to
    Rung 3. Logs a warning if endpoints are configured, since the user
    has expressed intent to use this rung.
    """

    # [010] warn-and-fall-through when user has configured endpoints
    if config.rfc3161_endpoints:
        logger.warning(
            "RFC 3161 TSA rung is stubbed in v0.1; falling through. Configured endpoints: %s",
            config.rfc3161_endpoints,
        )
    # [-----END [010]-----]

    # [020] always return None until full implementation lands
    return None
    # [-----END [020]-----]

# [-----END [200]-----]


# [300] _try_ntp_sync_verified — Rung 3 implementation
def _try_ntp_sync_verified(config: LadderConfig) -> MTE | None:
    """
    Attempt Rung 3: trust the local clock if the OS reports active NTP sync.

    Per spec §8.3, detection is platform-specific. Returns None on platforms
    without reliable sync-status APIs or when the OS reports unsynchronized.
    """

    # [010] gate on positive sync-status report from OS
    if not _query_os_ntp_sync_status():
        return None
    # [-----END [010]-----]

    # [020] construct MTE with sync-verified attribution and medium confidence
    return _build_mte_from_datetime(
        _local_now(),
        source_type=SourceType.NTP_SYNC_VERIFIED,
        source_id=f"ntp_synced:{config.privacy_host_token}",
        confidence=Confidence.MEDIUM,
    )
    # [-----END [020]-----]

# [-----END [300]-----]


# [400] _query_os_ntp_sync_status — platform-specific sync detection
def _query_os_ntp_sync_status() -> bool:
    """
    Query the operating system for NTP synchronization status.

    Returns True only when the OS positively reports synchronized state.
    Returns False on negative result, error, or unsupported platform.
    """

    # [010] determine current platform
    system = platform.system()
    # [-----END [010]-----]

    # [020] platform-specific subprocess query, wrapped for failure tolerance
    try:
        # [001] Linux/systemd path: timedatectl
        if system == "Linux":
            result = subprocess.run(
                ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            return result.returncode == 0 and result.stdout.strip().lower() == "yes"
        # [-----END [001]-----]

        # [002] macOS path: systemsetup -getusingnetworktime
        if system == "Darwin":
            result = subprocess.run(
                ["systemsetup", "-getusingnetworktime"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            return result.returncode == 0 and "on" in result.stdout.lower().split(":")[-1]
        # [-----END [002]-----]

        # [003] Windows path: w32tm /query /status, leap-indicator check
        if system == "Windows":
            result = subprocess.run(
                ["w32tm", "/query", "/status"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            return result.returncode == 0 and "leap indicator: 0" in result.stdout.lower()
        # [-----END [003]-----]

    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as e:
        # [004] log subprocess failure and fall through to negative result
        logger.debug("NTP sync-status query failed on %s: %s", system, e)
        return False
        # [-----END [004]-----]

    # [-----END [020]-----]

    # [030] unsupported platform — fall through to negative result
    return False
    # [-----END [030]-----]

# [-----END [400]-----]


# [500] _try_ntp_direct — Rung 4 implementation
def _try_ntp_direct(config: LadderConfig) -> MTE | None:
    """
    Attempt Rung 4: query an NTP server directly and verify offset.

    Accepts the local clock value only if measured offset is within
    config.ntp_tolerance_ms. Records the measured offset in MTE.extra
    so it surfaces in manifest extensions per spec §9.5.
    """

    # [010] late-import ntplib so its absence only affects this rung
    try:
        import ntplib  # type: ignore[import-untyped]
    except ImportError:
        logger.warning("ntplib not installed; Rung 4 unavailable")
        return None
    # [-----END [010]-----]

    # [020] iterate configured NTP servers, returning on first acceptable response
    client = ntplib.NTPClient()
    for server in config.ntp_servers:
        # [001] attempt request; skip server on transport/protocol failure
        try:
            response = client.request(server, version=4, timeout=config.ntp_timeout_seconds)
        except (socket.gaierror, ntplib.NTPException, OSError) as e:
            logger.debug("NTP query to %s failed: %s", server, e)
            continue
        # [-----END [001]-----]

        # [002] measure offset and reject if outside tolerance window
        offset_ms = round(response.offset * 1000)
        if abs(offset_ms) > config.ntp_tolerance_ms:
            logger.debug(
                "NTP offset %d ms exceeds tolerance %d ms; falling through",
                offset_ms,
                config.ntp_tolerance_ms,
            )
            continue
        # [-----END [002]-----]

        # [003] within tolerance — construct MTE with offset recorded in extra
        return _build_mte_from_datetime(
            _local_now(),
            source_type=SourceType.NTP_DIRECT_VERIFIED,
            source_id=f"ntp_direct:{server}",
            confidence=Confidence.MEDIUM,
            extra={"ntp_offset_ms": offset_ms},
        )
        # [-----END [003]-----]

    # [-----END [020]-----]

    # [030] no server produced an in-tolerance response — fall through
    return None
    # [-----END [030]-----]

# [-----END [500]-----]


# [600] _try_local_clock — Rung 5 implementation
def _try_local_clock(config: LadderConfig) -> MTE | None:
    """
    Attempt Rung 5: read the local system clock without any verification.

    Always succeeds if the OS provides a clock at all. Per spec §10,
    this rung emits low confidence; downstream verifiers SHOULD treat
    artifacts produced via this rung as having weak temporal provenance.
    """

    # [010] construct MTE from local clock with low-confidence attribution
    return _build_mte_from_datetime(
        _local_now(),
        source_type=SourceType.LOCAL_CLOCK,
        source_id=f"local:{config.privacy_host_token}",
        confidence=Confidence.LOW,
    )
    # [-----END [010]-----]

# [-----END [600]-----]


# [700] _try_manual_entry — Rung 6 implementation
def _try_manual_entry(*, manual_timestamp: str | None) -> MTE | None:
    """
    Attempt Rung 6: accept a user-supplied timestamp without provenance.

    Returns None if no manual_timestamp is supplied. Per spec §11,
    distinguished from Rung 1 by the absence of a provenance reference.
    """

    # [010] gate on presence of manual input
    if not manual_timestamp:
        return None
    # [-----END [010]-----]

    # [020] parse and convert to local timezone
    dt_utc = _parse_iso_utc(manual_timestamp)
    dt_local = dt_utc.astimezone()
    # [-----END [020]-----]

    # [030] construct MTE with manual attribution and low confidence
    return _build_mte_from_datetime(
        dt_local,
        source_type=SourceType.MANUAL_ENTRY,
        source_id="manual",
        confidence=Confidence.LOW,
    )
    # [-----END [030]-----]

# [-----END [700]-----]


# [60000] Beacon intent: ladder walker

# [100] walk_ladder — orchestrate rung attempts in configured order
def walk_ladder(
    *,
    config: LadderConfig,
    replay_timestamp: str | None = None,
    replay_provenance: str | None = None,
    manual_timestamp: str | None = None,
) -> MTE:
    """
    Walk the configured Mint Authority Ladder and return the first MTE.

    Processes config.rung_order top-to-bottom, skipping any rung listed in
    config.rung_disabled. Returns the first MTE produced. Raises
    TimestampAcquisitionError if no rung succeeds.

    Per AGBS §4355 (agbs-4355): the returned MTE is latched. Callers MUST
    NOT re-invoke walk_ladder during a single canonization event.
    """
    # [FSDC] public MAL orchestrator; qualifying trigger #4 (non-trivial error
    #        semantics — fail-closed per AGBS §4404 / agbs-4404 when all rungs fail)
    # [PRE] config.rung_order lists rung names known to _dispatch_rung; unknown
    #        rung names surface as KeyError from dispatch
    # [POST] returns the first MTE latched from a successful rung; latching
    #        discipline per AGBS §4355 (agbs-4355) forbids re-invocation within
    #        one canonization event
    # [SIDE] may invoke subprocess (NTP sync-status detection), network (NTP
    #        direct-query, future TSA), and filesystem I/O via individual rungs;
    #        logs rung-level failures at DEBUG and unexpected exceptions with
    #        full traceback via logger.exception
    # [ERR] raises TimestampAcquisitionError when every configured rung fails or
    #        is disabled; rung-internal ValueError and Exception are caught and
    #        recorded in the error's attempted list rather than propagated

    # [010] initialize per-rung diagnostic accumulator
    attempted: list[tuple[str, str]] = []
    # [-----END [010]-----]

    # [020] iterate configured rungs in order, returning first MTE
    for rung_name in config.rung_order:
        # [001] skip explicitly disabled rungs with diagnostic record
        if rung_name in config.rung_disabled:
            attempted.append((rung_name, "disabled by configuration"))
            continue
        # [-----END [001]-----]

        # [002] dispatch to rung implementation, catching expected/unexpected failures
        try:
            mte = _dispatch_rung(
                rung_name,
                config=config,
                replay_timestamp=replay_timestamp,
                replay_provenance=replay_provenance,
                manual_timestamp=manual_timestamp,
            )
        except ValueError as e:
            attempted.append((rung_name, f"invalid input: {e}"))
            continue
        except Exception as e:
            logger.exception("Unexpected error in rung %s", rung_name)
            attempted.append((rung_name, f"unexpected error: {e}"))
            continue
        # [-----END [002]-----]

        # [003] interpret None return as rung not applicable; record and continue
        if mte is None:
            attempted.append((rung_name, "rung not applicable"))
            continue
        # [-----END [003]-----]

        # [004] success — log latch event and return MTE
        logger.debug(
            "Latched MTE from rung %s with confidence %s",
            rung_name,
            mte.confidence.value,
        )
        return mte
        # [-----END [004]-----]

    # [-----END [020]-----]

    # [030] all rungs exhausted — fail closed with full diagnostic
    raise TimestampAcquisitionError(attempted)
    # [-----END [030]-----]

# [-----END [100]-----]


# [200] _dispatch_rung — map rung name to implementation
def _dispatch_rung(
    rung_name: str,
    *,
    config: LadderConfig,
    replay_timestamp: str | None,
    replay_provenance: str | None,
    manual_timestamp: str | None,
) -> MTE | None:
    """
    Dispatch a rung name to its implementation function.

    Raises KeyError for unknown rung names. This is a programming error
    (caller supplied an invalid config), not a normal-flow failure.
    """

    # [010] dispatch chain — exhaustive over configured rung names
    if rung_name == "replay":
        return _try_replay(
            replay_timestamp=replay_timestamp,
            replay_provenance=replay_provenance,
        )
    if rung_name == "rfc3161_tsa":
        return _try_rfc3161_tsa(config)
    if rung_name == "ntp_sync_verified":
        return _try_ntp_sync_verified(config)
    if rung_name == "ntp_direct_verified":
        return _try_ntp_direct(config)
    if rung_name == "local_clock":
        return _try_local_clock(config)
    if rung_name == "manual_entry":
        return _try_manual_entry(manual_timestamp=manual_timestamp)
    # [-----END [010]-----]

    # [020] unknown rung name — programming error, fail closed
    raise KeyError(f"Unknown rung name: {rung_name!r}")
    # [-----END [020]-----]

# [-----END [200]-----]
