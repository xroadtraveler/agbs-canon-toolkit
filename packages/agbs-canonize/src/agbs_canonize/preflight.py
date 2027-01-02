# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize preflight verification module.

Implements the AGBS Preflight Verification Gate: before canonization is
considered complete, the final artifact bytes MUST satisfy byte-level
canonical form expectations. For v0.1.0 text-mode canonization, those
expectations are:

- The bytes decode cleanly as UTF-8 with no BOM.
- The bytes contain no CR (0x0D) characters: line endings are LF only.

The preflight gate is designed to be invoked by `core.canonize_text`
after the assembled canonical bytes are produced and before the
fingerprint is computed. A preflight failure short-circuits canonization
with a PreflightError, which the orchestrator catches and retries per
the AGBS Preflight Retry & Self-Recovery Rule. After the configured
number of retry attempts are exhausted, the orchestrator fails closed
per the AGBS Fail-Closed Rule.

For v0.1.0 preflight covers only byte-level canonical form. Higher-
level checks (TITLEBLOCK field conformance, filename-manifest timestamp
alignment) live in the verify module and run after canonization
completes rather than as a preflight gate.
"""

# [10000] Beacon intent: imports

from __future__ import annotations


# [20000] Beacon intent: preflight error and retry configuration

# Default retry budget per AGBS Preflight Retry & Self-Recovery. The
# spec permits N in [2, 5]; 3 is a conservative default that balances
# resilience against wasted cycles given that normalize.py is
# deterministic and preflight typically passes on the first attempt.
PREFLIGHT_MAX_ATTEMPTS = 3


# [100] PreflightError -- raised when canonical bytes fail preflight verification

class PreflightError(Exception):
    pass

# [-----END [100]-----]


# [30000] Beacon intent: byte-level preflight verification

# BOM sequence we reject at the start of canonical bytes. The UTF-8-sig
# decoder in normalize.py strips any BOM during decode; its presence at
# preflight indicates a post-normalization bug or an upstream skip.
_UTF8_BOM = b"\xef\xbb\xbf"


# [010] Function intent: verify canonical bytes satisfy AGBS byte-level canonical form
# [FSDC] fail-closed preflight gate; raises PreflightError so the orchestrator can retry per AGBS Preflight Retry & Self-Recovery before failing closed
# [PRE] `canonical_bytes` is the fully-normalized artifact byte stream (post-normalize, post-header-update)
# [POST] returns None on success; caller proceeds to fingerprint computation
# [SIDE] none
# [ERR] raises PreflightError when canonical bytes begin with a UTF-8 BOM, contain CR (0x0D) characters, or are not valid UTF-8

def preflight_verify(canonical_bytes: bytes) -> None:

    # [001] reject leading UTF-8 BOM
    if canonical_bytes.startswith(_UTF8_BOM):
        raise PreflightError(
            "canonical bytes begin with a UTF-8 BOM; expected BOM-free UTF-8"
        )
    # [-----END [001]-----]

    # [002] reject CR bytes (LF-only line endings required)
    if b"\r" in canonical_bytes:
        raise PreflightError(
            "canonical bytes contain CR (0x0D); expected LF-only line endings"
        )
    # [-----END [002]-----]

    # [003] reject invalid UTF-8
    try:
        canonical_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PreflightError(
            f"canonical bytes are not valid UTF-8: {exc}"
        ) from exc
    # [-----END [003]-----]

# [-----END [010]-----]

# [----- END FILE -----]