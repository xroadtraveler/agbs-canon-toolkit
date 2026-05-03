# SPDX-License-Identifier: Apache-2.0
"""
Unit tests for agbs_timestamp.core.

Covers the MTE dataclass, SourceType and Confidence enums, and the
acquire() public entry point. Network-dependent and time-dependent
behaviors are mocked.
"""

# [10000] Beacon intent: imports

from __future__ import annotations

from typing import Any

import pytest
from freezegun import freeze_time

from agbs_timestamp.core import MTE, Confidence, SourceType, acquire
from agbs_timestamp.sources import LadderConfig, TimestampAcquisitionError


# [20000] Beacon intent: fixtures

# [100] minimal_config — minimal LadderConfig with only deterministic rungs


@pytest.fixture
def minimal_config() -> LadderConfig:
    """
    Return a LadderConfig with only the replay and manual_entry rungs active.

    These two rungs do not touch the system clock, network, or subprocess
    APIs, making them safe and deterministic for unit tests of acquire().
    """

    # [010] construct config with replay + manual_entry only
    return LadderConfig(
        rung_order=["replay", "manual_entry"],
        rung_disabled=[],
    )
    # [-----END [010]-----]


# [-----END [100]-----]


# [200] local_only_config — LadderConfig pinned to the local_clock rung


@pytest.fixture
def local_only_config() -> LadderConfig:
    """
    Return a LadderConfig with only the local_clock rung active.

    Useful for testing the always-succeeds fallthrough behavior in
    combination with @freeze_time decorators.
    """

    # [010] construct config with local_clock only
    return LadderConfig(
        rung_order=["local_clock"],
        rung_disabled=[],
    )
    # [-----END [010]-----]


# [-----END [200]-----]


# [30000] Beacon intent: SourceType enum tests

# [100] test class for SourceType


class TestSourceType:
    """SourceType enum value and behavior checks."""

    # [010] test_canonical_values — confirm string values match spec §12.1

    def test_canonical_values(self) -> None:
        """Each SourceType member's value MUST match its spec §12.1 string."""

        # [001] map of enum members to their canonical spec strings
        expected = {
            SourceType.REPLAY: "replay",
            SourceType.RFC3161_TSA: "rfc3161_tsa",
            SourceType.NTP_SYNC_VERIFIED: "ntp_sync_verified",
            SourceType.NTP_DIRECT_VERIFIED: "ntp_direct_verified",
            SourceType.LOCAL_CLOCK: "local_clock",
            SourceType.MANUAL_ENTRY: "manual_entry",
        }
        # [-----END [001]-----]

        # [002] iterate and assert each pairing
        for member, value in expected.items():
            assert member.value == value
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_str_equality — StrEnum members compare equal to their values

    def test_str_equality(self) -> None:
        """StrEnum members MUST compare equal to their string values."""

        # [001] direct equality check between enum and raw string
        assert SourceType.REPLAY == "replay"
        assert SourceType.LOCAL_CLOCK == "local_clock"
        # [-----END [001]-----]

    # [-----END [020]-----]

    # [030] test_member_count — guard against accidental rung additions

    def test_member_count(self) -> None:
        """SourceType MUST have exactly six members per spec §5."""

        # [001] count enum members; six rungs defined
        assert len(SourceType) == 6
        # [-----END [001]-----]

    # [-----END [030]-----]


# [-----END [100]-----]


# [40000] Beacon intent: Confidence enum tests

# [100] test class for Confidence


class TestConfidence:
    """Confidence enum value and behavior checks."""

    # [010] test_canonical_values — confirm string values match spec §12.3

    def test_canonical_values(self) -> None:
        """Each Confidence member's value MUST match its spec §12.3 string."""

        # [001] direct equality assertions for the three confidence levels
        assert Confidence.HIGH.value == "high"
        assert Confidence.MEDIUM.value == "medium"
        assert Confidence.LOW.value == "low"
        # [-----END [001]-----]

    # [-----END [010]-----]

    # [020] test_member_count — guard against accidental confidence additions

    def test_member_count(self) -> None:
        """Confidence MUST have exactly three members per spec §12.3."""

        # [001] count enum members
        assert len(Confidence) == 3
        # [-----END [001]-----]

    # [-----END [020]-----]


# [-----END [100]-----]


# [50000] Beacon intent: MTE dataclass tests

