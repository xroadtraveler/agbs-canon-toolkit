# SPDX-License-Identifier: Apache-2.0
"""
Unit tests for agbs_timestamp.sources.

Covers the Mint Authority Ladder (MAL) rung implementations, configuration
loading from TOML and environment variables, the ladder walker, and the
TimestampAcquisitionError diagnostic surface.

Network and subprocess interactions are mocked via monkeypatch. Time-
dependent behaviors are pinned with freezegun where deterministic output
is required. Per AGBS §4404 (agbs-4404), fail-closed semantics are
asserted explicitly across rung-failure paths.

Specification reference: docs/timestamp-sources_v0.1.0.md
"""

# [10000] Beacon intent: imports

from __future__ import annotations

import logging
import socket
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun import freeze_time

from agbs_timestamp.core import MTE, Confidence, SourceType
from agbs_timestamp.sources import (
    LadderConfig,
    TimestampAcquisitionError,
    _apply_env_overrides,
    _build_mte_from_datetime,
    _coerce_env_value,
    _config_path,
    _dispatch_rung,
    _local_now,
    _parse_iso_utc,
    _query_os_ntp_sync_status,
    _resolve_iana_name,
    _try_local_clock,
    _try_manual_entry,
    _try_ntp_direct,
    _try_ntp_sync_verified,
    _try_replay,
    _try_rfc3161_tsa,
    load_default_config,
    walk_ladder,
)


# [20000] Beacon intent: fixtures

# [100] default_config — vanilla LadderConfig with all defaults


@pytest.fixture
def default_config() -> LadderConfig:
    """Return a LadderConfig with all default values for direct rung tests."""

    # [010] construct with no overrides
    return LadderConfig()
    # [-----END [010]-----]


# [-----END [100]-----]


