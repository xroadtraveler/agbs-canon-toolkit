# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize filename minting module.

Produces canonical filenames per the AGBS Timestamping Requirements,
appending a compact local-offset timestamp suffix to the input filename's
stem: "<stem>__YYYY-MM-DD_HHMMSS±HHMM<ext>".

The timestamp is drawn from the canonization event's Mint Time Envelope
(MTE); the local-offset form is required by AGBS rather than the UTC
form, so the filename reflects the minting agent's clock as the
authoritative mint time.

For a file that already carries a canonization suffix (re-canonization),
the existing suffix is stripped before the new one is applied; stacking
suffixes produces ambiguous provenance.
"""

# [10000] Beacon intent: imports

from __future__ import annotations

import re
from pathlib import Path

from agbs_timestamp import MTE


# [20000] Beacon intent: canonical filename minting

# Pattern matching a pre-existing AGBS canonization suffix on a filename stem:
# __YYYY-MM-DD_HHMMSS followed by a signed HHMM offset. Used to strip the
# existing suffix before applying a fresh one on re-canonization.
_CANONIZATION_SUFFIX_PATTERN = re.compile(
    r"__\d{4}-\d{2}-\d{2}_\d{6}[+-]\d{4}$"
)


# [010] Function intent: format MTE local timestamp into filename-safe compact form

def _format_filename_timestamp(mte: MTE) -> str:
    # MTE.timestamp_local is "YYYY-MM-DD HH:MM:SS GMT<sign>HHMM"; compact the time
    # component and pair it with the MTE's utc_offset field, already in <sign>HHMM form.
    date_part, time_part, _gmt_offset = mte.timestamp_local.split(" ", maxsplit=2)
    compact_time = time_part.replace(":", "")
    return f"{date_part}_{compact_time}{mte.utc_offset}"

# [-----END [010]-----]


# [020] Function intent: mint the canonical filename from an input path and MTE
# [SCOPE] returns `<stem>__<local-ts><ext>` Path in input's parent; strips any prior canonization suffix
# [OUT-OF-SCOPE] reading or writing the filesystem, checking whether the output path is unused

def mint_canonical_filename(input_path: Path, mte: MTE) -> Path:

    # [001] compute the canonical stem, stripping any pre-existing suffix
    stem = _CANONIZATION_SUFFIX_PATTERN.sub("", input_path.stem)
    # [-----END [001]-----]

    # [002] assemble and return the canonical filename
    timestamp = _format_filename_timestamp(mte)
    return input_path.with_name(f"{stem}__{timestamp}{input_path.suffix}")
    # [-----END [002]-----]

# [-----END [020]-----]

# [----- END FILE -----]