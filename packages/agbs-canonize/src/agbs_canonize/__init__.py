# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize — AGBS canonization engine.

This package implements the text-mode (full PAP normalization) and binary-mode
(byte-exact pass-through) canonization pipelines defined by the AGBS
Persistence Artifact Protocol. It produces canonical artifacts paired with
verification manifests conforming to the AGBS Canonization Manifest Schema,
with fingerprints carrying the algorithm-agile `sha256:` prefix per the AGBS
Algorithm-Agile Fingerprint Requirement.

Public API:
    canonize_text(...)    Canonize a file in text mode (full PAP pipeline).
    canonize_binary(...)  Canonize a file in binary mode (byte-exact).
    verify(...)           Verify a canonized artifact against its manifest.
    CanonResult           Result dataclass returned by canonize_text/binary.
    CanonVerifyResult     Local alias for the reused verify result type.
    CanonizationError     Single error type; fail-closed per the AGBS
                          Fail-Closed Rule.
"""

# [10000] Beacon intent: Package public API surface

from agbs_canonize._version import __version__
from agbs_canonize.core import (
    CanonizationError,
    CanonResult,
    canonize_binary,
    canonize_text,
)
from agbs_canonize.verify import (
    CanonVerifyResult,
    verify,
)

__all__ = [
    "CanonResult",
    "CanonVerifyResult",
    "CanonizationError",
    "__version__",
    "canonize_binary",
    "canonize_text",
    "verify",
]