# [200] clean_env — strip AGBS_TIMESTAMP_* variables for the duration of a test


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Remove all AGBS_TIMESTAMP_* environment variables for the test.

    Prevents the developer's local environment from leaking into tests
    that inspect _apply_env_overrides or load_default_config behavior.
    """

    # [010] enumerate current env and delete prefix matches
    import os

    for key in list(os.environ):
        if key.startswith("AGBS_TIMESTAMP_"):
            monkeypatch.delenv(key, raising=False)
    # [-----END [010]-----]


# [-----END [200]-----]


# [30000] Beacon intent: LadderConfig dataclass tests

# [100] test class for LadderConfig


class TestLadderConfig:
    """LadderConfig dataclass construction, defaults, and immutability."""

    # [010] test_default_rung_order — defaults match spec §13.1

    def test_default_rung_order(self) -> None:
        """Default rung_order MUST list all six rungs in spec §13.1 order."""

        # [001] construct with no overrides
        cfg = LadderConfig()
        # [-----END [001]-----]

        # [002] verify exact ordering
        assert cfg.rung_order == [
            "replay",
            "rfc3161_tsa",
            "ntp_sync_verified",
            "ntp_direct_verified",
            "local_clock",
            "manual_entry",
        ]
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_default_scalars — non-list defaults match spec §13.1

    def test_default_scalars(self) -> None:
        """Default scalar fields MUST match spec §13.1 values."""

        # [001] construct and assert each scalar
        cfg = LadderConfig()
        assert cfg.rfc3161_timeout_seconds == 10
        assert cfg.ntp_servers == ["pool.ntp.org"]
        assert cfg.ntp_tolerance_ms == 50
        assert cfg.ntp_timeout_seconds == 5
        assert cfg.privacy_host_token == "local"
        # [-----END [001]-----]

    # [-----END [020]-----]

    # [030] test_frozen — instances are immutable

    def test_frozen(self) -> None:
        """LadderConfig instances MUST be immutable."""

        # [001] construct instance
        cfg = LadderConfig()
        # [-----END [001]-----]

        # [002] mutation MUST raise (frozen=True dataclass)
        with pytest.raises((AttributeError, Exception)) as exc_info:
            cfg.ntp_tolerance_ms = 999  # type: ignore[misc]
        assert "frozen" in str(exc_info.value).lower() or isinstance(
            exc_info.value, AttributeError
        )
        # [-----END [002]-----]

    # [-----END [030]-----]


# [-----END [100]-----]


# [40000] Beacon intent: _config_path tests

# [100] test class for _config_path


class TestConfigPath:
    """Platform-aware config-path resolution."""

    # [010] test_explicit_override — AGBS_TIMESTAMP_CONFIG wins over platform default

    def test_explicit_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """AGBS_TIMESTAMP_CONFIG env var MUST short-circuit platform detection."""

        # [001] set explicit override
        monkeypatch.setenv("AGBS_TIMESTAMP_CONFIG", "/tmp/custom/timestamp.toml")
        # [-----END [001]-----]

        # [002] verify path matches override exactly
        assert _config_path() == Path("/tmp/custom/timestamp.toml")
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_linux_xdg_path — uses XDG_CONFIG_HOME when set

    def test_linux_xdg_path(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        """Linux path MUST honor XDG_CONFIG_HOME when present."""

        # [001] mock platform.system and set XDG var
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Linux")
        monkeypatch.setenv("XDG_CONFIG_HOME", "/custom/xdg")
        # [-----END [001]-----]

        # [002] verify resolved path
        assert _config_path() == Path("/custom/xdg/agbs-toolkit/timestamp.toml")
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_linux_xdg_fallback — falls back to ~/.config when XDG unset

    def test_linux_xdg_fallback(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        """Linux path MUST fall back to ~/.config when XDG_CONFIG_HOME is unset."""

        # [001] mock platform and unset XDG
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Linux")
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
        monkeypatch.setattr(
            "agbs_timestamp.sources.Path.home", lambda: Path("/home/test")
        )
        # [-----END [001]-----]

        # [002] verify fallback path
        assert _config_path() == Path("/home/test/.config/agbs-toolkit/timestamp.toml")
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_macos_path — uses Library/Application Support

    def test_macos_path(self, monkeypatch: pytest.MonkeyPatch, clean_env: None) -> None:
        """macOS path MUST use ~/Library/Application Support."""

        # [001] mock platform and home
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Darwin")
        monkeypatch.setattr(
            "agbs_timestamp.sources.Path.home", lambda: Path("/Users/test")
        )
        # [-----END [001]-----]

        # [002] verify resolved path
        expected = Path(
            "/Users/test/Library/Application Support/agbs-toolkit/timestamp.toml"
        )
        assert _config_path() == expected
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_windows_appdata — honors APPDATA env var

    def test_windows_appdata(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        """Windows path MUST honor APPDATA when present."""

        # [001] mock platform and set APPDATA
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Windows")
        monkeypatch.setenv("APPDATA", "C:/Users/test/AppData/Roaming")
        # [-----END [001]-----]

        # [002] verify resolved path
        expected = Path("C:/Users/test/AppData/Roaming/agbs-toolkit/timestamp.toml")
        assert _config_path() == expected
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_windows_appdata_fallback — falls back when APPDATA unset

    def test_windows_appdata_fallback(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        """Windows path MUST fall back to home AppData when APPDATA unset."""

        # [001] mock platform, unset APPDATA, mock home
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Windows")
        monkeypatch.delenv("APPDATA", raising=False)
        monkeypatch.setattr(
            "agbs_timestamp.sources.Path.home", lambda: Path("C:/Users/test")
        )
        # [-----END [001]-----]

        # [002] verify resolved path
        expected = Path("C:/Users/test/AppData/Roaming/agbs-toolkit/timestamp.toml")
        assert _config_path() == expected
        # [-----END [002]-----]

    # [-----END [060]-----]


# [-----END [100]-----]


# [50000] Beacon intent: _coerce_env_value and _apply_env_overrides tests

# [100] test class for _coerce_env_value


class TestCoerceEnvValue:
    """Type-coercion behavior for env-var string values."""

    # [010] test_positive_int — pure digits coerce to int

    def test_positive_int(self) -> None:
        """Pure-digit strings MUST coerce to int."""

        # [001] direct coercion check
        assert _coerce_env_value("42") == 42
        assert isinstance(_coerce_env_value("42"), int)
        # [-----END [001]-----]

    # [-----END [010]-----]

    # [020] test_negative_int — leading-minus digits coerce to int

    def test_negative_int(self) -> None:
        """Leading-minus digit strings MUST coerce to negative int."""

        # [001] direct coercion check
        assert _coerce_env_value("-7") == -7
        # [-----END [001]-----]

    # [-----END [020]-----]

    # [030] test_bool_true_false — case-insensitive literal match

    def test_bool_true_false(self) -> None:
        """Case-insensitive 'true'/'false' MUST coerce to bool."""

        # [001] verify all four casing variants
        assert _coerce_env_value("true") is True
        assert _coerce_env_value("TRUE") is True
        assert _coerce_env_value("false") is False
        assert _coerce_env_value("False") is False
        # [-----END [001]-----]

    # [-----END [030]-----]

    # [040] test_list_csv — comma-separated strings coerce to list

    def test_list_csv(self) -> None:
        """Comma-separated strings MUST coerce to list of stripped strings."""

        # [001] verify list output and whitespace stripping
        assert _coerce_env_value("a,b,c") == ["a", "b", "c"]
        assert _coerce_env_value("foo, bar , baz") == ["foo", "bar", "baz"]
        # [-----END [001]-----]

    # [-----END [040]-----]

    # [050] test_string_passthrough — unmatched strings pass through unchanged

    def test_string_passthrough(self) -> None:
        """Strings matching no pattern MUST pass through unchanged."""

        # [001] verify raw string survives
        assert _coerce_env_value("hello") == "hello"
        assert _coerce_env_value("not-an-int") == "not-an-int"
        # [-----END [001]-----]

    # [-----END [050]-----]


# [-----END [100]-----]


# [200] test class for _apply_env_overrides


class TestApplyEnvOverrides:
    """Environment-variable override merging into config dict."""

    # [010] test_known_section — vars matching known sections are merged

    def test_known_section(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        """AGBS_TIMESTAMP_NTP_TOLERANCE_MS MUST land in cfg['ntp']['tolerance_ms']."""

        # [001] set env var
        monkeypatch.setenv("AGBS_TIMESTAMP_NTP_TOLERANCE_MS", "100")
        # [-----END [001]-----]

        # [002] apply overrides to empty dict and verify nesting
        result = _apply_env_overrides({})
        assert result["ntp"]["tolerance_ms"] == 100
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_unknown_section_ignored — non-matching prefixes silently dropped

    def test_unknown_section_ignored(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        """Vars with unknown section prefix MUST be ignored, not raise."""

        # [001] set env var with unknown section
        monkeypatch.setenv("AGBS_TIMESTAMP_FUTURE_FEATURE_X", "foo")
        # [-----END [001]-----]

        # [002] verify result dict is empty (no KeyError, no insertion)
        result = _apply_env_overrides({})
        assert "future" not in result
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_config_path_var_skipped — AGBS_TIMESTAMP_CONFIG never merged

    def test_config_path_var_skipped(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        """AGBS_TIMESTAMP_CONFIG MUST be excluded from override merging."""

        # [001] set the path-override var (which has no section to merge into)
        monkeypatch.setenv("AGBS_TIMESTAMP_CONFIG", "/tmp/x.toml")
        # [-----END [001]-----]

        # [002] verify it was not merged
        result = _apply_env_overrides({})
        assert result == {}
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_multiple_sections — vars distribute across known sections

    def test_multiple_sections(
        self, monkeypatch: pytest.MonkeyPatch, clean_env: None
    ) -> None:
        """Multiple env vars MUST distribute across their respective sections."""

        # [001] set vars across three sections
        monkeypatch.setenv(
            "AGBS_TIMESTAMP_MAL_DISABLED", "rfc3161_tsa,ntp_direct_verified"
        )
        monkeypatch.setenv("AGBS_TIMESTAMP_RFC3161_TIMEOUT_SECONDS", "20")
        monkeypatch.setenv("AGBS_TIMESTAMP_PRIVACY_HOST_TOKEN", "ci-runner")
        # [-----END [001]-----]

        # [002] apply and verify section distribution
        result = _apply_env_overrides({})
        assert result["mal"]["disabled"] == ["rfc3161_tsa", "ntp_direct_verified"]
        assert result["rfc3161"]["timeout_seconds"] == 20
        assert result["privacy"]["host_token"] == "ci-runner"
        # [-----END [002]-----]

    # [-----END [040]-----]


# [-----END [200]-----]


# [60000] Beacon intent: load_default_config tests

# [100] test class for load_default_config


class TestLoadDefaultConfig:
    """Top-level config loader: TOML on disk + env overrides."""

    # [010] test_no_config_file_uses_defaults — missing file falls back cleanly

    def test_no_config_file_uses_defaults(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        clean_env: None,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Missing config file MUST produce defaults and log INFO message."""

        # [001] point config path at non-existent file
        nonexistent = tmp_path / "absent.toml"
        monkeypatch.setenv("AGBS_TIMESTAMP_CONFIG", str(nonexistent))
        # [-----END [001]-----]

        # [002] load with caplog at INFO level
        with caplog.at_level(logging.INFO, logger="agbs_timestamp.sources"):
            cfg = load_default_config()
        # [-----END [002]-----]

        # [003] verify defaults preserved and INFO log emitted
        assert cfg == LadderConfig()
        assert any("using built-in defaults" in r.message for r in caplog.records)
        # [-----END [003]-----]

    # [-----END [010]-----]

    # [020] test_toml_file_loaded — present file is parsed

    def test_toml_file_loaded(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        clean_env: None,
    ) -> None:
        """Present TOML file MUST be parsed and merged into LadderConfig."""

        # [001] write a TOML file with non-default values
        toml_path = tmp_path / "timestamp.toml"
        toml_path.write_text(
            "[mal]\n"
            'order = ["local_clock", "manual_entry"]\n'
            'disabled = ["rfc3161_tsa"]\n'
            "\n"
            "[ntp]\n"
            'servers = ["time.example.com"]\n'
            "tolerance_ms = 250\n"
            "\n"
            "[privacy]\n"
            'host_token = "redacted"\n'
        )
        monkeypatch.setenv("AGBS_TIMESTAMP_CONFIG", str(toml_path))
        # [-----END [001]-----]

        # [002] load and verify each merged field
        cfg = load_default_config()
        assert cfg.rung_order == ["local_clock", "manual_entry"]
        assert cfg.rung_disabled == ["rfc3161_tsa"]
        assert cfg.ntp_servers == ["time.example.com"]
        assert cfg.ntp_tolerance_ms == 250
        assert cfg.privacy_host_token == "redacted"
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_env_override_beats_toml — env var wins over file

    def test_env_override_beats_toml(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        clean_env: None,
    ) -> None:
        """Env-var override MUST take precedence over TOML file value."""

        # [001] write TOML with one value, set env with another
        toml_path = tmp_path / "timestamp.toml"
        toml_path.write_text("[ntp]\ntolerance_ms = 50\n")
        monkeypatch.setenv("AGBS_TIMESTAMP_CONFIG", str(toml_path))
        monkeypatch.setenv("AGBS_TIMESTAMP_NTP_TOLERANCE_MS", "300")
        # [-----END [001]-----]

        # [002] env value wins
        cfg = load_default_config()
        assert cfg.ntp_tolerance_ms == 300
        # [-----END [002]-----]

    # [-----END [030]-----]


