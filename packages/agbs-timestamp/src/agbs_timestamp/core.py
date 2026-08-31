# SPDX-License-Identifier: Apache-2.0
"""
agbs-timestamp core module.

Defines the Mint Time Envelope (MTE) data structure, the Confidence and
SourceType enumerations, and the acquire() orchestrator that drives the
Mint Authority Ladder (MAL) per AGBS §4350-§4356 (agbs-4350-agbs-4356).

Specification: docs/timestamp-sources_v0.1.0.md
"""

# [10000] Beacon intent: imports

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

# [100] Conditional type-checking import — avoids circular import at runtime
if TYPE_CHECKING:
    from agbs_timestamp.sources import LadderConfig
# [-----END [100]-----]


# [20000] Beacon intent: enumerations

# [100] SourceType — enumeration of MAL rung classifications per spec §12.1


class SourceType(StrEnum):
    """
    Classification of the timestamp source that produced an MTE.

    Values correspond to the six rungs of the Mint Authority Ladder defined
    in timestamp-sources_v0.1.0.md §5. Each value is also the canonical
    string written into the manifest's canonization.source_type field.

    Members are str-valued so that JSON serialization and equality
    comparison with raw strings work without additional conversion.
    """

    # [010] canonical rung-name string values, one per MAL rung
    REPLAY = "replay"
    RFC3161_TSA = "rfc3161_tsa"
    NTP_SYNC_VERIFIED = "ntp_sync_verified"
    NTP_DIRECT_VERIFIED = "ntp_direct_verified"
    LOCAL_CLOCK = "local_clock"
    MANUAL_ENTRY = "manual_entry"
    # [-----END [010]-----]


# [-----END [100]-----]


# [200] Confidence — enumeration of confidence labels per spec §12.3


class Confidence(StrEnum):
    """
    Confidence label assigned to an MTE based on its source rung.

    Values are the canonical strings written into the manifest's
    canonization.confidence field. Confidence is determined by the rung
    that produced the MTE and is NOT subject to override based on
    subjective factors (per spec §12.3).
    """

    # [010] canonical confidence-label string values
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    # [-----END [010]-----]


# [-----END [200]-----]


# [30000] Beacon intent: Mint Time Envelope data type

# [100] MTE dataclass — the canonical timestamp record


@dataclass(frozen=True, slots=True)
class MTE:
    """
    Mint Time Envelope.

    Conforms to AGBS §4352 (agbs-4352) MTE structure with toolkit-specific
    source attribution fields appended per AGBS §4356 (agbs-4356).

    Fields:
        timestamp_local:    Local timestamp, "YYYY-MM-DD HH:MM:SS GMT±HHMM".
        timestamp_utc:      UTC timestamp, "YYYY-MM-DDTHH:MM:SSZ".
        utc_offset:         Numeric UTC offset, "±HHMM".
        timezone_iana:      IANA timezone name, or "UNKNOWN".
        source_type:        Source classification (rung that produced this MTE).
        source_id:          Source-specific identifier (see spec §12.2).
        confidence:         Confidence label assigned by the rung.
        extra:              Optional rung-specific diagnostic data
                            (e.g., {"ntp_offset_ms": 12} for direct-query NTP).
                            Surfaces in manifest extensions.

    The dataclass is frozen to enforce latching discipline per AGBS §4355
    (agbs-4355): once an MTE is constructed, it is immutable for the
    duration of the canonization event.
    """

    # [010] AGBS §4352 (agbs-4352) MTE core fields
    timestamp_local: str
    timestamp_utc: str
    utc_offset: str
    timezone_iana: str
    # [-----END [010]-----]

    # [020] AGBS §4356 (agbs-4356) provenance attribution fields
    source_type: SourceType
    source_id: str
    confidence: Confidence
    # [-----END [020]-----]

    # [030] Toolkit-specific extensible diagnostic dict
    extra: dict[str, Any] = field(default_factory=dict)
    # [-----END [030]-----]

    # [040] to_dict — serialize for manifest construction
    def to_dict(self) -> dict[str, Any]:
        """
        Return a JSON-serializable dictionary representation.

        Enum members are converted to their string values so the result
        round-trips through json.dumps without a custom encoder.
        """
        # [SCOPE] converts the MTE to a JSON-safe dict; enum members stringified
        # [OUT-OF-SCOPE] filesystem access, mutation of self, network calls

        # [001] convert dataclass to dict via stdlib helper
        d = asdict(self)
        # [-----END [001]-----]

        # [002] coerce enum members to their string values for JSON safety
        d["source_type"] = self.source_type.value
        d["confidence"] = self.confidence.value
        # [-----END [002]-----]

        # [003] return JSON-safe representation
        return d
        # [-----END [003]-----]

    # [-----END [040]-----]


