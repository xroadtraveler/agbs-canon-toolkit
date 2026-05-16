# SPDX-License-Identifier: Apache-2.0
"""
Unit tests for agbs_timestamp.verify.

Covers the public verify() dispatch, VerifyResult dataclass, and the
format/consistency/IANA validators that underpin verification. All checks
are pure-function and require no mocking — no network, no subprocess, no
clock. Time-dependent behaviors are absent from verify.py by design (it
operates on pre-recorded MTE values, not live time).

Per the AGBS Fail-Closed Rule, fail-closed semantics are asserted explicitly
for every validator: bad inputs MUST produce a VerifyResult with ok=False
and a non-empty errors tuple, never a raised exception (except for the
public verify() entry point's type-dispatch fallthrough, which returns a
failing result rather than raising).

Specification reference: docs/timestamp-sources_v0.1.0.md
"""

# [10000] Beacon intent: imports

from __future__ import annotations

from typing import Any

import pytest
from agbs_timestamp.core import MTE, Confidence, SourceType
from agbs_timestamp.verify import (
    VerifyResult,
    _check_iana_validity,
    _check_local_utc_consistency,
    _validate_local_format,
    _validate_offset_format,
    _validate_utc_format,
    _verify_dict,
    _verify_mte,
    _verify_utc_string,
    verify,
)

# [20000] Beacon intent: fixtures


# [100] valid_mte — a fully-formed MTE that passes all verification checks
@pytest.fixture
def valid_mte() -> MTE:
    """
    Return an MTE with all fields set to canonically-valid values.

    Used as the baseline for tests that mutate a single field to verify
    that individual validators catch specific failures. The values here
    are internally consistent per the AGBS Timestamp Alignment Verification rule:
        local 2026-05-03 12:00:00 GMT-0700 + offset -0700 = UTC 19:00:00
    """

    # [010] construct internally-consistent MTE with known-valid values
    return MTE(
        timestamp_local="2026-05-03 12:00:00 GMT-0700",
        timestamp_utc="2026-05-03T19:00:00Z",
        utc_offset="-0700",
        timezone_iana="America/Los_Angeles",
        source_type=SourceType.LOCAL_CLOCK,
        source_id="local:test",
        confidence=Confidence.LOW,
    )
    # [-----END [010]-----]


# [-----END [100]-----]


# [200] valid_mte_dict — dict representation of valid_mte for _verify_dict tests
@pytest.fixture
def valid_mte_dict() -> dict[str, Any]:
    """
    Return a dict-shaped MTE matching valid_mte's field values.

    Enum fields are stored as strings (matching MTE.to_dict() output),
    since _verify_dict is responsible for coercing them back to enum
    members during reconstruction.
    """

    # [010] dict with enum fields as strings (matching to_dict() output)
    return {
        "timestamp_local": "2026-05-03 12:00:00 GMT-0700",
        "timestamp_utc": "2026-05-03T19:00:00Z",
        "utc_offset": "-0700",
        "timezone_iana": "America/Los_Angeles",
        "source_type": "local_clock",
        "source_id": "local:test",
        "confidence": "low",
        "extra": {},
    }
    # [-----END [010]-----]


# [-----END [200]-----]


# [30000] Beacon intent: VerifyResult dataclass tests


# [100] test class for VerifyResult
class TestVerifyResult:
    """VerifyResult dataclass construction, immutability, and truthiness."""

    # [010] test_default_construction — ok-only construction yields empty tuples

    def test_default_construction(self) -> None:
        """VerifyResult(ok=True) MUST default errors and warnings to empty tuples."""

        # [001] construct with only ok flag
        result = VerifyResult(ok=True)
        # [-----END [001]-----]

        # [002] verify default empty tuples
        assert result.ok is True
        assert result.errors == ()
        assert result.warnings == ()
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_explicit_errors_and_warnings — supplied tuples persist
    def test_explicit_errors_and_warnings(self) -> None:
        """Supplied error and warning tuples MUST persist unchanged."""

        # [001] construct with explicit values
        result = VerifyResult(
            ok=False,
            errors=("bad format", "bad offset"),
            warnings=("UNKNOWN tz",),
        )
        # [-----END [001]-----]

        # [002] verify tuple contents preserved
        assert result.ok is False
        assert result.errors == ("bad format", "bad offset")
        assert result.warnings == ("UNKNOWN tz",)
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_truthy_when_ok — bool(result) reflects ok=True
    def test_truthy_when_ok(self) -> None:
        """A passing result MUST be truthy via __bool__."""

        # [001] construct passing result
        result = VerifyResult(ok=True)
        # [-----END [001]-----]

        # [002] verify boolean coercion
        assert bool(result) is True
        assert result  # direct truthiness in conditional
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_falsy_when_not_ok — bool(result) reflects ok=False
    def test_falsy_when_not_ok(self) -> None:
        """A failing result MUST be falsy via __bool__."""

        # [001] construct failing result
        result = VerifyResult(ok=False, errors=("boom",))
        # [-----END [001]-----]

        # [002] verify boolean coercion
        assert bool(result) is False
        assert not result
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_frozen — instances are immutable
    def test_frozen(self) -> None:
        """VerifyResult instances MUST be immutable (frozen dataclass)."""

        # [001] construct instance
        result = VerifyResult(ok=True)
        # [-----END [001]-----]

        # [002] mutation MUST raise
        with pytest.raises((AttributeError, Exception)) as exc_info:
            result.ok = False  # type: ignore[misc]
        assert "frozen" in str(exc_info.value).lower() or isinstance(exc_info.value, AttributeError)
        # [-----END [002]-----]

    # [-----END [050]-----]


# [-----END [100]-----]


# [40000] Beacon intent: _validate_local_format tests