# [-----END [100]-----]


# [70000] Beacon intent: helpers — _build_mte, _resolve_iana_name, _parse_iso_utc, _local_now

# [100] test class for _build_mte_from_datetime


class TestBuildMTEFromDatetime:
    """MTE construction from datetime, including AGBS §4352 truncation."""

    # [010] test_naive_datetime_raises — fail-closed on missing tzinfo

    def test_naive_datetime_raises(self) -> None:
        """Naive datetime MUST raise ValueError per fail-closed discipline."""

        # [001] construct naive datetime
        naive = datetime(2026, 5, 3, 12, 0, 0)
        # [-----END [001]-----]

        # [002] expect ValueError
        with pytest.raises(ValueError, match="timezone-aware"):
            _build_mte_from_datetime(
                naive,
                source_type=SourceType.LOCAL_CLOCK,
                source_id="test",
                confidence=Confidence.LOW,
            )
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_microseconds_truncated — sub-second precision dropped

    def test_microseconds_truncated(self) -> None:
        """Microseconds MUST be stripped per AGBS §4352 (agbs-4352)."""

        # [001] build datetime with microseconds in PST
        tz = ZoneInfo("America/Los_Angeles")
        dt = datetime(2026, 5, 3, 12, 0, 0, 999999, tzinfo=tz)
        # [-----END [001]-----]

        # [002] construct MTE
        mte = _build_mte_from_datetime(
            dt,
            source_type=SourceType.LOCAL_CLOCK,
            source_id="test",
            confidence=Confidence.LOW,
        )
        # [-----END [002]-----]

        # [003] verify timestamps lack any sub-second indicator
        assert "." not in mte.timestamp_local
        assert mte.timestamp_utc.endswith(":00Z")
        # [-----END [003]-----]

    # [-----END [020]-----]

    # [030] test_negative_offset_format — UTC offset string ±HHMM

    def test_negative_offset_format(self) -> None:
        """Negative UTC offsets MUST format as -HHMM."""

        # [001] PST = UTC-7 in May (DST)
        tz = ZoneInfo("America/Los_Angeles")
        dt = datetime(2026, 5, 3, 12, 0, 0, tzinfo=tz)
        # [-----END [001]-----]

        # [002] construct MTE and verify offset format
        mte = _build_mte_from_datetime(
            dt,
            source_type=SourceType.LOCAL_CLOCK,
            source_id="test",
            confidence=Confidence.LOW,
        )
        assert mte.utc_offset == "-0700"
        assert "GMT-0700" in mte.timestamp_local
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_positive_offset_format — UTC offset string +HHMM

    def test_positive_offset_format(self) -> None:
        """Positive UTC offsets MUST format as +HHMM."""

        # [001] Tokyo = UTC+9
        tz = ZoneInfo("Asia/Tokyo")
        dt = datetime(2026, 5, 3, 12, 0, 0, tzinfo=tz)
        # [-----END [001]-----]

        # [002] construct MTE and verify offset format
        mte = _build_mte_from_datetime(
            dt,
            source_type=SourceType.LOCAL_CLOCK,
            source_id="test",
            confidence=Confidence.LOW,
        )
        assert mte.utc_offset == "+0900"
        assert "GMT+0900" in mte.timestamp_local
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_zero_offset_format — UTC itself formats as +0000

    def test_zero_offset_format(self) -> None:
        """UTC datetime MUST format with +0000 offset."""

        # [001] UTC datetime
        dt = datetime(2026, 5, 3, 12, 0, 0, tzinfo=UTC)
        # [-----END [001]-----]

        # [002] construct MTE and verify offset
        mte = _build_mte_from_datetime(
            dt,
            source_type=SourceType.LOCAL_CLOCK,
            source_id="test",
            confidence=Confidence.LOW,
        )
        assert mte.utc_offset == "+0000"
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_extra_passthrough — extra dict is preserved

    def test_extra_passthrough(self) -> None:
        """Supplied extra dict MUST be preserved on the MTE."""

        # [001] construct with extra
        dt = datetime(2026, 5, 3, 12, 0, 0, tzinfo=UTC)
        mte = _build_mte_from_datetime(
            dt,
            source_type=SourceType.NTP_DIRECT_VERIFIED,
            source_id="test",
            confidence=Confidence.MEDIUM,
            extra={"ntp_offset_ms": 17},
        )
        # [-----END [001]-----]

        # [002] verify extra preserved
        assert mte.extra == {"ntp_offset_ms": 17}
        # [-----END [002]-----]

    # [-----END [060]-----]

    # [070] test_extra_default_empty — None extra normalized to {}

    def test_extra_default_empty(self) -> None:
        """Omitted extra MUST default to empty dict, not None."""

        # [001] construct without extra
        dt = datetime(2026, 5, 3, 12, 0, 0, tzinfo=UTC)
        mte = _build_mte_from_datetime(
            dt,
            source_type=SourceType.LOCAL_CLOCK,
            source_id="test",
            confidence=Confidence.LOW,
        )
        # [-----END [001]-----]

        # [002] verify extra is empty dict
        assert mte.extra == {}
        # [-----END [002]-----]

    # [-----END [070]-----]


# [-----END [100]-----]


# [200] test class for _resolve_iana_name


