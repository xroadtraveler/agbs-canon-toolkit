# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize verification module.

Verifies a canonized artifact against its paired manifest, implementing
the AGBS Raw Hash Supremacy Rule: an artifact is canonical if and only
if its bytes hash to the value recorded in its paired manifest.

The verify function returns a CanonVerifyResult (a local alias for the
VerifyResult dataclass reused from agbs-timestamp) carrying:

- `ok`: True if all required checks pass, False otherwise.
- `errors`: list of fatal discrepancies (fingerprint mismatch, count
  mismatch, manifest missing or malformed, artifact unreadable).
- `warnings`: list of non-fatal observations (filename drift).

Required checks for v0.1.0:

- Manifest file is present and parseable as JSON.
- Manifest's `schema` identifier matches the expected value.
- Artifact bytes are readable.
- SHA-256 of the artifact bytes (algorithm-agile prefixed) matches the
  manifest's `artifact.sha256` field exactly.
- `byte_count` and `line_count` in the manifest match the artifact.

Filename drift, where the on-disk artifact filename differs from
`artifact.filename` in the manifest (e.g., after a rename), is reported
as a warning rather than an error because Raw Hash Supremacy considers
only the bytes, not the path.

For v0.1.0, verify checks byte-level identity only. TITLEBLOCK
timestamp alignment verification against the manifest's canonization
block is deferred to v0.2.0.
"""

# [10000] Beacon intent: imports

from __future__ import annotations

import json
from pathlib import Path

from agbs_timestamp.verify import VerifyResult

from agbs_canonize.fingerprint import compute_fingerprint
from agbs_canonize.manifest import MANIFEST_SCHEMA


# [20000] Beacon intent: public types

# Reuse agbs-timestamp's VerifyResult shape; expose under a canonize-scoped
# alias so call sites make clear which layer the result comes from.
CanonVerifyResult = VerifyResult


# [30000] Beacon intent: artifact verification

# [010] Function intent: infer the manifest path for a given artifact path

def _default_manifest_path(artifact_path: Path) -> Path:
    return artifact_path.with_name(f"{artifact_path.name}.manifest.json")

# [-----END [010]-----]


# [020] Function intent: verify a canonized artifact against its paired manifest
# [FSDC] Raw Hash Supremacy verifier; errors and warnings accumulate into CanonVerifyResult rather than raising, so CLI and library callers observe the same outcome shape
# [PRE] `artifact_path` points to an intended canonical artifact; `manifest_path` defaults to `<artifact_path>.manifest.json` when None
# [POST] returns a CanonVerifyResult with `ok` determined solely by the errors list
# [SIDE] reads artifact bytes and manifest JSON from disk; writes nothing
# [ERR] all discrepancies (load failures, fingerprint/count mismatches) captured in `errors`; does not raise under normal operation

def verify(
    artifact_path: Path,
    manifest_path: Path | None = None,
) -> CanonVerifyResult:

    # [001] resolve manifest path, defaulting to sibling .manifest.json
    if manifest_path is None:
        manifest_path = _default_manifest_path(artifact_path)
    # [-----END [001]-----]

    # [002] short-circuit when manifest is absent: fatal error, no further checks
    if not manifest_path.is_file():
        return CanonVerifyResult(
            ok=False,
            errors=[f"manifest not found: {manifest_path}"],
            warnings=[],
        )
    # [-----END [002]-----]

    # [003] load and parse the manifest, short-circuiting on load failure
    errors: list[str] = []
    warnings: list[str] = []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return CanonVerifyResult(
            ok=False,
            errors=[f"manifest load failed: {exc}"],
            warnings=[],
        )
    # [-----END [003]-----]

    # [004] verify the manifest schema identifier
    if manifest.get("schema") != MANIFEST_SCHEMA:
        errors.append(
            f"manifest schema identifier mismatch: "
            f"expected {MANIFEST_SCHEMA!r}, got {manifest.get('schema')!r}"
        )
    # [-----END [004]-----]

    # [005] load artifact bytes; report read failures into errors
    try:
        artifact_bytes = artifact_path.read_bytes()
    except OSError as exc:
        errors.append(f"artifact read failed: {exc}")
        return CanonVerifyResult(ok=False, errors=errors, warnings=warnings)
    # [-----END [005]-----]

    # [006] compare the recorded fingerprint against the artifact's actual fingerprint
    artifact_block = manifest.get("artifact", {})
    recorded_fingerprint = artifact_block.get("sha256")
    actual_fingerprint = compute_fingerprint(artifact_bytes)
    if recorded_fingerprint != actual_fingerprint:
        errors.append(
            f"fingerprint mismatch: manifest records "
            f"{recorded_fingerprint!r}, artifact hashes to {actual_fingerprint!r}"
        )
    # [-----END [006]-----]

    # [007] compare recorded byte_count and line_count against the artifact
    recorded_byte_count = artifact_block.get("byte_count")
    actual_byte_count = len(artifact_bytes)
    if recorded_byte_count != actual_byte_count:
        errors.append(
            f"byte_count mismatch: manifest records {recorded_byte_count}, "
            f"artifact has {actual_byte_count}"
        )
    recorded_line_count = artifact_block.get("line_count")
    actual_line_count = artifact_bytes.count(b"\n")
    if recorded_line_count != actual_line_count:
        errors.append(
            f"line_count mismatch: manifest records {recorded_line_count}, "
            f"artifact has {actual_line_count}"
        )
    # [-----END [007]-----]

    # [008] report filename drift as a warning (does not affect ok)
    recorded_filename = artifact_block.get("filename")
    if recorded_filename != artifact_path.name:
        warnings.append(
            f"filename drift: manifest records {recorded_filename!r}, "
            f"artifact on disk is {artifact_path.name!r}"
        )
    # [-----END [008]-----]

    # [009] assemble result with ok determined solely by errors list
    return CanonVerifyResult(
        ok=not errors,
        errors=errors,
        warnings=warnings,
    )
    # [-----END [009]-----]

# [-----END [020]-----]

# [----- END FILE -----]