# [100] helper — build a minimal valid MTE for tests


def _make_mte(**overrides: Any) -> MTE:
    """
    Construct an MTE with sensible defaults, overriding any fields
    specified by keyword args. Used to keep individual tests focused.
    """

    # [010] base field values that produce a valid, internally consistent MTE
    defaults: dict[str, Any] = {
        "timestamp_local": "2026-05-03 12:00:00 GMT-0700",
        "timestamp_utc": "2026-05-03T19:00:00Z",
        "utc_offset": "-0700",
        "timezone_iana": "America/Los_Angeles",
        "source_type": SourceType.LOCAL_CLOCK,
        "source_id": "local:test",
        "confidence": Confidence.LOW,
    }
    defaults.update(overrides)
    return MTE(**defaults)
    # [-----END [010]-----]


# [-----END [100]-----]


# [200] test class for MTE dataclass


class TestMTE:
    """MTE dataclass construction, immutability, and serialization."""

    # [010] test_construction — fields persist as supplied

    def test_construction(self) -> None:
        """MTE fields MUST persist exactly as constructed."""

        # [001] build instance with explicit values
        mte = _make_mte()
        # [-----END [001]-----]

        # [002] verify each field survives construction unchanged
        assert mte.timestamp_local == "2026-05-03 12:00:00 GMT-0700"
        assert mte.timestamp_utc == "2026-05-03T19:00:00Z"
        assert mte.utc_offset == "-0700"
        assert mte.timezone_iana == "America/Los_Angeles"
        assert mte.source_type == SourceType.LOCAL_CLOCK
        assert mte.source_id == "local:test"
        assert mte.confidence == Confidence.LOW
        assert mte.extra == {}
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_frozen — instances are immutable per AGBS §4355

    def test_frozen(self) -> None:
        """MTE instances MUST be immutable (latching discipline §4355)."""

        # [001] build instance
        mte = _make_mte()
        # [-----END [001]-----]

        # [002] mutation MUST raise FrozenInstanceError or AttributeError
        with pytest.raises((AttributeError, Exception)) as exc_info:
            mte.timestamp_utc = "2026-01-01T00:00:00Z"  # type: ignore[misc]
        assert "frozen" in str(exc_info.value).lower() or isinstance(
            exc_info.value, AttributeError
        )
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_to_dict_roundtrip — to_dict produces JSON-safe representation

    def test_to_dict_roundtrip(self) -> None:
        """to_dict() MUST produce a dict with enum values as strings."""

        # [001] build instance and convert
        mte = _make_mte(extra={"ntp_offset_ms": 12})
        d = mte.to_dict()
        # [-----END [001]-----]

        # [002] verify enum fields are stringified
        assert d["source_type"] == "local_clock"
        assert d["confidence"] == "low"
        # [-----END [002]-----]

        # [003] verify other fields survive unchanged
        assert d["timestamp_utc"] == "2026-05-03T19:00:00Z"
        assert d["extra"] == {"ntp_offset_ms": 12}
        # [-----END [003]-----]

    # [-----END [030]-----]

    # [040] test_extra_default — extra defaults to empty dict, not None

    def test_extra_default(self) -> None:
        """extra MUST default to {} when not supplied."""

        # [001] construct without explicit extra
        mte = _make_mte()
        # [-----END [001]-----]

        # [002] verify default
        assert mte.extra == {}
        assert isinstance(mte.extra, dict)
        # [-----END [002]-----]

    # [-----END [040]-----]


# [-----END [200]-----]


# [60000] Beacon intent: acquire() entry point tests

# [100] test class for acquire() with replay rung