# [100] test class for _validate_local_format
class TestValidateLocalFormat:
    """Format validation for timestamp_local field per the AGBS MTE Structure rule."""

    # [010] test_canonical_negative_offset — well-formed PST timestamp passes
    def test_canonical_negative_offset(self) -> None:
        """Canonical 'YYYY-MM-DD HH:MM:SS GMT-HHMM' MUST pass."""

        # [001] validate canonical PST-style string
        ok, reason = _validate_local_format("2026-05-03 12:00:00 GMT-0700")
        # [-----END [001]-----]

        # [002] verify success with no reason
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_canonical_positive_offset — well-formed JST timestamp passes
    def test_canonical_positive_offset(self) -> None:
        """Canonical 'YYYY-MM-DD HH:MM:SS GMT+HHMM' MUST pass."""

        # [001] validate canonical JST-style string
        ok, reason = _validate_local_format("2026-05-03 12:00:00 GMT+0900")
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_canonical_zero_offset — GMT+0000 passes
    def test_canonical_zero_offset(self) -> None:
        """GMT+0000 form MUST pass (UTC expressed as local with zero offset)."""

        # [001] validate UTC-as-local form
        ok, reason = _validate_local_format("2026-05-03 19:00:00 GMT+0000")
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_missing_seconds_rejected — HH:MM only is invalid
    def test_missing_seconds_rejected(self) -> None:
        """Missing seconds component MUST be rejected per the MTE timestamp precision rule."""

        # [001] validate string lacking seconds
        ok, reason = _validate_local_format("2026-05-03 12:00 GMT-0700")
        # [-----END [001]-----]

        # [002] verify rejection with informative reason
        assert ok is False
        assert reason is not None
        assert "required format" in reason
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_fractional_seconds_rejected — microseconds not allowed
    def test_fractional_seconds_rejected(self) -> None:
        """Fractional seconds MUST be rejected per the AGBS MTE Structure rule."""

        # [001] validate string with fractional seconds
        ok, reason = _validate_local_format("2026-05-03 12:00:00.500 GMT-0700")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_colon_in_offset_rejected — GMT-07:00 not canonical form
    def test_colon_in_offset_rejected(self) -> None:
        """Offset with colon (GMT-07:00) MUST be rejected; canonical is GMT-0700."""

        # [001] validate non-canonical offset form
        ok, reason = _validate_local_format("2026-05-03 12:00:00 GMT-07:00")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [060]-----]

    # [070] test_missing_gmt_prefix_rejected — bare offset rejected
    def test_missing_gmt_prefix_rejected(self) -> None:
        """Offset without 'GMT' prefix MUST be rejected."""

        # [001] validate string lacking GMT literal
        ok, reason = _validate_local_format("2026-05-03 12:00:00 -0700")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [070]-----]

    # [080] test_invalid_month_rejected — calendar validity catches month 13
    def test_invalid_month_rejected(self) -> None:
        """Month > 12 MUST be rejected by the calendar-validity check."""

        # [001] validate string with month 13 (passes regex, fails calendar)
        ok, reason = _validate_local_format("2026-13-03 12:00:00 GMT-0700")
        # [-----END [001]-----]

        # [002] verify rejection with calendar-specific reason
        assert ok is False
        assert reason is not None
        assert "invalid calendar values" in reason
        # [-----END [002]-----]

    # [-----END [080]-----]

    # [090] test_invalid_day_rejected — Feb 30 fails calendar check
    def test_invalid_day_rejected(self) -> None:
        """Calendar-invalid day (Feb 30) MUST be rejected."""

        # [001] validate Feb 30 (passes regex, fails calendar)
        ok, reason = _validate_local_format("2026-02-30 12:00:00 GMT-0700")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        assert "invalid calendar values" in reason
        # [-----END [002]-----]

    # [-----END [090]-----]

    # [100] test_garbage_rejected — completely malformed input
    def test_garbage_rejected(self) -> None:
        """Non-timestamp strings MUST be rejected at the regex stage."""

        # [001] validate obvious garbage
        ok, reason = _validate_local_format("not a timestamp")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        assert "required format" in reason
        # [-----END [002]-----]

    # [-----END [100]-----]


# [-----END [100]-----]


# [50000] Beacon intent: _validate_utc_format tests


# [100] test class for _validate_utc_format
class TestValidateUtcFormat:
    """Format validation for timestamp_utc field per the AGBS MTE Structure rule."""

    # [010] test_canonical_zulu — well-formed Zulu UTC passes
    def test_canonical_zulu(self) -> None:
        """Canonical 'YYYY-MM-DDTHH:MM:SSZ' MUST pass."""

        # [001] validate canonical UTC string
        ok, reason = _validate_utc_format("2026-05-03T19:00:00Z")
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_fractional_seconds_rejected — microseconds not allowed
    def test_fractional_seconds_rejected(self) -> None:
        """Fractional seconds MUST be rejected per the AGBS MTE Structure rule."""

        # [001] validate string with fractional seconds
        ok, reason = _validate_utc_format("2026-05-03T19:00:00.123Z")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        assert "required format" in reason
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_offset_form_rejected — numeric offset rejected; Z required
    def test_offset_form_rejected(self) -> None:
        """Numeric offset (e.g. +00:00) MUST be rejected; Z suffix required."""

        # [001] validate offset-form string
        ok, reason = _validate_utc_format("2026-05-03T19:00:00+00:00")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_space_separator_rejected — must use T, not space
    def test_space_separator_rejected(self) -> None:
        """Space separator between date and time MUST be rejected; T required."""

        # [001] validate space-separated form
        ok, reason = _validate_utc_format("2026-05-03 19:00:00Z")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_missing_seconds_rejected — HH:MM only is invalid
    def test_missing_seconds_rejected(self) -> None:
        """Missing seconds component MUST be rejected per the MTE timestamp precision rule."""

        # [001] validate string lacking seconds
        ok, reason = _validate_utc_format("2026-05-03T19:00Z")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_lowercase_z_rejected — only uppercase Z accepted
    def test_lowercase_z_rejected(self) -> None:
        """Lowercase 'z' suffix MUST be rejected; ISO-8601 specifies uppercase."""

        # [001] validate lowercase-z form
        ok, reason = _validate_utc_format("2026-05-03T19:00:00z")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [060]-----]

    # [070] test_invalid_month_rejected — calendar validity catches month 13
    def test_invalid_month_rejected(self) -> None:
        """Month > 12 MUST be rejected by the calendar-validity check."""

        # [001] validate month-13 string (passes regex, fails calendar)
        ok, reason = _validate_utc_format("2026-13-03T19:00:00Z")
        # [-----END [001]-----]

        # [002] verify rejection with calendar-specific reason
        assert ok is False
        assert reason is not None
        assert "invalid calendar values" in reason
        # [-----END [002]-----]

    # [-----END [070]-----]

    # [080] test_invalid_hour_rejected — hour 25 fails calendar check
    def test_invalid_hour_rejected(self) -> None:
        """Hour > 23 MUST be rejected by the calendar-validity check."""

        # [001] validate hour-25 string
        ok, reason = _validate_utc_format("2026-05-03T25:00:00Z")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        assert "invalid calendar values" in reason
        # [-----END [002]-----]

    # [-----END [080]-----]

    # [090] test_garbage_rejected — completely malformed input
    def test_garbage_rejected(self) -> None:
        """Non-timestamp strings MUST be rejected at the regex stage."""

        # [001] validate obvious garbage
        ok, reason = _validate_utc_format("not-a-timestamp")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        assert "required format" in reason
        # [-----END [002]-----]

    # [-----END [090]-----]


