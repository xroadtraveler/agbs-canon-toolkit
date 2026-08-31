# SPDX-License-Identifier: Apache-2.0
"""
agbs-timestamp verification helpers.

Provides verification utilities for timestamps and Mint Time Envelopes (MTEs).
The primary public function is verify(), which validates structural and
semantic consistency of a timestamp value or full MTE.

This module performs PROVENANCE-LEVEL verification only. It checks that
timestamp values are well-formed and internally consistent (local/UTC pairing,
offset format, IANA name validity). It does NOT verify that a given MTE was
actually produced at the time it claims (that requires cryptographic
attestation via Rung 2 TSA, which is stubbed in v0.1).

Specification: docs/timestamp-sources_v0.1.0.md
"""

# [10000] Beacon intent: imports

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agbs_timestamp.core import MTE, Confidence, SourceType

# [100] Module-level regex patterns for strict format validation
_LOCAL_TS_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2}) GMT([+-]\d{4})$")
_UTC_TS_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$")
_OFFSET_RE = re.compile(r"^([+-])(\d{2})(\d{2})$")
# [-----END [100]-----]


# [20000] Beacon intent: result types


# [100] VerifyResult — structured outcome of a verification call
@dataclass(frozen=True, slots=True)
class VerifyResult:
    """
    Outcome of a verification operation.

    A VerifyResult is truthy when verification passes (ok=True). Failed
    results carry an ordered list of human-readable error messages
    explaining what failed and why.

    Fields:
        ok:       True if all checks passed.
        errors:   List of failure reasons. Empty when ok=True.
        warnings: Non-fatal observations (e.g., UNKNOWN timezone is allowed
                  per AGBS MTE Structure but worth noting).
    """

    # [010] verification outcome and accumulated diagnostics
    ok: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    # [-----END [010]-----]

    # [020] __bool__ — make truthiness reflect ok

    def __bool__(self) -> bool:
        """Allow VerifyResult to be used directly in boolean contexts."""

        # [001] return ok flag as truthiness
        return self.ok
        # [-----END [001]-----]

    # [-----END [020]-----]


# [-----END [100]-----]


# [30000] Beacon intent: format-level validators


# [100] _validate_local_format — check timestamp_local string format
def _validate_local_format(value: str) -> tuple[bool, str | None]:
    """
    Validate timestamp_local against the AGBS MTE Structure format.

    Expected format: "YYYY-MM-DD HH:MM:SS GMT±HHMM"

    Returns (True, None) on success or (False, reason) on failure.
    """

    # [010] regex match against strict format
    match = _LOCAL_TS_RE.match(value)
    if not match:
        return False, (
            f"timestamp_local does not match required format "
            f"'YYYY-MM-DD HH:MM:SS GMT±HHMM': {value!r}"
        )
    # [-----END [010]-----]

    # [020] verify the components form a valid datetime
    year, month, day, hour, minute, second, _offset = match.groups()
    try:
        datetime(
            int(year),
            int(month),
            int(day),
            int(hour),
            int(minute),
            int(second),
        )
    except ValueError as e:
        return False, f"timestamp_local has invalid calendar values: {e}"
    # [-----END [020]-----]

    # [030] format passes all structural checks
    return True, None
    # [-----END [030]-----]


# [-----END [100]-----]


# [200] _validate_utc_format — check timestamp_utc string format
def _validate_utc_format(value: str) -> tuple[bool, str | None]:
    """
    Validate timestamp_utc against the AGBS MTE Structure Zulu format.

    Expected format: "YYYY-MM-DDTHH:MM:SSZ"

    Returns (True, None) on success or (False, reason) on failure.
    """

    # [010] regex match against strict ISO-8601 Zulu format
    match = _UTC_TS_RE.match(value)
    if not match:
        return False, (
            f"timestamp_utc does not match required format 'YYYY-MM-DDTHH:MM:SSZ': {value!r}"
        )
    # [-----END [010]-----]

    # [020] verify the components form a valid datetime
    year, month, day, hour, minute, second = match.groups()
    try:
        datetime(
            int(year),
            int(month),
            int(day),
            int(hour),
            int(minute),
            int(second),
        )
    except ValueError as e:
        return False, f"timestamp_utc has invalid calendar values: {e}"
    # [-----END [020]-----]

    # [030] format passes all structural checks
    return True, None
    # [-----END [030]-----]