# [-----END [100]-----]


# [40000] Beacon intent: acquire() orchestrator


# [100] acquire — public entry point for the Mint Authority Ladder
def acquire(
    *,
    replay_timestamp: str | None = None,
    replay_provenance: str | None = None,
    manual_timestamp: str | None = None,
    config: LadderConfig | None = None,
) -> MTE:
    """
    Acquire a timestamp by walking the configured Mint Authority Ladder.

    The first rung that successfully produces an MTE causes that MTE to be
    latched and returned. If all configured rungs fail, the function fails
    closed with a TimestampAcquisitionError per AGBS §4404 (agbs-4404)
    and §2300 (agbs-2300).

    Keyword Args:
        replay_timestamp:   ISO-8601 UTC string or full MTE dict for Rung 1.
                            Must be paired with replay_provenance to activate.
        replay_provenance:  Provenance reference string for Rung 1
                            (e.g., "from_manifest:foo.md.manifest.json").
                            Required when replay_timestamp is supplied.
        manual_timestamp:   ISO-8601 UTC string or local/UTC pair for Rung 6.
                            Used only as last resort.
        config:             Custom LadderConfig. If None, the default ladder
                            from sources.load_default_config() is used.

    Returns:
        A frozen MTE produced by the first successful rung.

    Raises:
        TimestampAcquisitionError: All configured rungs failed.

    Examples:
        Default acquisition:
            >>> mte = acquire()

        Replay from existing manifest:
            >>> mte = acquire(
            ...     replay_timestamp="2026-05-01T15:59:59Z",
            ...     replay_provenance="from_manifest:doc.md.manifest.json",
            ... )
    """
    # [FSDC] public toolkit entry point for MTE acquisition; qualifying reason:
    #        non-trivial error semantics (fail-closed per AGBS Fail-Closed Rule)
    # [PRE] replay_timestamp and replay_provenance are either both set or both None;
    #       replay_timestamp when present is a strict ISO-8601 UTC string
    # [POST] returns a frozen MTE from the first rung that succeeds; MTE is latched
    #        per AGBS Latching Discipline and MUST NOT be re-acquired within one
    #        canonization event
    # [SIDE] may invoke subprocess, network, and filesystem I/O via underlying rungs
    # [ERR] raises TimestampAcquisitionError when every configured rung fails; does
    #       NOT swallow rung-internal exceptions silently — they are recorded in the
    #       error's attempted list

    # [010] late-import sources to avoid circular import at module load
    from agbs_timestamp.sources import load_default_config, walk_ladder
    # [-----END [010]-----]

    # [020] resolve config — use supplied or load defaults
    cfg = config if config is not None else load_default_config()
    # [-----END [020]-----]

    # [030] delegate to ladder walker and return latched MTE
    return walk_ladder(
        config=cfg,
        replay_timestamp=replay_timestamp,
        replay_provenance=replay_provenance,
        manual_timestamp=manual_timestamp,
    )
    # [-----END [030]-----]


# [-----END [100]-----]
