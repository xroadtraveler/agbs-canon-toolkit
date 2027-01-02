# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize text normalization module.

Normalizes raw file bytes to the AGBS Canonical Artifact Format: UTF-8
encoding without BOM, line endings collapsed to LF. The normalization
is byte-identical across platforms: two agents running this function
over the same input produce the same output bytes.

The normalization pipeline is:

1. Decode input as UTF-8. A BOM (U+FEFF) at the start is stripped.
2. Normalize line endings: CRLF -> LF, then any remaining CR -> LF.
3. Re-encode as UTF-8.

The function preserves trailing-whitespace and trailing-newline state
exactly as written: AGBS rendering-sensitive whitespace rules require
that, for example, canonical header lines ending in two spaces retain
those spaces for Markdown hard-break rendering, and the AGBS line-count
rule defines file length via `wc -l` rather than forcing a trailing LF.

Input that is not valid UTF-8 (typically a binary file fed to text
mode) raises UnicodeDecodeError. The caller (core.canonize_text) is
responsible for translating that error to CanonizationError per the
AGBS Fail-Closed Rule.
"""

# [10000] Beacon intent: imports

from __future__ import annotations


# [20000] Beacon intent: text byte normalization

# [010] Function intent: normalize raw file bytes to AGBS canonical text form
# [SCOPE] decodes UTF-8 (stripping BOM), collapses CRLF and orphan CR to LF, re-encodes UTF-8
# [OUT-OF-SCOPE] reading or writing the filesystem, adding or removing trailing newlines, stripping trailing whitespace

def normalize_text_bytes(data: bytes) -> bytes:

    # [001] decode as UTF-8 with BOM stripping
    text = data.decode("utf-8-sig")
    # [-----END [001]-----]

    # [002] collapse line endings: CRLF first so orphan CR handling does not double-count
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # [-----END [002]-----]

    # [003] re-encode as UTF-8
    return text.encode("utf-8")
    # [-----END [003]-----]

# [-----END [010]-----]

# [----- END FILE -----]