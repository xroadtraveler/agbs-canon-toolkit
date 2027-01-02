# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize manifest construction module.

Builds manifests conforming to the AGBS Canonization Manifest Schema,
the .manifest.json sidecar that accompanies every canonized artifact.
The manifest is the authoritative verification record: a canonized
artifact is canonical if and only if its bytes hash to the value
recorded in its paired manifest (per the AGBS Raw Hash Supremacy Rule).

Manifest field layout:

- `schema`: fixed identifier for the AGBS PAP manifest schema.
- `schema_version`: semantic version of the schema.
- `artifact`: byte-level identity and verification fields (filename,
  classification, protocol, protocol_version, encoding, newline,
  byte_count, line_count, sha256).
- `canonization`: timestamp and timezone fields from the MTE.
- `tooling` (optional): generator metadata identifying agbs-canonize.

The `sha256` field name is retained per AGBS Canonization Manifest
Schema; the VALUE carries the algorithm-agile `sha256:<hex>` prefix
per the AGBS Algorithm-Agile Fingerprint Requirement, so migration to
future algorithms is possible without structural change.

Serialization produces deterministic, byte-stable JSON bytes: insertion
order preserved (matching the AGBS canonical example manifest), two-
space indentation, UTF-8 encoding, LF line endings, and a trailing
newline.
"""

# [10000] Beacon intent: imports

from __future__ import annotations

import json
from typing import Any

from agbs_timestamp import MTE

from agbs_canonize._version import __version__


# [20000] Beacon intent: schema constants

# AGBS PAP manifest schema identifier and version.
MANIFEST_SCHEMA = "agbs.persistence.manifest"
MANIFEST_SCHEMA_VERSION = "1.0.0"

# Canonical form markers for text-mode artifacts.
_TEXT_ENCODING = "UTF-8"
_TEXT_NEWLINE = "LF"

# Byte-exact binary-mode markers.
_BINARY_ENCODING = "binary"
_BINARY_NEWLINE = "n/a"


# [30000] Beacon intent: manifest construction and serialization

# [010] Function intent: count LF-terminated lines per the AGBS line_count rule

def _count_lines(artifact_bytes: bytes) -> int:
    return artifact_bytes.count(b"\n")

# [-----END [010]-----]


# [020] Function intent: build an AGBS Canonization Manifest dict
# [SCOPE] returns a dict with `schema`, `schema_version`, `artifact`, `canonization`, and `tooling` blocks populated from the arguments and the MTE; artifact field order matches the AGBS canonical example
# [OUT-OF-SCOPE] reading or writing the filesystem, serializing the dict to JSON, validating that `fingerprint` carries an algorithm-agile prefix

def build_manifest(
    *,
    artifact_filename: str,
    artifact_bytes: bytes,
    fingerprint: str,
    mte: MTE,
    classification: str,
    protocol: str,
    protocol_version: str,
    mode: str = "text",
) -> dict[str, Any]:

    # [001] select encoding/newline markers from the canonization mode
    if mode == "binary":
        encoding = _BINARY_ENCODING
        newline = _BINARY_NEWLINE
    else:
        encoding = _TEXT_ENCODING
        newline = _TEXT_NEWLINE
    # [-----END [001]-----]

    # [002] assemble the artifact block per AGBS Required Artifact Fields
    artifact_block = {
        "filename": artifact_filename,
        "classification": classification,
        "protocol": protocol,
        "protocol_version": protocol_version,
        "encoding": encoding,
        "newline": newline,
        "byte_count": len(artifact_bytes),
        "line_count": _count_lines(artifact_bytes),
        "sha256": fingerprint,
    }
    # [-----END [002]-----]

    # [003] assemble the canonization block from the MTE
    canonization_block = {
        "timestamp_local": mte.timestamp_local,
        "timestamp_utc": mte.timestamp_utc,
        "timezone": mte.timezone_iana,
        "utc_offset": mte.utc_offset,
    }
    # [-----END [003]-----]

    # [004] assemble the tooling block identifying this generator
    tooling_block = {
        "generator": f"agbs-canonize v{__version__}",
    }
    # [-----END [004]-----]

    # [005] assemble the full manifest in canonical field order
    return {
        "schema": MANIFEST_SCHEMA,
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "artifact": artifact_block,
        "canonization": canonization_block,
        "tooling": tooling_block,
    }
    # [-----END [005]-----]

# [-----END [020]-----]


# [030] Function intent: serialize a manifest dict to canonical JSON bytes
# [SCOPE] returns UTF-8 JSON bytes of `manifest` with two-space indentation, LF line endings, a trailing newline, and insertion order preserved
# [OUT-OF-SCOPE] file I/O, manifest validation, schema conformance checking, re-ordering keys

def serialize_manifest(manifest: dict[str, Any]) -> bytes:
    text = json.dumps(manifest, indent=2, ensure_ascii=False)
    return (text + "\n").encode("utf-8")

# [-----END [030]-----]

# [----- END FILE -----]