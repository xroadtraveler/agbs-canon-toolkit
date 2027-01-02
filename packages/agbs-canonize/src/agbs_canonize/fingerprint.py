# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize fingerprint module.

Computes algorithm-agile fingerprints over canonical artifact bytes,
conforming to the AGBS Algorithm-Agile Fingerprint Requirement: every
fingerprint value is prefixed with its algorithm name, yielding strings
of the form "sha256:000de3435e66...".

For v0.1.0 the only supported algorithm is SHA-256. The module is
structured so a future second algorithm (BLAKE3, SHA-3-256, etc.) can
be added without touching call sites: consumers depend on the returned
prefix to identify the algorithm, never on the call itself.
"""

# [10000] Beacon intent: imports

from __future__ import annotations

import hashlib


# [20000] Beacon intent: algorithm-agile SHA-256 fingerprint

FINGERPRINT_ALGORITHM = "sha256"


# [010] Function intent: compute algorithm-prefixed SHA-256 digest
# [SCOPE] returns SHA-256 of `data` as "sha256:<lowercase_hex>" per the AGBS algorithm-agile form
# [OUT-OF-SCOPE] reading or writing files, hashing algorithms other than SHA-256

def compute_fingerprint(data: bytes) -> str:
    digest = hashlib.sha256(data).hexdigest()
    return f"{FINGERPRINT_ALGORITHM}:{digest}"

# [-----END [010]-----]

# [----- END FILE -----]