# [-----END [200]-----]


# [300] _validate_offset_format — check utc_offset string format
def _validate_offset_format(value: str) -> tuple[bool, str | None]:
    """
    Validate utc_offset against the AGBS MTE Structure format.

    Expected format: "±HHMM"

    Returns (True, None) on success or (False, reason) on failure.
    """

    # [010] regex match against strict offset format
    match = _OFFSET_RE.match(value)
    if not match:
        return False, (f"utc_offset does not match required format '±HHMM': {value!r}")
    # [-----END [010]-----]

    # [020] verify hour and minute components are within sane bounds
    _sign, hours, minutes = match.groups()
    if int(hours) > 14 or int(minutes) > 59:
        return False, (
            f"utc_offset components out of range (hours <= 14, minutes <= 59): {value!r}"
        )
    # [-----END [020]-----]

    # [030] format passes all structural checks
    return True, None
    # [-----END [030]-----]


# [-----END [300]-----]


# [40000] Beacon intent: cross-field consistency checks


# [100] _check_local_utc_consistency — verify local + offset == UTC
def _check_local_utc_consistency(
    timestamp_local: str,
    timestamp_utc: str,
    utc_offset: str,
) -> tuple[bool, str | None]:
    """
    Verify that timestamp_local + utc_offset equals timestamp_utc.

    All three fields are assumed to have already passed format validation.
    This check ensures internal consistency across the three time fields
    per the AGBS Timestamp Alignment Verification rule.

    DST handling note: this check trusts the recorded offset rather than
    re-deriving it from timezone_iana + local wall-clock time. This is
    correct for canonical artifacts produced by the toolkit (the offset
    is captured at mint time by OS-level tz-aware code that knows the
    current DST state). It does NOT catch the edge case where a manifest
    records an offset that disagrees with what timezone_iana would imply
    for that local moment. Stricter cross-checking is deferred to v0.2+.

    Returns (True, None) on success or (False, reason) on failure.
    """

    # [010] parse the offset string into a timedelta
    offset_match = _OFFSET_RE.match(utc_offset)
    if offset_match is None:
        return False, f"utc_offset failed to re-parse: {utc_offset!r}"
    sign, hours, minutes = offset_match.groups()
    offset_delta = timedelta(hours=int(hours), minutes=int(minutes))
    if sign == "-":
        offset_delta = -offset_delta
    # [-----END [010]-----]

    # [020] parse the local timestamp into a naive datetime
    local_match = _LOCAL_TS_RE.match(timestamp_local)
    if local_match is None:
        return False, f"timestamp_local failed to re-parse: {timestamp_local!r}"
    y, mo, d, h, mi, s, _ = local_match.groups()
    naive_local = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s))
    # [-----END [020]-----]

    # [030] derive expected UTC by subtracting offset from naive local
    expected_utc = naive_local - offset_delta
    expected_str = expected_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    # [-----END [030]-----]

    # [040] compare derived UTC to declared UTC byte-exact
    if expected_str != timestamp_utc:
        return False, (
            f"timestamp_utc inconsistent with timestamp_local + utc_offset: "
            f"declared {timestamp_utc!r}, derived {expected_str!r}"
        )
    # [-----END [040]-----]

    # [050] all fields internally consistent
    return True, None
    # [-----END [050]-----]


# [-----END [100]-----]