class TestResolveIanaName:
    """IANA timezone name extraction priority."""

    # [010] test_zoneinfo_returns_key — ZoneInfo path is preferred

    def test_zoneinfo_returns_key(self) -> None:
        """ZoneInfo tzinfo MUST yield its key directly."""

        # [001] datetime with ZoneInfo
        dt = datetime(2026, 5, 3, 12, 0, 0, tzinfo=ZoneInfo("Europe/Berlin"))
        # [-----END [001]-----]

        # [002] verify key returned
        assert _resolve_iana_name(dt) == "Europe/Berlin"
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_tzlocal_fallback — non-ZoneInfo defers to tzlocal

    def test_tzlocal_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Non-ZoneInfo tzinfo MUST consult tzlocal for IANA name."""

        # [001] inject fake tzlocal module
        fake_tzlocal = SimpleNamespace(get_localzone_name=lambda: "America/Denver")
        monkeypatch.setitem(sys.modules, "tzlocal", fake_tzlocal)
        # [-----END [001]-----]

        # [002] datetime using stdlib timezone (not ZoneInfo)
        dt = datetime(2026, 5, 3, 12, 0, 0, tzinfo=timezone(timedelta(hours=-7)))
        # [-----END [002]-----]

        # [003] verify tzlocal value returned
        assert _resolve_iana_name(dt) == "America/Denver"
        # [-----END [003]-----]

    # [-----END [020]-----]

    # [030] test_unknown_fallback — failure path returns canonical UNKNOWN

    def test_unknown_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Both resolution attempts failing MUST yield 'UNKNOWN'."""

        # [001] inject fake tzlocal that returns empty string
        fake_tzlocal = SimpleNamespace(get_localzone_name=lambda: "")
        monkeypatch.setitem(sys.modules, "tzlocal", fake_tzlocal)
        # [-----END [001]-----]

        # [002] datetime using stdlib timezone
        dt = datetime(2026, 5, 3, 12, 0, 0, tzinfo=timezone(timedelta(hours=0)))
        # [-----END [002]-----]

        # [003] verify UNKNOWN returned
        assert _resolve_iana_name(dt) == "UNKNOWN"
        # [-----END [003]-----]

    # [-----END [030]-----]

    # [040] test_tzlocal_raises — exception path also returns UNKNOWN

    def test_tzlocal_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """tzlocal raising MUST be caught and yield 'UNKNOWN'."""

        # [001] inject fake tzlocal whose call raises
        def _raise() -> str:
            raise RuntimeError("simulated tzlocal failure")

        fake_tzlocal = SimpleNamespace(get_localzone_name=_raise)
        monkeypatch.setitem(sys.modules, "tzlocal", fake_tzlocal)
        # [-----END [001]-----]

        # [002] datetime using stdlib timezone
        dt = datetime(2026, 5, 3, 12, 0, 0, tzinfo=timezone(timedelta(hours=0)))
        # [-----END [002]-----]

        # [003] verify UNKNOWN returned without exception escaping
        assert _resolve_iana_name(dt) == "UNKNOWN"
        # [-----END [003]-----]

    # [-----END [040]-----]


# [-----END [200]-----]


# [300] test class for _parse_iso_utc


class TestParseISOUtc:
    """Strict ISO-8601 Zulu UTC parser."""

    # [010] test_valid_string — well-formed input parses

    def test_valid_string(self) -> None:
        """Valid 'YYYY-MM-DDTHH:MM:SSZ' MUST parse to UTC datetime."""

        # [001] parse and verify result
        dt = _parse_iso_utc("2026-05-03T19:00:00Z")
        assert dt == datetime(2026, 5, 3, 19, 0, 0, tzinfo=UTC)
        # [-----END [001]-----]

    # [-----END [010]-----]

    # [020] test_fractional_seconds_rejected — strict format excludes fractions

    def test_fractional_seconds_rejected(self) -> None:
        """Fractional seconds MUST be rejected by the strict regex."""

        # [001] expect ValueError on fractional input
        with pytest.raises(ValueError, match="strict ISO-8601"):
            _parse_iso_utc("2026-05-03T19:00:00.123Z")
        # [-----END [001]-----]

    # [-----END [020]-----]

    # [030] test_offset_form_rejected — only Z suffix accepted

    def test_offset_form_rejected(self) -> None:
        """Numeric offset (e.g. +00:00) MUST be rejected; Z required."""

        # [001] expect ValueError
        with pytest.raises(ValueError, match="strict ISO-8601"):
            _parse_iso_utc("2026-05-03T19:00:00+00:00")
        # [-----END [001]-----]

    # [-----END [030]-----]

    # [040] test_garbage_rejected — non-timestamp strings raise

    def test_garbage_rejected(self) -> None:
        """Non-timestamp strings MUST raise ValueError."""

        # [001] expect ValueError
        with pytest.raises(ValueError):
            _parse_iso_utc("not-a-timestamp")
        # [-----END [001]-----]

    # [-----END [040]-----]


# [-----END [300]-----]


# [400] test class for _local_now


class TestLocalNow:
    """Current-time helper returns timezone-aware datetime."""

    # [010] test_returns_aware_datetime — tzinfo is set

    def test_returns_aware_datetime(self) -> None:
        """_local_now() MUST return a timezone-aware datetime."""

        # [001] call helper and verify tzinfo
        dt = _local_now()
        assert dt.tzinfo is not None
        # [-----END [001]-----]

    # [-----END [010]-----]

    # [020] test_under_freeze — frozen time produces deterministic value

    @freeze_time("2026-05-03T19:00:00Z")
    def test_under_freeze(self) -> None:
        """_local_now() MUST honor freeze_time for deterministic tests."""

        # [001] call helper under freeze and verify UTC equivalence
        dt = _local_now()
        assert dt.astimezone(UTC) == datetime(2026, 5, 3, 19, 0, 0, tzinfo=UTC)
        # [-----END [001]-----]

    # [-----END [020]-----]


# [-----END [400]-----]


# [80000] Beacon intent: rung implementations — direct unit tests

# [100] test class for Rung 1 (replay)


class TestRungReplay:
    """Rung 1 — replay with provenance."""

    # [010] test_both_inputs_present — happy path produces high-confidence MTE

    def test_both_inputs_present(self) -> None:
        """Both replay_timestamp and replay_provenance MUST yield Rung 1 MTE."""

        # [001] invoke with both inputs
        mte = _try_replay(
            replay_timestamp="2026-05-01T15:59:59Z",
            replay_provenance="test:source",
        )
        # [-----END [001]-----]

        # [002] verify attribution and confidence
        assert mte is not None
        assert mte.source_type == SourceType.REPLAY
        assert mte.confidence == Confidence.HIGH
        assert mte.source_id == "test:source"
        assert mte.timestamp_utc == "2026-05-01T15:59:59Z"
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_missing_timestamp_returns_none — incomplete inputs fall through

    def test_missing_timestamp_returns_none(self) -> None:
        """Missing replay_timestamp MUST return None (rung not applicable)."""

        # [001] invoke with provenance only
        result = _try_replay(replay_timestamp=None, replay_provenance="test:src")
        # [-----END [001]-----]

        # [002] verify None
        assert result is None
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_missing_provenance_returns_none — bare timestamp not replay

    def test_missing_provenance_returns_none(self) -> None:
        """Missing replay_provenance MUST return None per spec §6.2."""

        # [001] invoke with timestamp only
        result = _try_replay(
            replay_timestamp="2026-05-01T15:59:59Z",
            replay_provenance=None,
        )
        # [-----END [001]-----]

        # [002] verify None
        assert result is None
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_malformed_timestamp_raises — caller treats ValueError as failure

    def test_malformed_timestamp_raises(self) -> None:
        """Malformed replay_timestamp MUST raise ValueError for caller diagnostic."""

        # [001] expect ValueError propagation
        with pytest.raises(ValueError):
            _try_replay(
                replay_timestamp="garbage",
                replay_provenance="test:src",
            )
        # [-----END [001]-----]

    # [-----END [040]-----]


