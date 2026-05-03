# SPDX-License-Identifier: Apache-2.0
"""
agbs-timestamp — AGBS timestamping primitive.

This package implements the Mint Authority Abstraction (MAA) and Mint Authority
Ladder (MAL) defined in AGBS v0.5.0 §4350-§4356. It produces Mint Time Envelopes
(MTEs) with explicit source attribution suitable for use in canonical persistence
artifact manifests.

Public API:
    acquire(...)       — Acquire a timestamp via the configured MAL.
    verify(...)        — Verify a timestamp value or MTE.
    MTE                — Mint Time Envelope dataclass.
    Confidence         — Confidence level enum.
    SourceType         — Source type enum.

Specification: docs/timestamp-sources_v0.1.0.md
"""

# [10000] Beacon intent: Package public API surface

from agbs_timestamp._version import __version__
from agbs_timestamp.core import (
    MTE,
    Confidence,
    SourceType,
    acquire,
)
from agbs_timestamp.verify import verify

__all__ = [
    "MTE",
    "Confidence",
    "SourceType",
    "__version__",
    "acquire",
    "verify",
]