# [-----END [100]-----]


# [60000] Beacon intent: _validate_offset_format tests


# [100] test class for _validate_offset_format
class TestValidateOffsetFormat:
    """Format validation for utc_offset field per the AGBS MTE Structure rule."""

    # [010] test_canonical_negative — well-formed negative offset passes
    def test_canonical_negative(self) -> None:
        """Canonical '-HHMM' MUST pass."""

        # [001] validate canonical negative offset
        ok, reason = _validate_offset_format("-0700")
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_canonical_positive — well-formed positive offset passes
    def test_canonical_positive(self) -> None:
        """Canonical '+HHMM' MUST pass."""

        # [001] validate canonical positive offset
        ok, reason = _validate_offset_format("+0900")
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_canonical_zero — +0000 passes (UTC itself)
    def test_canonical_zero(self) -> None:
        """+0000 MUST pass (UTC offset)."""

        # [001] validate zero offset
        ok, reason = _validate_offset_format("+0000")
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_max_eastern_offset — +1400 is the documented upper bound
    def test_max_eastern_offset(self) -> None:
        """+1400 (Kiribati/LINT) MUST pass at the bounds-check upper limit."""

        # [001] validate maximum-allowed offset (Kiribati Line Islands)
        ok, reason = _validate_offset_format("+1400")
        # [-----END [001]-----]

        # [002] verify success at the upper boundary
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_half_hour_offset — :30 fractional-hour zones pass
    def test_half_hour_offset(self) -> None:
        """Half-hour offsets (e.g. India's +0530) MUST pass."""

        # [001] validate India-style half-hour offset
        ok, reason = _validate_offset_format("+0530")
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_quarter_hour_offset — :45 fractional-hour zones pass
    def test_quarter_hour_offset(self) -> None:
        """Quarter-hour offsets (e.g. Nepal's +0545) MUST pass."""

        # [001] validate Nepal-style quarter-hour offset
        ok, reason = _validate_offset_format("+0545")
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [060]-----]

    # [070] test_missing_sign_rejected — sign character required
    def test_missing_sign_rejected(self) -> None:
        """Offset without leading sign MUST be rejected."""

        # [001] validate sign-less form
        ok, reason = _validate_offset_format("0700")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        assert "required format" in reason
        # [-----END [002]-----]

    # [-----END [070]-----]

    # [080] test_colon_form_rejected — -07:00 not canonical
    def test_colon_form_rejected(self) -> None:
        """Offset with colon (-07:00) MUST be rejected; canonical is -0700."""

        # [001] validate colon-separated form
        ok, reason = _validate_offset_format("-07:00")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [080]-----]

    # [090] test_three_digit_rejected — must be exactly four digits
    def test_three_digit_rejected(self) -> None:
        """Three-digit form (-700) MUST be rejected; four digits required."""

        # [001] validate three-digit form
        ok, reason = _validate_offset_format("-700")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [090]-----]

    # [100] test_hours_out_of_range_rejected — +1500 exceeds upper bound
    def test_hours_out_of_range_rejected(self) -> None:
        """Hours > 14 MUST be rejected by the bounds check."""

        # [001] validate offset with hours = 15
        ok, reason = _validate_offset_format("+1500")
        # [-----END [001]-----]

        # [002] verify rejection with bounds-specific reason
        assert ok is False
        assert reason is not None
        assert "out of range" in reason
        # [-----END [002]-----]

    # [-----END [100]-----]

    # [110] test_minutes_out_of_range_rejected — minutes > 59 rejected
    def test_minutes_out_of_range_rejected(self) -> None:
        """Minutes > 59 MUST be rejected by the bounds check."""

        # [001] validate offset with minutes = 60
        ok, reason = _validate_offset_format("+0560")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        assert "out of range" in reason
        # [-----END [002]-----]

    # [-----END [110]-----]


# [-----END [100]-----]


# [70000] Beacon intent: _check_local_utc_consistency tests