# [200] _check_iana_validity — verify IANA timezone name resolves or is UNKNOWN
def _check_iana_validity(timezone_iana: str) -> tuple[bool, str | None]:
    """
    Verify that the IANA timezone name is either "UNKNOWN" or resolves
    to a valid ZoneInfo entry on this system.

    Per the AGBS MTE Structure rule, "UNKNOWN" is the canonical sentinel
    when the timezone cannot be determined. Any other value MUST be a
    valid IANA name.

    Returns (True, None) on success or (False, reason) on failure.
    """

    # [010] accept the canonical UNKNOWN sentinel without further checks
    if timezone_iana == "UNKNOWN":
        return True, None
    # [-----END [010]-----]

    # [020] attempt to resolve as a ZoneInfo entry
    #       Catch ValueError in addition to ZoneInfoNotFoundError: Python's
    #       ZoneInfo raises ValueError (not ZoneInfoNotFoundError) for inputs
    #       that fail path normalization, such as the empty string. Without
    #       this widened except, malformed inputs would crash the verifier
    #       instead of returning a clean failure result, violating the
    #       AGBS Fail-Closed Rule
    try:
        ZoneInfo(timezone_iana)
    except (ZoneInfoNotFoundError, ValueError):
        return False, (
            f"timezone_iana is not a valid IANA name and is not 'UNKNOWN': {timezone_iana!r}"
        )
    # [-----END [020]-----]

    # [030] name resolved successfully
    return True, None
    # [-----END [030]-----]


# [-----END [200]-----]


# [50000] Beacon intent: public verify() entry point


# [100] verify — top-level verification dispatch
def verify(value: MTE | dict[str, Any] | str) -> VerifyResult:
    """
    Verify a timestamp value or Mint Time Envelope.

    Accepts three input shapes:
      - MTE instance: full structural and consistency checks.
      - dict: treated as a serialized MTE (e.g., from a manifest's
        canonization block); same checks as for MTE.
      - str: treated as an ISO-8601 UTC string (Rung 1/6 input format);
        format-only check, no consistency check available.

    Returns a VerifyResult. The result is truthy when verification passes.

    Examples:
        >>> mte = acquire()
        >>> result = verify(mte)
        >>> assert result.ok

        >>> result = verify("2026-05-03T19:00:00Z")
        >>> assert result.ok
    """
    # [SCOPE] verifies structural and semantic consistency of a timestamp value
    #         or MTE; accepts MTE, dict, or str input and dispatches accordingly
    # [OUT-OF-SCOPE] cryptographic signature verification, filesystem access,
    #                network calls, mutation of the input

    # [010] dispatch on input type
    if isinstance(value, MTE):
        return _verify_mte(value)
    if isinstance(value, dict):
        return _verify_dict(value)
    if isinstance(value, str):
        return _verify_utc_string(value)
    # [-----END [010]-----]

    # [020] unrecognized input type — fail closed with explicit message
    return VerifyResult(
        ok=False,
        errors=(f"verify() expects MTE, dict, or str; got {type(value).__name__}",),
    )
    # [-----END [020]-----]


# [-----END [100]-----]


# [200] _verify_mte — full verification of an MTE instance
def _verify_mte(mte: MTE) -> VerifyResult:
    """
    Run the complete verification suite against an MTE instance.

    Checks performed:
      1. timestamp_local format validity
      2. timestamp_utc format validity
      3. utc_offset format validity
      4. local + offset == UTC consistency (AGBS Timestamp Alignment Verification)
      5. timezone_iana resolves or is UNKNOWN
      6. source_type is a recognized enum value
      7. confidence is a recognized enum value
    """

    # [010] accumulate errors and warnings as we run checks
    errors: list[str] = []
    warnings: list[str] = []
    # [-----END [010]-----]

    # [020] format-level checks for the three time fields
    ok, reason = _validate_local_format(mte.timestamp_local)
    if not ok and reason:
        errors.append(reason)
    ok, reason = _validate_utc_format(mte.timestamp_utc)
    if not ok and reason:
        errors.append(reason)
    ok, reason = _validate_offset_format(mte.utc_offset)
    if not ok and reason:
        errors.append(reason)
    # [-----END [020]-----]

    # [030] consistency check requires all three formats to have passed
    if not errors:
        ok, reason = _check_local_utc_consistency(
            mte.timestamp_local,
            mte.timestamp_utc,
            mte.utc_offset,
        )
        if not ok and reason:
            errors.append(reason)
    # [-----END [030]-----]

    # [040] IANA name check; UNKNOWN is allowed but logged as a warning
    ok, reason = _check_iana_validity(mte.timezone_iana)
    if not ok and reason:
        errors.append(reason)
    elif mte.timezone_iana == "UNKNOWN":
        warnings.append(
            "timezone_iana is 'UNKNOWN'; provenance is reduced (allowed per AGBS MTE Structure)"
        )
    # [-----END [040]-----]

    # [050] enum-membership check on source_type
    if not isinstance(mte.source_type, SourceType):
        errors.append(
            f"source_type must be a SourceType enum member; got {type(mte.source_type).__name__}"
        )
    # [-----END [050]-----]

    # [060] enum-membership check on confidence
    if not isinstance(mte.confidence, Confidence):
        errors.append(
            f"confidence must be a Confidence enum member; got {type(mte.confidence).__name__}"
        )
    # [-----END [060]-----]

    # [070] assemble final result
    return VerifyResult(
        ok=not errors,
        errors=tuple(errors),
        warnings=tuple(warnings),
    )
    # [-----END [070]-----]