class TestAcquireReplay:
    """Tests for acquire() reaching Rung 1 (replay)."""

    # [010] test_replay_succeeds — replay produces high-confidence MTE

    def test_replay_succeeds(self, minimal_config: LadderConfig) -> None:
        """Acquire MUST return a high-confidence MTE when replay inputs supplied."""

        # [001] invoke acquire with valid replay inputs
        mte = acquire(
            replay_timestamp="2026-05-01T15:59:59Z",
            replay_provenance="test:from_test_suite",
            config=minimal_config,
        )
        # [-----END [001]-----]

        # [002] verify rung-1 attribution and high confidence
        assert mte.source_type == SourceType.REPLAY
        assert mte.confidence == Confidence.HIGH
        assert mte.source_id == "test:from_test_suite"
        # [-----END [002]-----]

        # [003] verify timestamp value preserved
        assert mte.timestamp_utc == "2026-05-01T15:59:59Z"
        # [-----END [003]-----]

    # [-----END [010]-----]

    # [020] test_replay_without_provenance_falls_through — provenance required

    def test_replay_without_provenance_falls_through(
        self, minimal_config: LadderConfig
    ) -> None:
        """Replay without provenance MUST NOT activate Rung 1."""

        # [001] supply timestamp but no provenance; with no manual fallback,
        #       acquire MUST fail closed
        with pytest.raises(TimestampAcquisitionError):
            acquire(
                replay_timestamp="2026-05-01T15:59:59Z",
                config=minimal_config,
            )
        # [-----END [001]-----]

    # [-----END [020]-----]

    # [030] test_replay_falls_through_to_manual

    def test_replay_falls_through_to_manual(
        self, minimal_config: LadderConfig
    ) -> None:
        """When replay is incomplete and manual is supplied, Rung 6 wins."""

        # [001] supply manual but no replay provenance; manual_entry MUST activate
        mte = acquire(
            replay_timestamp="2026-05-01T15:59:59Z",  # no provenance, ignored
            manual_timestamp="2026-05-02T10:00:00Z",
            config=minimal_config,
        )
        # [-----END [001]-----]

        # [002] verify rung-6 attribution
        assert mte.source_type == SourceType.MANUAL_ENTRY
        assert mte.confidence == Confidence.LOW
        assert mte.timestamp_utc == "2026-05-02T10:00:00Z"
        # [-----END [002]-----]

    # [-----END [030]-----]


# [-----END [100]-----]


# [200] test class for acquire() with local clock fallthrough


class TestAcquireLocalClock:
    """Tests for acquire() reaching Rung 5 (local clock) under freeze."""

    # [010] test_local_clock_under_freeze — frozen time produces deterministic output

    @freeze_time("2026-05-03T19:00:00Z")
    def test_local_clock_under_freeze(
        self, local_only_config: LadderConfig
    ) -> None:
        """Local clock rung MUST produce a deterministic MTE under freeze_time."""

        # [001] invoke acquire under frozen time
        mte = acquire(config=local_only_config)
        # [-----END [001]-----]

        # [002] verify rung-5 attribution
        assert mte.source_type == SourceType.LOCAL_CLOCK
        assert mte.confidence == Confidence.LOW
        # [-----END [002]-----]

        # [003] verify UTC timestamp matches frozen value
        assert mte.timestamp_utc == "2026-05-03T19:00:00Z"
        # [-----END [003]-----]

    # [-----END [010]-----]


# [-----END [200]-----]


# [300] test class for acquire() error paths


class TestAcquireErrors:
    """Tests for acquire() failure modes."""

    # [010] test_all_rungs_fail_raises — empty config produces error

    def test_all_rungs_fail_raises(self) -> None:
        """Acquire MUST fail closed when no rung succeeds."""

        # [001] config with disabled-only rung
        cfg = LadderConfig(
            rung_order=["replay"],
            rung_disabled=["replay"],
        )
        # [-----END [001]-----]

        # [002] expect TimestampAcquisitionError
        with pytest.raises(TimestampAcquisitionError) as exc_info:
            acquire(config=cfg)
        # [-----END [002]-----]

        # [003] verify error includes diagnostic data
        assert exc_info.value.attempted
        assert exc_info.value.attempted[0][0] == "replay"
        # [-----END [003]-----]

    # [-----END [010]-----]

    # [020] test_malformed_replay_timestamp — bad input fails through cleanly

    def test_malformed_replay_timestamp(
        self, minimal_config: LadderConfig
    ) -> None:
        """Malformed replay_timestamp MUST cause Rung 1 to fail (not crash)."""

        # [001] supply provenance + invalid timestamp; expect fail-closed
        with pytest.raises(TimestampAcquisitionError) as exc_info:
            acquire(
                replay_timestamp="not-a-timestamp",
                replay_provenance="test:bad",
                config=minimal_config,
            )
        # [-----END [001]-----]

        # [002] verify the failure was attributed to invalid input
        attempted = dict(exc_info.value.attempted)
        assert "replay" in attempted
        assert "invalid input" in attempted["replay"]
        # [-----END [002]-----]

    # [-----END [020]-----]


# [-----END [300]-----]