# [100] test class for _check_local_utc_consistency
class TestCheckLocalUtcConsistency:
    """
    Cross-field consistency: local + offset == UTC, per the AGBS Timestamp Alignment Verification rule.

    Inputs to this validator are assumed to have passed format validation;
    these tests therefore exercise only the arithmetic, not the parsing.
    DST-disagreement edge cases are explicitly deferred to v0.2+ per the
    docstring in verify.py and are NOT exercised here.
    """

    # [010] test_canonical_negative_offset_consistent — PST round-trip
    def test_canonical_negative_offset_consistent(self) -> None:
        """Local 12:00 GMT-0700 MUST be consistent with UTC 19:00."""

        # [001] PST: local 12:00 + 7h = UTC 19:00
        ok, reason = _check_local_utc_consistency(
            timestamp_local="2026-05-03 12:00:00 GMT-0700",
            timestamp_utc="2026-05-03T19:00:00Z",
            utc_offset="-0700",
        )
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_canonical_positive_offset_consistent — JST round-trip
    def test_canonical_positive_offset_consistent(self) -> None:
        """Local 12:00 GMT+0900 MUST be consistent with UTC 03:00."""

        # [001] JST: local 12:00 - 9h = UTC 03:00
        ok, reason = _check_local_utc_consistency(
            timestamp_local="2026-05-03 12:00:00 GMT+0900",
            timestamp_utc="2026-05-03T03:00:00Z",
            utc_offset="+0900",
        )
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_zero_offset_consistent — UTC matches itself
    def test_zero_offset_consistent(self) -> None:
        """Local with +0000 offset MUST equal UTC by definition."""

        # [001] zero offset: local and UTC clock values must be identical
        ok, reason = _check_local_utc_consistency(
            timestamp_local="2026-05-03 19:00:00 GMT+0000",
            timestamp_utc="2026-05-03T19:00:00Z",
            utc_offset="+0000",
        )
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_day_rollover_forward — positive offset crosses date forward
    def test_day_rollover_forward(self) -> None:
        """Local 02:00 GMT+0900 on May 3 MUST equal UTC 17:00 on May 2."""

        # [001] subtracting positive offset rolls date backward
        ok, reason = _check_local_utc_consistency(
            timestamp_local="2026-05-03 02:00:00 GMT+0900",
            timestamp_utc="2026-05-02T17:00:00Z",
            utc_offset="+0900",
        )
        # [-----END [001]-----]

        # [002] verify success across the day boundary
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_day_rollover_backward — negative offset crosses date forward
    def test_day_rollover_backward(self) -> None:
        """Local 22:00 GMT-0700 on May 3 MUST equal UTC 05:00 on May 4."""

        # [001] subtracting negative offset rolls date forward
        ok, reason = _check_local_utc_consistency(
            timestamp_local="2026-05-03 22:00:00 GMT-0700",
            timestamp_utc="2026-05-04T05:00:00Z",
            utc_offset="-0700",
        )
        # [-----END [001]-----]

        # [002] verify success across the day boundary in the other direction
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_half_hour_offset_consistent — India fractional offset
    def test_half_hour_offset_consistent(self) -> None:
        """Local 17:30 GMT+0530 MUST be consistent with UTC 12:00."""

        # [001] India: local 17:30 - 5h30m = UTC 12:00
        ok, reason = _check_local_utc_consistency(
            timestamp_local="2026-05-03 17:30:00 GMT+0530",
            timestamp_utc="2026-05-03T12:00:00Z",
            utc_offset="+0530",
        )
        # [-----END [001]-----]

        # [002] verify success on fractional-hour offset
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [060]-----]

    # [070] test_mismatch_rejected — declared UTC differs from derived
    def test_mismatch_rejected(self) -> None:
        """Declared UTC that disagrees with local + offset MUST be rejected."""

        # [001] supply UTC that is one hour off from what offset would derive
        ok, reason = _check_local_utc_consistency(
            timestamp_local="2026-05-03 12:00:00 GMT-0700",
            timestamp_utc="2026-05-03T20:00:00Z",  # off by 1h
            utc_offset="-0700",
        )
        # [-----END [001]-----]

        # [002] verify rejection with informative message
        assert ok is False
        assert reason is not None
        assert "inconsistent" in reason
        assert "derived" in reason
        # [-----END [002]-----]

    # [-----END [070]-----]

    # [080] test_wrong_sign_rejected — sign error in offset surfaces clearly
    def test_wrong_sign_rejected(self) -> None:
        """Sign-flipped offset MUST cause consistency rejection."""

        # [001] declare +0700 when local was actually GMT-0700
        ok, reason = _check_local_utc_consistency(
            timestamp_local="2026-05-03 12:00:00 GMT-0700",
            timestamp_utc="2026-05-03T19:00:00Z",
            utc_offset="+0700",  # wrong sign, but local string still says -0700
        )
        # [-----END [001]-----]

        # [002] verify rejection (offset_delta = +7h, so derived UTC = 05:00)
        assert ok is False
        assert reason is not None
        assert "inconsistent" in reason
        # [-----END [002]-----]

    # [-----END [080]-----]


# [-----END [100]-----]


# [80000] Beacon intent: _check_iana_validity tests


# [100] test class for _check_iana_validity
class TestCheckIanaValidity:
    """IANA timezone name validation per the AGBS MTE Structure rule."""

    # [010] test_unknown_sentinel_passes — canonical UNKNOWN is accepted
    def test_unknown_sentinel_passes(self) -> None:
        """The canonical 'UNKNOWN' sentinel MUST pass per the AGBS MTE Structure rule."""

        # [001] validate the UNKNOWN sentinel
        ok, reason = _check_iana_validity("UNKNOWN")
        # [-----END [001]-----]

        # [002] verify success without ZoneInfo lookup
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_valid_iana_passes — well-known IANA name resolves
    def test_valid_iana_passes(self) -> None:
        """A valid IANA name (America/Los_Angeles) MUST pass."""

        # [001] validate well-known IANA name
        ok, reason = _check_iana_validity("America/Los_Angeles")
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_utc_passes — bare "UTC" is a valid IANA entry
    def test_utc_passes(self) -> None:
        """The bare 'UTC' name MUST pass (valid IANA entry)."""

        # [001] validate UTC as IANA name
        ok, reason = _check_iana_validity("UTC")
        # [-----END [001]-----]

        # [002] verify success
        assert ok is True
        assert reason is None
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_garbage_rejected — non-IANA string fails
    def test_garbage_rejected(self) -> None:
        """A non-IANA string MUST be rejected by the ZoneInfo lookup."""

        # [001] validate obvious garbage
        ok, reason = _check_iana_validity("Not/A/Real/Zone")
        # [-----END [001]-----]

        # [002] verify rejection with informative reason
        assert ok is False
        assert reason is not None
        assert "not a valid IANA name" in reason
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_lowercase_unknown_rejected — sentinel is case-sensitive
    def test_lowercase_unknown_rejected(self) -> None:
        """Lowercase 'unknown' MUST be rejected; sentinel is case-sensitive."""

        # [001] validate lowercase form of the sentinel
        ok, reason = _check_iana_validity("unknown")
        # [-----END [001]-----]

        # [002] verify rejection (lowercase 'unknown' is not a ZoneInfo entry,
        #       and the sentinel comparison is exact-case)
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_empty_string_rejected — empty input fails
    def test_empty_string_rejected(self) -> None:
        """An empty string MUST be rejected by ZoneInfo lookup."""

        # [001] validate empty input
        ok, reason = _check_iana_validity("")
        # [-----END [001]-----]

        # [002] verify rejection
        assert ok is False
        assert reason is not None
        # [-----END [002]-----]

    # [-----END [060]-----]