# [-----END [100]-----]


# [200] test class for Rung 2 (RFC 3161 TSA, stubbed)


class TestRungRFC3161:
    """Rung 2 — RFC 3161 TSA (STUBBED in v0.1)."""

    # [010] test_stub_returns_none — stub never produces an MTE

    def test_stub_returns_none(self, default_config: LadderConfig) -> None:
        """v0.1 stub MUST return None unconditionally."""

        # [001] invoke with default (empty) endpoints
        result = _try_rfc3161_tsa(default_config)
        # [-----END [001]-----]

        # [002] verify None
        assert result is None
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_warning_when_endpoints_configured — user intent surfaced as WARNING

    def test_warning_when_endpoints_configured(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Configured endpoints MUST emit a WARNING log entry while stubbed."""

        # [001] config with endpoints
        cfg = LadderConfig(rfc3161_endpoints=["https://tsa.example.com"])
        # [-----END [001]-----]

        # [002] invoke under caplog at WARNING level
        with caplog.at_level(logging.WARNING, logger="agbs_timestamp.sources"):
            result = _try_rfc3161_tsa(cfg)
        # [-----END [002]-----]

        # [003] verify None and warning emitted
        assert result is None
        assert any("stubbed" in r.message.lower() for r in caplog.records)
        # [-----END [003]-----]

    # [-----END [020]-----]


# [-----END [200]-----]


# [300] test class for Rung 3 (NTP sync-verified)


class TestRungNtpSyncVerified:
    """Rung 3 — local clock if OS reports NTP sync."""

    # [010] test_sync_reports_yes_produces_mte — happy path

    def test_sync_reports_yes_produces_mte(
        self,
        monkeypatch: pytest.MonkeyPatch,
        default_config: LadderConfig,
    ) -> None:
        """OS reporting synchronized MUST yield medium-confidence MTE."""

        # [001] stub OS sync query to return True
        monkeypatch.setattr(
            "agbs_timestamp.sources._query_os_ntp_sync_status", lambda: True
        )
        # [-----END [001]-----]

        # [002] invoke under freeze for deterministic timestamp
        with freeze_time("2026-05-03T19:00:00Z"):
            mte = _try_ntp_sync_verified(default_config)
        # [-----END [002]-----]

        # [003] verify attribution
        assert mte is not None
        assert mte.source_type == SourceType.NTP_SYNC_VERIFIED
        assert mte.confidence == Confidence.MEDIUM
        assert mte.source_id == "ntp_synced:local"
        # [-----END [003]-----]

    # [-----END [010]-----]

    # [020] test_sync_reports_no_returns_none — fall-through path

    def test_sync_reports_no_returns_none(
        self,
        monkeypatch: pytest.MonkeyPatch,
        default_config: LadderConfig,
    ) -> None:
        """OS reporting unsynchronized MUST return None."""

        # [001] stub OS sync query to return False
        monkeypatch.setattr(
            "agbs_timestamp.sources._query_os_ntp_sync_status", lambda: False
        )
        # [-----END [001]-----]

        # [002] verify None
        assert _try_ntp_sync_verified(default_config) is None
        # [-----END [002]-----]

    # [-----END [020]-----]


# [-----END [300]-----]


# [400] test class for _query_os_ntp_sync_status


class TestQueryOSNtpSyncStatus:
    """Platform-specific subprocess-based sync detection."""

    # [010] test_linux_synchronized — timedatectl reports yes

    def test_linux_synchronized(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Linux timedatectl returning 'yes' MUST yield True."""

        # [001] mock platform and subprocess
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Linux")

        def _fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=args[0], returncode=0, stdout="yes\n", stderr=""
            )

        monkeypatch.setattr("agbs_timestamp.sources.subprocess.run", _fake_run)
        # [-----END [001]-----]

        # [002] verify True
        assert _query_os_ntp_sync_status() is True
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_linux_unsynchronized — timedatectl reports no

    def test_linux_unsynchronized(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Linux timedatectl returning 'no' MUST yield False."""

        # [001] mock platform and subprocess
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Linux")

        def _fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=args[0], returncode=0, stdout="no\n", stderr=""
            )

        monkeypatch.setattr("agbs_timestamp.sources.subprocess.run", _fake_run)
        # [-----END [001]-----]

        # [002] verify False
        assert _query_os_ntp_sync_status() is False
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_linux_nonzero_exit — non-zero return code yields False

    def test_linux_nonzero_exit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """timedatectl exiting non-zero MUST yield False regardless of stdout."""

        # [001] mock platform and subprocess with non-zero exit
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Linux")

        def _fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=args[0], returncode=1, stdout="yes\n", stderr=""
            )

        monkeypatch.setattr("agbs_timestamp.sources.subprocess.run", _fake_run)
        # [-----END [001]-----]

        # [002] verify False
        assert _query_os_ntp_sync_status() is False
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_macos_on — systemsetup reports On

    def test_macos_on(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """macOS systemsetup '... On' MUST yield True."""

        # [001] mock platform and subprocess
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Darwin")

        def _fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=args[0],
                returncode=0,
                stdout="Network Time: On\n",
                stderr="",
            )

        monkeypatch.setattr("agbs_timestamp.sources.subprocess.run", _fake_run)
        # [-----END [001]-----]

        # [002] verify True
        assert _query_os_ntp_sync_status() is True
        # [-----END [002]-----]

    # [-----END [040]-----]

    # [050] test_macos_off — systemsetup reports Off
    #
    # KNOWN BUG in sources.py _query_os_ntp_sync_status (Darwin branch):
    #   The parser uses `"on" in result.stdout.lower().split(":")[-1]`, which
    #   matches the substring "on" inside the word "off". For stdout
    #   "Network Time: Off", the segment after the colon is " off", and
    #   `"on" in " off"` is True — so the function incorrectly reports
    #   synchronized. This is a contract violation per spec §8.3.
    #
    # Marked xfail to lock in the failing case as executable documentation.
    # When the parser is fixed (suggested: token match or "on" suffix check),
    # remove the xfail marker. Tracked separately from the test-suite work.

    @pytest.mark.xfail(
        reason="sources.py Darwin parser: 'on' substring matches inside 'off'",
        strict=True,
    )
    def test_macos_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """macOS systemsetup '... Off' MUST yield False."""

        # [001] mock platform and subprocess
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Darwin")

        def _fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=args[0],
                returncode=0,
                stdout="Network Time: Off\n",
                stderr="",
            )

        monkeypatch.setattr("agbs_timestamp.sources.subprocess.run", _fake_run)
        # [-----END [001]-----]

        # [002] verify False (currently fails due to parser bug — see xfail above)
        assert _query_os_ntp_sync_status() is False
        # [-----END [002]-----]

    # [-----END [050]-----]

    # [060] test_windows_synchronized — w32tm reports leap indicator 0

    def test_windows_synchronized(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Windows w32tm 'Leap Indicator: 0' MUST yield True."""

        # [001] mock platform and subprocess
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Windows")

        def _fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=args[0],
                returncode=0,
                stdout="Leap Indicator: 0(no warning)\nStratum: 3\n",
                stderr="",
            )

        monkeypatch.setattr("agbs_timestamp.sources.subprocess.run", _fake_run)
        # [-----END [001]-----]

        # [002] verify True
        assert _query_os_ntp_sync_status() is True
        # [-----END [002]-----]

    # [-----END [060]-----]

    # [070] test_windows_unsynchronized — w32tm reports non-zero leap indicator

    def test_windows_unsynchronized(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Windows w32tm 'Leap Indicator: 3' MUST yield False."""

        # [001] mock platform and subprocess
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Windows")

        def _fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=args[0],
                returncode=0,
                stdout="Leap Indicator: 3(unsynchronized)\nStratum: 0\n",
                stderr="",
            )

        monkeypatch.setattr("agbs_timestamp.sources.subprocess.run", _fake_run)
        # [-----END [001]-----]

        # [002] verify False
        assert _query_os_ntp_sync_status() is False
        # [-----END [002]-----]

    # [-----END [070]-----]

    # [080] test_subprocess_filenotfound — missing tool yields False

    def test_subprocess_filenotfound(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """FileNotFoundError from subprocess MUST be caught and yield False."""

        # [001] mock platform and subprocess to raise
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Linux")

        def _fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            raise FileNotFoundError("timedatectl not present")

        monkeypatch.setattr("agbs_timestamp.sources.subprocess.run", _fake_run)
        # [-----END [001]-----]

        # [002] verify False without exception escaping
        assert _query_os_ntp_sync_status() is False
        # [-----END [002]-----]

    # [-----END [080]-----]

    # [090] test_subprocess_timeout — TimeoutExpired yields False

    def test_subprocess_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """subprocess TimeoutExpired MUST be caught and yield False."""

        # [001] mock platform and subprocess to time out
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "Linux")

        def _fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            raise subprocess.TimeoutExpired(cmd="timedatectl", timeout=2)

        monkeypatch.setattr("agbs_timestamp.sources.subprocess.run", _fake_run)
        # [-----END [001]-----]

        # [002] verify False
        assert _query_os_ntp_sync_status() is False
        # [-----END [002]-----]

    # [-----END [090]-----]

    # [100] test_unsupported_platform — unknown system yields False

    def test_unsupported_platform(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Unsupported platform MUST yield False without subprocess invocation."""

        # [001] mock platform to unsupported value
        monkeypatch.setattr("agbs_timestamp.sources.platform.system", lambda: "FreeBSD")
        # [-----END [001]-----]

        # [002] verify False
        assert _query_os_ntp_sync_status() is False
        # [-----END [002]-----]

    # [-----END [100]-----]


# [-----END [400]-----]


# [500] test class for Rung 4 (NTP direct-query)


class TestRungNtpDirect:
    """Rung 4 — direct NTP query with offset tolerance check."""

    # [010] test_ntplib_missing_returns_none — late-import failure handled

    def test_ntplib_missing_returns_none(
        self,
        monkeypatch: pytest.MonkeyPatch,
        default_config: LadderConfig,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Missing ntplib MUST cause Rung 4 to return None and warn."""

        # [001] simulate ImportError by removing ntplib from sys.modules
        #       and inserting a stub that raises on import attribute access
        monkeypatch.setitem(sys.modules, "ntplib", None)
        # [-----END [001]-----]

        # [002] invoke under caplog
        with caplog.at_level(logging.WARNING, logger="agbs_timestamp.sources"):
            result = _try_ntp_direct(default_config)
        # [-----END [002]-----]

        # [003] verify None and warning
        assert result is None
        assert any("ntplib not installed" in r.message for r in caplog.records)
        # [-----END [003]-----]

    # [-----END [010]-----]

    # [020] test_offset_within_tolerance_yields_mte — happy path

    def test_offset_within_tolerance_yields_mte(
        self, monkeypatch: pytest.MonkeyPatch, default_config: LadderConfig
    ) -> None:
        """Offset within tolerance MUST produce a medium-confidence MTE."""

        # [001] inject fake ntplib with in-tolerance offset
        class _FakeResponse:
            offset = 0.012  # 12 ms

        class _FakeClient:
            def request(self, *_args: Any, **_kwargs: Any) -> _FakeResponse:
                return _FakeResponse()

        class _FakeNTPException(Exception):
            pass

        fake_ntplib = SimpleNamespace(
            NTPClient=_FakeClient,
            NTPException=_FakeNTPException,
        )
        monkeypatch.setitem(sys.modules, "ntplib", fake_ntplib)
        # [-----END [001]-----]

        # [002] invoke under freeze for deterministic timestamp
        with freeze_time("2026-05-03T19:00:00Z"):
            mte = _try_ntp_direct(default_config)
        # [-----END [002]-----]

        # [003] verify attribution and offset recorded in extra
        assert mte is not None
        assert mte.source_type == SourceType.NTP_DIRECT_VERIFIED
        assert mte.confidence == Confidence.MEDIUM
        assert mte.source_id == "ntp_direct:pool.ntp.org"
        assert mte.extra == {"ntp_offset_ms": 12}
        # [-----END [003]-----]

    # [-----END [020]-----]

    # [030] test_offset_outside_tolerance_returns_none — strict tolerance enforcement

    def test_offset_outside_tolerance_returns_none(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Offset outside tolerance MUST cause fall-through to None."""

        # [001] inject fake ntplib with out-of-tolerance offset (500 ms)
        class _FakeResponse:
            offset = 0.5

        class _FakeClient:
            def request(self, *_args: Any, **_kwargs: Any) -> _FakeResponse:
                return _FakeResponse()

        class _FakeNTPException(Exception):
            pass

        fake_ntplib = SimpleNamespace(
            NTPClient=_FakeClient,
            NTPException=_FakeNTPException,
        )
        monkeypatch.setitem(sys.modules, "ntplib", fake_ntplib)
        # [-----END [001]-----]

        # [002] config with default 50 ms tolerance
        cfg = LadderConfig(ntp_tolerance_ms=50)
        # [-----END [002]-----]

        # [003] verify None
        assert _try_ntp_direct(cfg) is None
        # [-----END [003]-----]

    # [-----END [030]-----]

    # [040] test_socket_error_skips_server — transport failure does not raise

    def test_socket_error_skips_server(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """socket.gaierror from NTPClient.request MUST cause server skip."""

        # [001] inject fake ntplib that raises gaierror
        class _FakeClient:
            def request(self, *_args: Any, **_kwargs: Any) -> Any:
                raise socket.gaierror("simulated DNS failure")

        class _FakeNTPException(Exception):
            pass

        fake_ntplib = SimpleNamespace(
            NTPClient=_FakeClient,
            NTPException=_FakeNTPException,
        )
        monkeypatch.setitem(sys.modules, "ntplib", fake_ntplib)
        # [-----END [001]-----]

        # [002] config with single server; all servers fail; expect None
        cfg = LadderConfig(ntp_servers=["unreachable.example.com"])
        # [-----END [002]-----]

        # [003] verify None without exception escaping
        assert _try_ntp_direct(cfg) is None
        # [-----END [003]-----]

    # [-----END [040]-----]

    # [050] test_first_server_fails_second_succeeds — multi-server fallback

    def test_first_server_fails_second_succeeds(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """First server failing MUST not prevent second server from being tried."""

        # [001] inject fake client that raises on first server, succeeds on second
        class _FakeResponse:
            offset = 0.005  # 5 ms

        class _FakeClient:
            def __init__(self) -> None:
                self.calls = 0

            def request(self, server: str, **_kwargs: Any) -> _FakeResponse:
                self.calls += 1
                if self.calls == 1:
                    raise socket.gaierror("first fails")
                return _FakeResponse()

        class _FakeNTPException(Exception):
            pass

        fake_ntplib = SimpleNamespace(
            NTPClient=_FakeClient,
            NTPException=_FakeNTPException,
        )
        monkeypatch.setitem(sys.modules, "ntplib", fake_ntplib)
        # [-----END [001]-----]

        # [002] config with two servers
        cfg = LadderConfig(ntp_servers=["bad.example.com", "good.example.com"])
        # [-----END [002]-----]

        # [003] verify second server's MTE is returned
        with freeze_time("2026-05-03T19:00:00Z"):
            mte = _try_ntp_direct(cfg)
        assert mte is not None
        assert mte.source_id == "ntp_direct:good.example.com"
        # [-----END [003]-----]

    # [-----END [050]-----]


# [-----END [500]-----]


# [600] test class for Rung 5 (local clock)


class TestRungLocalClock:
    """Rung 5 — unverified local clock."""

    # [010] test_always_succeeds — fallthrough always produces an MTE

    @freeze_time("2026-05-03T19:00:00Z")
    def test_always_succeeds(self, default_config: LadderConfig) -> None:
        """Local clock rung MUST always produce a low-confidence MTE."""

        # [001] invoke
        mte = _try_local_clock(default_config)
        # [-----END [001]-----]

        # [002] verify attribution
        assert mte is not None
        assert mte.source_type == SourceType.LOCAL_CLOCK
        assert mte.confidence == Confidence.LOW
        assert mte.source_id == "local:local"
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_privacy_host_token_used — config token surfaces in source_id

    @freeze_time("2026-05-03T19:00:00Z")
    def test_privacy_host_token_used(self) -> None:
        """source_id MUST embed the configured privacy_host_token."""

        # [001] config with custom token
        cfg = LadderConfig(privacy_host_token="ci-runner-7")
        # [-----END [001]-----]

        # [002] invoke and verify
        mte = _try_local_clock(cfg)
        assert mte is not None
        assert mte.source_id == "local:ci-runner-7"
        # [-----END [002]-----]

    # [-----END [020]-----]


# [-----END [600]-----]


# [700] test class for Rung 6 (manual entry)


class TestRungManualEntry:
    """Rung 6 — user-supplied timestamp without provenance."""

    # [010] test_manual_supplied_yields_mte — happy path

    def test_manual_supplied_yields_mte(self) -> None:
        """Supplied manual_timestamp MUST yield a low-confidence MTE."""

        # [001] invoke with manual timestamp
        mte = _try_manual_entry(manual_timestamp="2026-05-02T10:00:00Z")
        # [-----END [001]-----]

        # [002] verify attribution
        assert mte is not None
        assert mte.source_type == SourceType.MANUAL_ENTRY
        assert mte.confidence == Confidence.LOW
        assert mte.source_id == "manual"
        assert mte.timestamp_utc == "2026-05-02T10:00:00Z"
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_no_manual_returns_none — missing input falls through

    def test_no_manual_returns_none(self) -> None:
        """Missing manual_timestamp MUST return None."""

        # [001] invoke without input
        result = _try_manual_entry(manual_timestamp=None)
        # [-----END [001]-----]

        # [002] verify None
        assert result is None
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_malformed_raises — bad input raises ValueError

    def test_malformed_raises(self) -> None:
        """Malformed manual_timestamp MUST raise ValueError."""

        # [001] expect ValueError
        with pytest.raises(ValueError):
            _try_manual_entry(manual_timestamp="garbage")
        # [-----END [001]-----]

    # [-----END [030]-----]


# [-----END [700]-----]


# [90000] Beacon intent: walk_ladder and _dispatch_rung tests

# [100] test class for walk_ladder orchestrator


class TestWalkLadder:
    """Ladder walker — orchestration, fall-through, fail-closed semantics."""

    # [010] test_first_rung_succeeds — short-circuits on success

    def test_first_rung_succeeds(self) -> None:
        """First successful rung MUST return immediately."""

        # [001] config with replay first
        cfg = LadderConfig(rung_order=["replay", "manual_entry"])
        # [-----END [001]-----]

        # [002] invoke with replay inputs
        mte = walk_ladder(
            config=cfg,
            replay_timestamp="2026-05-01T15:59:59Z",
            replay_provenance="test:src",
        )
        # [-----END [002]-----]

        # [003] verify replay rung latched (not manual)
        assert mte.source_type == SourceType.REPLAY
        # [-----END [003]-----]

    # [-----END [010]-----]

    # [020] test_disabled_rung_skipped — disabled rungs recorded but bypassed

    def test_disabled_rung_skipped(self) -> None:
        """Disabled rungs MUST be recorded as 'disabled by configuration'."""

        # [001] config with replay disabled, manual_entry as fallback
        cfg = LadderConfig(
            rung_order=["replay", "manual_entry"],
            rung_disabled=["replay"],
        )
        # [-----END [001]-----]

        # [002] invoke supplying both kinds of input
        mte = walk_ladder(
            config=cfg,
            replay_timestamp="2026-05-01T15:59:59Z",
            replay_provenance="test:src",
            manual_timestamp="2026-05-02T10:00:00Z",
        )
        # [-----END [002]-----]

        # [003] verify manual_entry latched despite replay inputs being valid
        assert mte.source_type == SourceType.MANUAL_ENTRY
        # [-----END [003]-----]

    # [-----END [020]-----]

    # [030] test_falls_through_to_next_rung — None return advances ladder

    def test_falls_through_to_next_rung(self) -> None:
        """None-returning rung MUST cause advancement to next rung."""

        # [001] config: replay first (no inputs → None), manual second (will succeed)
        cfg = LadderConfig(rung_order=["replay", "manual_entry"])
        # [-----END [001]-----]

        # [002] invoke with manual only
        mte = walk_ladder(
            config=cfg,
            manual_timestamp="2026-05-02T10:00:00Z",
        )
        # [-----END [002]-----]

        # [003] verify manual rung wins
        assert mte.source_type == SourceType.MANUAL_ENTRY
        # [-----END [003]-----]

    # [-----END [030]-----]

    # [040] test_all_rungs_fail_raises — fail-closed with full diagnostic

    def test_all_rungs_fail_raises(self) -> None:
        """All rungs returning None MUST raise TimestampAcquisitionError."""

        # [001] config with only replay; supply no inputs
        cfg = LadderConfig(rung_order=["replay"])
        # [-----END [001]-----]

        # [002] expect TimestampAcquisitionError
        with pytest.raises(TimestampAcquisitionError) as exc_info:
            walk_ladder(config=cfg)
        # [-----END [002]-----]

        # [003] verify diagnostic accumulated
        assert exc_info.value.attempted == [("replay", "rung not applicable")]
        # [-----END [003]-----]

    # [-----END [040]-----]

    # [050] test_value_error_recorded_as_invalid_input — caught and aggregated

    def test_value_error_recorded_as_invalid_input(self) -> None:
        """ValueError from a rung MUST be recorded as 'invalid input'."""

        # [001] config: only replay, supply bad timestamp + provenance
        cfg = LadderConfig(rung_order=["replay"])
        # [-----END [001]-----]

        # [002] expect TimestampAcquisitionError with invalid-input record
        with pytest.raises(TimestampAcquisitionError) as exc_info:
            walk_ladder(
                config=cfg,
                replay_timestamp="garbage",
                replay_provenance="test:src",
            )
        # [-----END [002]-----]

        # [003] verify the record content
        attempted = dict(exc_info.value.attempted)
        assert "invalid input" in attempted["replay"]
        # [-----END [003]-----]

    # [-----END [050]-----]

    # [060] test_unexpected_exception_recorded — broad except contract

    def test_unexpected_exception_recorded(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Unexpected rung exception MUST be caught and recorded, not propagated."""

        # [001] monkeypatch _dispatch_rung to raise RuntimeError on first call
        def _raising_dispatch(*_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("simulated unexpected failure")

        monkeypatch.setattr("agbs_timestamp.sources._dispatch_rung", _raising_dispatch)
        # [-----END [001]-----]

        # [002] config with a single rung
        cfg = LadderConfig(rung_order=["replay"])
        # [-----END [002]-----]

        # [003] expect TimestampAcquisitionError with unexpected-error record
        with pytest.raises(TimestampAcquisitionError) as exc_info:
            walk_ladder(config=cfg)
        attempted = dict(exc_info.value.attempted)
        assert "unexpected error" in attempted["replay"]
        assert "simulated unexpected failure" in attempted["replay"]
        # [-----END [003]-----]

    # [-----END [060]-----]


# [-----END [100]-----]


# [200] test class for _dispatch_rung


class TestDispatchRung:
    """Rung-name dispatch table behavior."""

    # [010] test_known_names_dispatch — each name reaches its implementation

    def test_known_names_dispatch(self, default_config: LadderConfig) -> None:
        """Known rung names MUST dispatch without raising KeyError."""

        # [001] dispatch each rung name; replay/manual return None without inputs
        for name in (
            "replay",
            "rfc3161_tsa",
            "ntp_direct_verified",
            "manual_entry",
        ):
            result = _dispatch_rung(
                name,
                config=default_config,
                replay_timestamp=None,
                replay_provenance=None,
                manual_timestamp=None,
            )
            assert result is None or isinstance(result, MTE)
        # [-----END [001]-----]

    # [-----END [010]-----]

    # [020] test_unknown_name_raises_keyerror — programming error fail-closed

    def test_unknown_name_raises_keyerror(self, default_config: LadderConfig) -> None:
        """Unknown rung name MUST raise KeyError."""

        # [001] expect KeyError
        with pytest.raises(KeyError, match="Unknown rung name"):
            _dispatch_rung(
                "not_a_real_rung",
                config=default_config,
                replay_timestamp=None,
                replay_provenance=None,
                manual_timestamp=None,
            )
        # [-----END [001]-----]

    # [-----END [020]-----]


# [-----END [200]-----]


# [a0000] Beacon intent: TimestampAcquisitionError construction tests

# [100] test class for TimestampAcquisitionError


class TestTimestampAcquisitionError:
    """Error message construction and attribute exposure."""

    # [010] test_attempted_attribute_preserved — diagnostic list survives

    def test_attempted_attribute_preserved(self) -> None:
        """Attempted list MUST be stored verbatim on the error."""

        # [001] construct with explicit list
        attempted = [("replay", "rung not applicable"), ("manual_entry", "disabled")]
        err = TimestampAcquisitionError(attempted)
        # [-----END [001]-----]

        # [002] verify attribute identity
        assert err.attempted == attempted
        # [-----END [002]-----]

    # [-----END [010]-----]

    # [020] test_message_contains_each_rung — every attempt surfaces in str()

    def test_message_contains_each_rung(self) -> None:
        """str(err) MUST list every attempted rung and reason."""

        # [001] construct with multiple attempts
        attempted = [
            ("replay", "rung not applicable"),
            ("rfc3161_tsa", "rung not applicable"),
            ("ntp_direct_verified", "no server in tolerance"),
        ]
        err = TimestampAcquisitionError(attempted)
        # [-----END [001]-----]

        # [002] stringify and verify each rung name + reason present
        text = str(err)
        for rung_name, reason in attempted:
            assert rung_name in text
            assert reason in text
        # [-----END [002]-----]

    # [-----END [020]-----]

    # [030] test_remediation_guidance_present — message includes user guidance

    def test_remediation_guidance_present(self) -> None:
        """Error message MUST include a remediation hint."""

        # [001] construct error
        err = TimestampAcquisitionError([])
        # [-----END [001]-----]

        # [002] verify guidance phrase
        assert "Remediation" in str(err)
        # [-----END [002]-----]

    # [-----END [030]-----]

    # [040] test_empty_attempted_still_constructs — empty list does not crash

    def test_empty_attempted_still_constructs(self) -> None:
        """Empty attempted list MUST still produce a valid error."""

        # [001] construct with empty list
        err = TimestampAcquisitionError([])
        # [-----END [001]-----]

        # [002] verify attribute and stringification both work
        assert err.attempted == []
        assert "No configured Mint Authority rung" in str(err)
        # [-----END [002]-----]

    # [-----END [040]-----]


# [-----END [100]-----]