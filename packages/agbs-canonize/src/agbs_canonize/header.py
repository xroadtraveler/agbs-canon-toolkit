# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize header retimestamping module.

Updates the four timestamp-related fields in an AGBS TITLEBLOCK to
match the canonization event's Mint Time Envelope (MTE):

- canonical_timestamp_local
- canonical_timestamp_utc
- timezone
- utc_offset

This implements the "header-scoped canonization" part of the AGBS
Canonical Header Mutation Boundary rule: mutations are confined to
fields between the `[----- TITLEBLOCK-START -----]` and
`[----- TITLEBLOCK-END -----]` delimiters; nothing outside those
delimiters is altered. Global pattern replacement is prohibited.

Files without a TITLEBLOCK are returned unchanged: canonization of
plain text files or artifacts from other protocols does not require
header retimestamping.

For v0.1.0 only the AGBS TITLEBLOCK-SCHEMA v1.0 is handled. Legacy
"Canonical Protocol Snapshot" header lines (`**Canonical Timestamp
(Local):**` bold-labeled form) are out of scope for v0.1.0; artifacts
still using that form should be migrated to the TITLEBLOCK schema.
"""

# [10000] Beacon intent: imports

from __future__ import annotations

import re

from agbs_timestamp import MTE


# [20000] Beacon intent: TITLEBLOCK detection and retimestamping

# Delimiter tokens per AGBS TITLEBLOCK-SCHEMA v1.0.
_TITLEBLOCK_START = "[----- TITLEBLOCK-START -----]"
_TITLEBLOCK_END = "[----- TITLEBLOCK-END -----]"

# Fields that header retimestamping updates. All other TITLEBLOCK fields
# are preserved as-is.
_TIMESTAMP_FIELDS = (
    "canonical_timestamp_local",
    "canonical_timestamp_utc",
    "timezone",
    "utc_offset",
)

# Line grammar per AGBS TITLEBLOCK-SCHEMA v1.0: "key: value" with the
# key matching ^[A-Za-z][A-Za-z0-9_-]*$ and the value non-empty.
_TITLEBLOCK_LINE_RE = re.compile(
    r"^([A-Za-z][A-Za-z0-9_-]*):\s*(.+)$"
)


# [010] Function intent: locate the TITLEBLOCK delimiter indices in source order

def _locate_titleblock(text: str) -> tuple[int, int] | None:
    start = text.find(_TITLEBLOCK_START)
    if start < 0:
        return None
    end = text.find(_TITLEBLOCK_END, start + len(_TITLEBLOCK_START))
    if end < 0:
        return None
    return start, end

# [-----END [010]-----]


# [020] Function intent: indicate whether the text contains a structurally complete TITLEBLOCK
# [SCOPE] returns True when the start and end TITLEBLOCK delimiters both appear, in that order, in `text`
# [OUT-OF-SCOPE] file I/O, TITLEBLOCK field parsing, schema conformance validation

def has_titleblock(text: str) -> bool:
    return _locate_titleblock(text) is not None

# [-----END [020]-----]


# [030] Function intent: update the TITLEBLOCK timestamp fields to match the given MTE
# [SCOPE] rewrites the TITLEBLOCK's timestamp and timezone fields from `mte`; returns `text` unchanged when no TITLEBLOCK is present; never alters bytes outside the delimiters
# [OUT-OF-SCOPE] file I/O, updating legacy bold-labeled snapshot lines, adding or removing any TITLEBLOCK field other than the four timestamp/timezone fields

def retimestamp_header(text: str, mte: MTE) -> str:

    # [001] short-circuit when no TITLEBLOCK is present
    located = _locate_titleblock(text)
    if located is None:
        return text
    # [-----END [001]-----]

    # [002] slice into preamble / header body / postamble around the delimiters
    start_index, end_index = located
    header_body_start = start_index + len(_TITLEBLOCK_START)
    preamble = text[:header_body_start]
    body = text[header_body_start:end_index]
    postamble = text[end_index:]
    # [-----END [002]-----]

    # [003] rewrite the four timestamp fields within the header body
    new_body = _rewrite_timestamp_fields(body, mte)
    # [-----END [003]-----]

    # [004] reassemble preserving everything outside the body
    return preamble + new_body + postamble
    # [-----END [004]-----]

# [-----END [030]-----]


# [040] Function intent: rewrite the four timestamp fields inside a TITLEBLOCK body

def _rewrite_timestamp_fields(body: str, mte: MTE) -> str:
    replacements = {
        "canonical_timestamp_local": mte.timestamp_local,
        "canonical_timestamp_utc": mte.timestamp_utc,
        "timezone": mte.timezone_iana,
        "utc_offset": mte.utc_offset,
    }
    out_lines: list[str] = []
    for line in body.splitlines(keepends=True):
        stripped = line.rstrip("\r\n")
        newline = line[len(stripped):]
        match = _TITLEBLOCK_LINE_RE.match(stripped)
        if match is None or match.group(1) not in _TIMESTAMP_FIELDS:
            out_lines.append(line)
            continue
        key = match.group(1)
        out_lines.append(f"{key}: {replacements[key]}{newline}")
    return "".join(out_lines)

# [-----END [040]-----]

# [----- END FILE -----]