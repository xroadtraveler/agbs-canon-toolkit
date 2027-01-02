# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize markdown-specific normalization module (v0.1.0 stub).

Reserves the extension point for future markdown-specific canonization
rules defined in AGBS, including the Horizontal Rule Canonical Form
rule and any per-flavor normalization for heading whitespace, list
marker style, fenced code block indentation, and similar rendering-
sensitive markdown conventions.

For v0.1.0, this module ships as a stub: `normalize_markdown` returns
its input unchanged. Downstream callers MAY wire the function into the
pipeline now; behavior will upgrade when the AGBS markdown-specific
rules are fleshed out in a later release.

The v0.1.0 text-mode canonization pipeline does NOT call this module
by default; generic UTF-8 + LF normalization in `normalize.py` is
sufficient for format-agnostic text canonization. Opt-in markdown
normalization is a planned v0.2.0+ feature.
"""

# [10000] Beacon intent: imports

from __future__ import annotations


# [20000] Beacon intent: markdown normalization extension point

# [010] Function intent: apply AGBS markdown-specific normalization rules
# [SCOPE] returns `text` unchanged in v0.1.0; placeholder for future markdown-specific rules (Horizontal Rule Canonical Form, rendering-sensitive whitespace, etc.)
# [OUT-OF-SCOPE] file I/O, line-ending normalization (handled by normalize.py), TITLEBLOCK handling (handled by header.py), any mutation in v0.1.0

def normalize_markdown(text: str) -> str:
    return text

# [-----END [010]-----]

# [----- END FILE -----]