# [-----END [100]-----]


# [90000] Beacon intent: _verify_mte full-suite tests


# [100] helper — build a mutated MTE from the valid_mte baseline
def _mutate_mte(base: MTE, **overrides: Any) -> MTE:
    """
    Construct a new MTE from base, overriding specified fields.

    Used to produce single-field-failure cases from the valid_mte fixture
    without re-specifying every field. MTE is frozen, so mutation requires
    full reconstruction.
    """

    # [010] gather all base fields and apply overrides
    fields: dict[str, Any] = {
        "timestamp_local": base.timestamp_local,
        "timestamp_utc": base.timestamp_utc,
        "utc_offset": base.utc_offset,
        "timezone_iana": base.timezone_iana,
        "source_type": base.source_type,
        "source_id": base.source_id,
        "confidence": base.confidence,
        "extra": base.extra,
    }
    fields.update(overrides)
    return MTE(**fields)
    # [-----END [010]-----]


# [-----END [100]-----]


# [200] test class for _verify_mte full-suite orchestration
class TestVerifyMTEFullSuite:
    """Full verification orchestration: error accumulation, warning emission, check ordering."""

    # [010] test_canonical_mte_passes — baseline fixture passes all checks
    def test_canonical_mte_passes(self, valid_mte: MTE) -> None:
        """A canonically-valid MTE MUST produce ok=True with no errors or warnings."""

        # [001] verify the baseline fixture
        result = _verify_mte(valid_mte)
        # [-----END [001]-----]

        # [002] verify clean pass
        assert result.ok is True
        assert result.errors == ()
        assert result.warnings == ()
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_bad_local_format_fails — local-format failure surfaces
    def test_bad_local_format_fails(self, valid_mte: MTE) -> None:
        """Malformed timestamp_local MUST cause verification failure."""

        # [001] mutate to invalid local format
        mte = _mutate_mte(valid_mte, timestamp_local="garbage")
        # [-----END [001]-----]

        # [002] verify failure with local-format error
        result = _verify_mte(mte)
        assert result.ok is False
        assert any("timestamp_local" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_bad_utc_format_fails — UTC-format failure surfaces
    def test_bad_utc_format_fails(self, valid_mte: MTE) -> None:
        """Malformed timestamp_utc MUST cause verification failure."""

        # [001] mutate to invalid UTC format
        mte = _mutate_mte(valid_mte, timestamp_utc="2026-05-03T19:00Z")
        # [-----END [001]-----]

        # [002] verify failure with UTC-format error
        result = _verify_mte(mte)
        assert result.ok is False
        assert any("timestamp_utc" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_bad_offset_format_fails — offset-format failure surfaces
    def test_bad_offset_format_fails(self, valid_mte: MTE) -> None:
        """Malformed utc_offset MUST cause verification failure."""

        # [001] mutate to invalid offset format
        mte = _mutate_mte(valid_mte, utc_offset="-7:00")
        # [-----END [001]-----]

        # [002] verify failure with offset-format error
        result = _verify_mte(mte)
        assert result.ok is False
        assert any("utc_offset" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_consistency_failure_surfaces — local/UTC mismatch caught
    def test_consistency_failure_surfaces(self, valid_mte: MTE) -> None:
        """Local+offset != UTC MUST be detected when formats are valid."""

        # [001] mutate UTC to a valid but inconsistent value (off by 1h)
        mte = _mutate_mte(valid_mte, timestamp_utc="2026-05-03T20:00:00Z")
        # [-----END [001]-----]

        # [002] verify consistency-failure error surfaces
        result = _verify_mte(mte)
        assert result.ok is False
        assert any("inconsistent" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_consistency_skipped_when_format_fails — short-circuit contract
    def test_consistency_skipped_when_format_fails(self, valid_mte: MTE) -> None:
        """Consistency check MUST NOT run when any format check has failed."""

        # [001] mutate to bad UTC format AND deliberately inconsistent value
        #       — if consistency check ran, we'd see TWO errors; we should see one
        mte = _mutate_mte(valid_mte, timestamp_utc="garbage")
        # [-----END [001]-----]

        # [002] verify only the format error surfaces, not consistency
        result = _verify_mte(mte)
        assert result.ok is False
        assert not any("inconsistent" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [060]-----]

    # [070] test_unknown_iana_emits_warning — UNKNOWN allowed but flagged
    def test_unknown_iana_emits_warning(self, valid_mte: MTE) -> None:
        """timezone_iana=UNKNOWN MUST pass but emit a warning per the AGBS MTE Structure rule."""

        # [001] mutate IANA to the canonical UNKNOWN sentinel
        mte = _mutate_mte(valid_mte, timezone_iana="UNKNOWN")
        # [-----END [001]-----]

        # [002] verify pass with warning (no errors)
        result = _verify_mte(mte)
        assert result.ok is True
        assert result.errors == ()
        assert any("UNKNOWN" in w for w in result.warnings)
        # [-----END [002]-----]

    # [-----END [070]-----]

    # [080] test_invalid_iana_fails — non-UNKNOWN garbage rejected
    def test_invalid_iana_fails(self, valid_mte: MTE) -> None:
        """A non-UNKNOWN, non-resolvable IANA name MUST fail verification."""

        # [001] mutate to garbage IANA name
        mte = _mutate_mte(valid_mte, timezone_iana="Not/A/Real/Zone")
        # [-----END [001]-----]

        # [002] verify rejection with IANA-specific error
        result = _verify_mte(mte)
        assert result.ok is False
        assert any("IANA" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [080]-----]

    # [090] test_bad_source_type_type_fails — non-enum source_type caught
    def test_bad_source_type_type_fails(self, valid_mte: MTE) -> None:
        """source_type that is not a SourceType enum member MUST fail."""

        # [001] mutate source_type to a raw string (bypasses MTE's type hint at runtime)
        mte = _mutate_mte(valid_mte, source_type="local_clock")
        # [-----END [001]-----]

        # [002] verify rejection with source_type-specific error
        result = _verify_mte(mte)
        assert result.ok is False
        assert any("source_type" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [090]-----]

    # [100] test_bad_confidence_type_fails — non-enum confidence caught
    def test_bad_confidence_type_fails(self, valid_mte: MTE) -> None:
        """confidence that is not a Confidence enum member MUST fail."""

        # [001] mutate confidence to a raw string
        mte = _mutate_mte(valid_mte, confidence="low")
        # [-----END [001]-----]

        # [002] verify rejection with confidence-specific error
        result = _verify_mte(mte)
        assert result.ok is False
        assert any("confidence" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [100]-----]

    # [110] test_multiple_errors_accumulate — all failures surface, not just first
    def test_multiple_errors_accumulate(self, valid_mte: MTE) -> None:
        """Multiple independent failures MUST all surface in errors tuple."""

        # [001] mutate multiple independent fields
        mte = _mutate_mte(
            valid_mte,
            timestamp_local="garbage",
            utc_offset="-7:00",
            timezone_iana="Not/A/Real/Zone",
        )
        # [-----END [001]-----]

        # [002] verify all three error categories surface
        result = _verify_mte(mte)
        assert result.ok is False
        assert any("timestamp_local" in e for e in result.errors)
        assert any("utc_offset" in e for e in result.errors)
        assert any("IANA" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [110]-----]


# [-----END [200]-----]


# [100000] Beacon intent: _verify_dict tests


# [100] test class for _verify_dict
class TestVerifyDict:
    """Dict-shaped MTE verification: key presence, enum coercion, delegation."""

    # [010] test_canonical_dict_passes — well-formed dict passes full suite
    def test_canonical_dict_passes(self, valid_mte_dict: dict[str, Any]) -> None:
        """A canonically-valid MTE dict MUST produce ok=True."""

        # [001] verify the baseline fixture dict
        result = _verify_dict(valid_mte_dict)
        # [-----END [001]-----]

        # [002] verify clean pass
        assert result.ok is True
        assert result.errors == ()
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_missing_single_key_fails — one missing key surfaces
    def test_missing_single_key_fails(self, valid_mte_dict: dict[str, Any]) -> None:
        """A dict missing one required key MUST fail with that key named."""

        # [001] remove a required key from the dict copy
        d = dict(valid_mte_dict)
        del d["timestamp_utc"]
        # [-----END [001]-----]

        # [002] verify failure with the missing-key name surfaced
        result = _verify_dict(d)
        assert result.ok is False
        assert any("timestamp_utc" in e for e in result.errors)
        assert any("missing required key" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_missing_multiple_keys_all_reported — accumulation contract
    def test_missing_multiple_keys_all_reported(self, valid_mte_dict: dict[str, Any]) -> None:
        """Multiple missing keys MUST all surface in the errors tuple."""

        # [001] remove three independent required keys
        d = dict(valid_mte_dict)
        del d["timestamp_local"]
        del d["timestamp_utc"]
        del d["confidence"]
        # [-----END [001]-----]

        # [002] verify all three missing keys are named
        result = _verify_dict(d)
        assert result.ok is False
        assert any("timestamp_local" in e for e in result.errors)
        assert any("timestamp_utc" in e for e in result.errors)
        assert any("confidence" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_unrecognized_source_type_fails — enum coercion catches bad value
    def test_unrecognized_source_type_fails(self, valid_mte_dict: dict[str, Any]) -> None:
        """An unrecognized source_type string MUST fail enum coercion."""

        # [001] mutate to a value not in SourceType
        d = dict(valid_mte_dict)
        d["source_type"] = "not_a_real_source"
        # [-----END [001]-----]

        # [002] verify rejection with enum-coercion error
        result = _verify_dict(d)
        assert result.ok is False
        assert any("unrecognized enum value" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_unrecognized_confidence_fails — enum coercion catches bad value
    def test_unrecognized_confidence_fails(self, valid_mte_dict: dict[str, Any]) -> None:
        """An unrecognized confidence string MUST fail enum coercion."""

        # [001] mutate to a value not in Confidence
        d = dict(valid_mte_dict)
        d["confidence"] = "extremely_certain"
        # [-----END [001]-----]

        # [002] verify rejection
        result = _verify_dict(d)
        assert result.ok is False
        assert any("unrecognized enum value" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_extra_field_optional — missing 'extra' tolerated via .get()
    def test_extra_field_optional(self, valid_mte_dict: dict[str, Any]) -> None:
        """Missing 'extra' field MUST be tolerated and default to {}."""

        # [001] remove the optional 'extra' key
        d = dict(valid_mte_dict)
        del d["extra"]
        # [-----END [001]-----]

        # [002] verify the dict still passes (extra is not in required_keys)
        result = _verify_dict(d)
        assert result.ok is True
        # [-----END [002]-----]

    # [-----END [060]-----]

    # [070] test_delegates_to_mte_verifier — format errors surface from delegate
    def test_delegates_to_mte_verifier(self, valid_mte_dict: dict[str, Any]) -> None:
        """After key+enum checks pass, _verify_dict MUST delegate to _verify_mte."""

        # [001] supply valid keys + enums but malformed timestamp_local
        d = dict(valid_mte_dict)
        d["timestamp_local"] = "garbage"
        # [-----END [001]-----]

        # [002] verify a format error surfaces (proves _verify_mte ran)
        result = _verify_dict(d)
        assert result.ok is False
        assert any("timestamp_local" in e for e in result.errors)
        assert any("required format" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [070]-----]

    # [080] test_short_circuits_on_missing_keys — _verify_mte not called
    def test_short_circuits_on_missing_keys(self, valid_mte_dict: dict[str, Any]) -> None:
        """Missing keys MUST short-circuit before _verify_mte runs.

        Contract: when required keys are absent, only missing-key errors
        surface — no format-validation errors, even if other fields are
        also malformed. This locks in the early-return at _verify_dict's
        [020] block.
        """

        # [001] remove a required key AND introduce a format error elsewhere
        d = dict(valid_mte_dict)
        del d["timestamp_local"]
        d["timestamp_utc"] = "also_garbage"  # would fail format check
        # [-----END [001]-----]

        # [002] verify only missing-key error surfaces, not format error
        result = _verify_dict(d)
        assert result.ok is False
        assert any("missing required key" in e for e in result.errors)
        assert not any("required format" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [080]-----]


# [-----END [100]-----]


# [110000] Beacon intent: _verify_utc_string tests


# [100] test class for _verify_utc_string
class TestVerifyUtcString:
    """ISO-8601 UTC string verification (format-only, no consistency check)."""

    # [010] test_canonical_zulu_passes — well-formed input passes
    def test_canonical_zulu_passes(self) -> None:
        """Canonical 'YYYY-MM-DDTHH:MM:SSZ' MUST pass."""

        # [001] verify canonical string
        result = _verify_utc_string("2026-05-03T19:00:00Z")
        # [-----END [001]-----]

        # [002] verify clean pass
        assert result.ok is True
        assert result.errors == ()
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_format_failure_surfaces — malformed input fails cleanly
    def test_format_failure_surfaces(self) -> None:
        """Malformed UTC string MUST fail with format-specific reason."""

        # [001] verify malformed string
        result = _verify_utc_string("not-a-timestamp")
        # [-----END [001]-----]

        # [002] verify rejection with format error
        assert result.ok is False
        assert any("required format" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_fractional_seconds_rejected — strict format excludes fractions
    def test_fractional_seconds_rejected(self) -> None:
        """Fractional seconds MUST be rejected at the format stage."""

        # [001] verify fractional-seconds string
        result = _verify_utc_string("2026-05-03T19:00:00.500Z")
        # [-----END [001]-----]

        # [002] verify rejection
        assert result.ok is False
        assert any("required format" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_offset_form_rejected — only Z suffix accepted
    def test_offset_form_rejected(self) -> None:
        """Numeric offset (e.g. +00:00) MUST be rejected; Z required."""

        # [001] verify offset-form string
        result = _verify_utc_string("2026-05-03T19:00:00+00:00")
        # [-----END [001]-----]

        # [002] verify rejection
        assert result.ok is False
        assert result.errors  # non-empty
        # [-----END [002]-----]

    # [-----END [040]-----]


# [-----END [100]-----]


# [200] test class for _verify_utc_string defense-in-depth contract
class TestVerifyUtcStringDefenseInDepth:
    """
    Layering contract for _verify_utc_string's two-stage validation.

    _verify_utc_string runs _validate_utc_format first (regex + calendar
    check), then a defense-in-depth strptime re-parse in case the format
    validator's bounds ever diverge from datetime() constructor semantics.

    Per the canary comment in verify.py §400 [020]: the strptime block
    SHOULD be unreachable in practice — _validate_utc_format already runs
    both a strict regex match AND a datetime() construction check, which
    together cover everything strptime would reject. If the strptime
    branch ever fires in production, it signals validator/parser drift
    worth investigating.

    These tests do not attempt to force the canary branch to fire (which
    would require defeating the format validator's calendar check). They
    lock in the layering contract: every calendar-invalid case we can
    construct MUST be caught by _validate_utc_format BEFORE strptime runs.
    """

    # [010] test_invalid_month_caught_by_format_validator — month 13 fails first stage
    def test_invalid_month_caught_by_format_validator(self) -> None:
        """Month 13 MUST be rejected by _validate_utc_format, not strptime."""

        # [001] verify month-13 string (regex passes, calendar fails)
        result = _verify_utc_string("2026-13-03T19:00:00Z")
        # [-----END [001]-----]

        # [002] verify the calendar-validity error surfaces, not the strptime error
        #       — "invalid calendar values" comes from _validate_utc_format's [020]
        #       block; "timestamp string does not parse" would come from strptime
        assert result.ok is False
        assert any("invalid calendar values" in e for e in result.errors)
        assert not any("does not parse" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_invalid_day_caught_by_format_validator — Feb 30 fails first stage
    def test_invalid_day_caught_by_format_validator(self) -> None:
        """Feb 30 MUST be rejected by _validate_utc_format, not strptime."""

        # [001] verify Feb 30 string
        result = _verify_utc_string("2026-02-30T19:00:00Z")
        # [-----END [001]-----]

        # [002] verify calendar-validity error surfaces, not strptime error
        assert result.ok is False
        assert any("invalid calendar values" in e for e in result.errors)
        assert not any("does not parse" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_invalid_hour_caught_by_format_validator — hour 25 fails first stage
    def test_invalid_hour_caught_by_format_validator(self) -> None:
        """Hour 25 MUST be rejected by _validate_utc_format, not strptime."""

        # [001] verify hour-25 string
        result = _verify_utc_string("2026-05-03T25:00:00Z")
        # [-----END [001]-----]

        # [002] verify calendar-validity error surfaces, not strptime error
        assert result.ok is False
        assert any("invalid calendar values" in e for e in result.errors)
        assert not any("does not parse" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_invalid_minute_caught_by_format_validator — minute 60 fails first stage
    def test_invalid_minute_caught_by_format_validator(self) -> None:
        """Minute 60 MUST be rejected by _validate_utc_format, not strptime."""

        # [001] verify minute-60 string
        result = _verify_utc_string("2026-05-03T19:60:00Z")
        # [-----END [001]-----]

        # [002] verify calendar-validity error surfaces
        assert result.ok is False
        assert any("invalid calendar values" in e for e in result.errors)
        assert not any("does not parse" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_invalid_second_caught_by_format_validator — second 60 fails first stage
    def test_invalid_second_caught_by_format_validator(self) -> None:
        """Second 60 MUST be rejected by _validate_utc_format, not strptime.

        Python's datetime() constructor does not accept leap seconds
        (second=60), so this is a true calendar-invalid case for our
        purposes. Locking this in matters because future Python releases
        could theoretically widen the constructor's acceptance — if that
        ever happens and our validator stays strict, the canary contract
        would still hold; if both widen, this test will surface the drift.
        """

        # [001] verify second-60 string
        result = _verify_utc_string("2026-05-03T19:00:60Z")
        # [-----END [001]-----]

        # [002] verify calendar-validity error surfaces
        assert result.ok is False
        assert any("invalid calendar values" in e for e in result.errors)
        assert not any("does not parse" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [050]-----]


# [-----END [200]-----]


# [120000] Beacon intent: verify() public dispatch tests


# [100] test class for verify() type dispatch
class TestVerifyDispatch:
    """Public verify() entry-point dispatch on input type."""

    # [010] test_mte_dispatches_to_mte_verifier — MTE instance routed correctly
    def test_mte_dispatches_to_mte_verifier(self, valid_mte: MTE) -> None:
        """An MTE instance MUST be routed to _verify_mte."""

        # [001] dispatch a valid MTE through the public entry point
        result = verify(valid_mte)
        # [-----END [001]-----]

        # [002] verify clean pass (matches _verify_mte happy path)
        assert result.ok is True
        assert result.errors == ()
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_dict_dispatches_to_dict_verifier — dict routed correctly
    def test_dict_dispatches_to_dict_verifier(self, valid_mte_dict: dict[str, Any]) -> None:
        """A dict MUST be routed to _verify_dict."""

        # [001] dispatch a valid dict through the public entry point
        result = verify(valid_mte_dict)
        # [-----END [001]-----]

        # [002] verify clean pass
        assert result.ok is True
        assert result.errors == ()
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_str_dispatches_to_string_verifier — str routed correctly
    def test_str_dispatches_to_string_verifier(self) -> None:
        """A str MUST be routed to _verify_utc_string."""

        # [001] dispatch a valid UTC string through the public entry point
        result = verify("2026-05-03T19:00:00Z")
        # [-----END [001]-----]

        # [002] verify clean pass
        assert result.ok is True
        assert result.errors == ()
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_failing_mte_propagates — errors from delegate surface
    def test_failing_mte_propagates(self, valid_mte: MTE) -> None:
        """Errors from the underlying verifier MUST propagate through verify()."""

        # [001] mutate to a malformed MTE and dispatch
        bad = _mutate_mte(valid_mte, timestamp_local="garbage")
        result = verify(bad)
        # [-----END [001]-----]

        # [002] verify failure propagates with delegate's error content
        assert result.ok is False
        assert any("timestamp_local" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_failing_dict_propagates — errors from dict-verifier surface
    def test_failing_dict_propagates(self, valid_mte_dict: dict[str, Any]) -> None:
        """Errors from _verify_dict MUST propagate through verify()."""

        # [001] mutate dict to be missing a key and dispatch
        d = dict(valid_mte_dict)
        del d["timestamp_utc"]
        result = verify(d)
        # [-----END [001]-----]

        # [002] verify failure propagates
        assert result.ok is False
        assert any("missing required key" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_failing_string_propagates — errors from string-verifier surface
    def test_failing_string_propagates(self) -> None:
        """Errors from _verify_utc_string MUST propagate through verify()."""

        # [001] dispatch a malformed string
        result = verify("not-a-timestamp")
        # [-----END [001]-----]

        # [002] verify failure propagates
        assert result.ok is False
        assert any("required format" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [060]-----]

    # [070] test_unknown_type_fails_closed — non-dispatchable input rejected
    def test_unknown_type_fails_closed(self) -> None:
        """An input of unsupported type MUST fail closed, not raise."""

        # [001] dispatch an int (no matching isinstance branch)
        result = verify(12345)  # type: ignore[arg-type]
        # [-----END [001]-----]

        # [002] verify failure with type-specific error
        assert result.ok is False
        assert any("expects MTE, dict, or str" in e for e in result.errors)
        assert any("int" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [070]-----]

    # [080] test_none_input_fails_closed — None falls through to type-error path
    def test_none_input_fails_closed(self) -> None:
        """None input MUST fail closed via the type-dispatch fallthrough."""

        # [001] dispatch None (no matching isinstance branch)
        result = verify(None)  # type: ignore[arg-type]
        # [-----END [001]-----]

        # [002] verify failure with NoneType error
        assert result.ok is False
        assert any("NoneType" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [080]-----]

    # [090] test_list_input_fails_closed — list falls through to type-error path
    def test_list_input_fails_closed(self) -> None:
        """List input MUST fail closed via the type-dispatch fallthrough."""

        # [001] dispatch a list (no matching isinstance branch)
        result = verify([1, 2, 3])  # type: ignore[arg-type]
        # [-----END [001]-----]

        # [002] verify failure with list error
        assert result.ok is False
        assert any("list" in e for e in result.errors)
        # [-----END [002]-----]

    # [-----END [090]-----]


# [-----END [100]-----]