# [-----END [200]-----]


# [300] _verify_dict — verification of a dict-shaped MTE (e.g., from manifest)
def _verify_dict(d: dict[str, Any]) -> VerifyResult:
    """
    Verify a dict-shaped MTE by reconstructing an MTE instance and
    delegating to _verify_mte.

    The dict is expected to use the same field names as the MTE dataclass.
    Missing or wrongly-typed fields are reported as errors before the
    full verification runs.
    """

    # [010] required keys per the AGBS MTE Structure rule
    required_keys = (
        "timestamp_local",
        "timestamp_utc",
        "utc_offset",
        "timezone_iana",
        "source_type",
        "source_id",
        "confidence",
    )
    # [-----END [010]-----]

    # [020] check for missing required keys, accumulating errors
    missing = [k for k in required_keys if k not in d]
    if missing:
        return VerifyResult(
            ok=False,
            errors=tuple(f"missing required key: {k!r}" for k in missing),
        )
    # [-----END [020]-----]

    # [030] coerce string source_type and confidence to enum members
    try:
        source_type = SourceType(d["source_type"])
        confidence = Confidence(d["confidence"])
    except ValueError as e:
        return VerifyResult(
            ok=False,
            errors=(f"unrecognized enum value: {e}",),
        )
    # [-----END [030]-----]

    # [040] reconstruct MTE instance and delegate to full verifier
    mte = MTE(
        timestamp_local=d["timestamp_local"],
        timestamp_utc=d["timestamp_utc"],
        utc_offset=d["utc_offset"],
        timezone_iana=d["timezone_iana"],
        source_type=source_type,
        source_id=d["source_id"],
        confidence=confidence,
        extra=d.get("extra", {}),
    )
    return _verify_mte(mte)
    # [-----END [040]-----]


# [-----END [300]-----]


# [400] _verify_utc_string — format-only check for ISO-8601 UTC strings
def _verify_utc_string(value: str) -> VerifyResult:
    """
    Verify a bare ISO-8601 UTC string for format compliance.

    Used when verifying just a timestamp value (e.g., a replay_timestamp
    input) without the surrounding MTE context. Cannot perform consistency
    checks because there is no paired local timestamp or offset.
    """

    # [010] format check via shared validator
    ok, reason = _validate_utc_format(value)
    # [-----END [010]-----]

    # [020] defense-in-depth: re-parse as datetime in case _validate_utc_format's
    #       bounds checks ever diverge from datetime() constructor semantics
    #       (locale changes, stdlib behavior shifts, future regex relaxation).
    #       This block SHOULD be unreachable: _validate_utc_format already runs
    #       both a strict regex match AND a datetime() construction check, which
    #       together cover everything strptime would reject. If this except ever
    #       fires in production, it indicates validator/parser drift and is a
    #       signal worth investigating — not a routine error path.
    #       Per the AGBS SCP rule on explained intent, retained as a canary
    #       rather than removed.
    if ok:
        try:
            datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        except ValueError as e:
            return VerifyResult(
                ok=False,
                errors=(f"timestamp string does not parse: {e}",),
            )
    # [-----END [020]-----]

    # [030] assemble result based on validation outcome
    if ok:
        return VerifyResult(ok=True)
    return VerifyResult(ok=False, errors=(reason,) if reason else ())
    # [-----END [030]-----]


# [-----END [400]-----]
