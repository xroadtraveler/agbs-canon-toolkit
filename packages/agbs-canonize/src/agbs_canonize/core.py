# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize core orchestrator module.

Drives the AGBS canonization pipeline for text and binary modes,
producing paired (canonical artifact, manifest) files according to the
AGBS Canonical Minting and Canonization Procedure. The public entry
points are:

- `canonize_text(input_path, ...)`: full PAP normalization pipeline
  (UTF-8, LF, BOM stripping, TITLEBLOCK retimestamping, preflight
  verification with bounded retry).
- `canonize_binary(input_path, ...)`: byte-exact pass-through with
  paired manifest; the artifact bytes are emitted unchanged and the
  manifest records `encoding: "binary"`.

Both entry points fail closed per the AGBS Fail-Closed Rule. Failures
are reported via `CanonizationError`; partial outputs may exist on
disk only if manifest emission fails after artifact emission succeeds.

Pipeline ordering for `canonize_text` follows the AGBS Canonization
Finalization sequence: acquire MTE and mint filename, retimestamp
header, normalize bytes, preflight-verify, compute fingerprint, build
manifest, emit files. Preflight failures inside the bounded retry
window attempt re-normalization; exhausted retries fail closed.
"""

# [10000] Beacon intent: imports

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from agbs_timestamp import MTE, acquire
from agbs_timestamp.sources import TimestampAcquisitionError

from agbs_canonize.filename import mint_canonical_filename
from agbs_canonize.fingerprint import compute_fingerprint
from agbs_canonize.header import retimestamp_header
from agbs_canonize.manifest import build_manifest, serialize_manifest
from agbs_canonize.normalize import normalize_text_bytes
from agbs_canonize.preflight import (
    PREFLIGHT_MAX_ATTEMPTS,
    PreflightError,
    preflight_verify,
)


# [20000] Beacon intent: public result and error types

# [100] CanonResult -- frozen record of a successful canonization event

@dataclass(frozen=True, slots=True)
class CanonResult:
    artifact_path: Path
    manifest_path: Path
    fingerprint: str
    mte: MTE

# [-----END [100]-----]


# [200] CanonizationError -- raised when canonization cannot complete per AGBS fail-closed posture

class CanonizationError(Exception):
    pass

# [-----END [200]-----]


# [30000] Beacon intent: shared pipeline helpers

# [010] Function intent: read input bytes, translating OSError to CanonizationError

def _read_input_or_fail(input_path: Path) -> bytes:
    try:
        return input_path.read_bytes()
    except OSError as exc:
        raise CanonizationError(f"failed to read input {input_path}: {exc}") from exc

# [-----END [010]-----]


# [020] Function intent: acquire an MTE via the Mint Authority Ladder, translating failures

def _acquire_mte_or_fail() -> MTE:
    try:
        return acquire()
    except TimestampAcquisitionError as exc:
        raise CanonizationError(f"timestamp acquisition failed: {exc}") from exc

# [-----END [020]-----]


# [030] Function intent: resolve the output artifact path, honoring optional output_dir override

def _resolve_output_path(canonical_path: Path, output_dir: Path | None) -> Path:
    if output_dir is None:
        return canonical_path
    return output_dir / canonical_path.name

# [-----END [030]-----]


# [040] Function intent: compute the sibling manifest path for a given artifact path

def _manifest_path_for(artifact_path: Path) -> Path:
    return artifact_path.with_name(f"{artifact_path.name}.manifest.json")

# [-----END [040]-----]


# [050] Function intent: write artifact and manifest bytes to disk
# [FSDC] paired emission point; translates OSError to CanonizationError so partial emission surfaces as fail-closed
# [PRE] parent directory of `artifact_path` exists or is creatable
# [POST] both files are written on success
# [SIDE] two persistent writes (artifact and manifest), plus parent-directory creation if needed
# [ERR] raises CanonizationError on directory creation or write failure; a manifest-write failure after a successful artifact write leaves a partial pair on disk

def _emit_pair(
    artifact_path: Path,
    artifact_bytes: bytes,
    manifest_path: Path,
    manifest_bytes: bytes,
) -> None:

    # [001] ensure the output directory exists
    try:
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CanonizationError(
            f"failed to create output directory {artifact_path.parent}: {exc}"
        ) from exc
    # [-----END [001]-----]

    # [002] write the artifact and the manifest
    try:
        artifact_path.write_bytes(artifact_bytes)
        manifest_path.write_bytes(manifest_bytes)
    except OSError as exc:
        raise CanonizationError(
            f"failed to emit canonical files: {exc}"
        ) from exc
    # [-----END [002]-----]

# [-----END [050]-----]


# [40000] Beacon intent: text-mode canonization pipeline

# [010] Function intent: assemble canonical text bytes with bounded preflight retry
# [FSDC] preflight retry harness per AGBS Preflight Retry & Self-Recovery; text canonization is deterministic, so the retry loop is conformance scaffolding that in practice terminates on the first attempt
# [PRE] `raw_bytes` are input file bytes; `mte` is the latched MTE for this canonization event
# [POST] returns canonical UTF-8 bytes satisfying preflight verification
# [SIDE] none (in-memory only)
# [ERR] raises CanonizationError on UTF-8 decode failure (binary input in text mode) or after PREFLIGHT_MAX_ATTEMPTS preflight failures

def _assemble_text_canonical_bytes(raw_bytes: bytes, mte: MTE) -> bytes:

    # [001] initial normalize: UTF-8 decode failures map to CanonizationError with clear guidance
    try:
        normalized = normalize_text_bytes(raw_bytes)
    except UnicodeDecodeError as exc:
        raise CanonizationError(
            f"text-mode canonization requires valid UTF-8 input; use binary "
            f"mode for non-text files. Decode error: {exc}"
        ) from exc
    # [-----END [001]-----]

    # [002] bounded preflight retry: retimestamp, verify, return on success; re-normalize and retry on failure
    last_error: PreflightError | None = None
    for _attempt in range(PREFLIGHT_MAX_ATTEMPTS):
        decoded = normalized.decode("utf-8")
        retimestamped = retimestamp_header(decoded, mte)
        candidate_bytes = retimestamped.encode("utf-8")
        try:
            preflight_verify(candidate_bytes)
            return candidate_bytes
        except PreflightError as exc:
            last_error = exc
            normalized = normalize_text_bytes(candidate_bytes)
    # [-----END [002]-----]

    # [003] retry budget exhausted: fail closed per AGBS Fail-Closed Rule
    raise CanonizationError(
        f"preflight verification failed after {PREFLIGHT_MAX_ATTEMPTS} attempts: {last_error}"
    )
    # [-----END [003]-----]

# [-----END [010]-----]


# [020] Function intent: canonize a text input, producing canonical artifact and paired manifest
# [FSDC] public entry point for AGBS text canonization; orchestrates the Canonization Finalization pipeline end-to-end and fails closed on any unrecoverable step
# [PRE] `input_path` is a readable file containing UTF-8 text (optionally with TITLEBLOCK); the collaborator local offset is resolvable per the Mint Authority Ladder
# [POST] returns a CanonResult describing the emitted artifact, manifest, fingerprint, and MTE on success
# [SIDE] reads input bytes from disk; writes two persistent files (artifact and manifest); calls the Mint Authority Ladder
# [ERR] raises CanonizationError on any failure: input read, MTE acquisition, preflight exhaustion, manifest emission

def canonize_text(
    input_path: Path,
    *,
    output_dir: Path | None = None,
    classification: str = "Project-File Piton (PFP)",
    protocol: str = "none",
    protocol_version: str = "v0.0.0",
) -> CanonResult:

    # [001] read input and acquire a fresh MTE for this event
    raw_bytes = _read_input_or_fail(input_path)
    mte = _acquire_mte_or_fail()
    # [-----END [001]-----]

    # [002] mint canonical filename and resolve to the output directory
    canonical_path = _resolve_output_path(
        mint_canonical_filename(input_path, mte),
        output_dir,
    )
    # [-----END [002]-----]

    # [003] assemble canonical bytes via the preflight retry harness
    canonical_bytes = _assemble_text_canonical_bytes(raw_bytes, mte)
    # [-----END [003]-----]

    # [004] compute fingerprint and build manifest from the canonical bytes
    fingerprint = compute_fingerprint(canonical_bytes)
    manifest_dict = build_manifest(
        artifact_filename=canonical_path.name,
        artifact_bytes=canonical_bytes,
        fingerprint=fingerprint,
        mte=mte,
        classification=classification,
        protocol=protocol,
        protocol_version=protocol_version,
        mode="text",
    )
    manifest_bytes = serialize_manifest(manifest_dict)
    manifest_path = _manifest_path_for(canonical_path)
    # [-----END [004]-----]

    # [005] emit the pair and return the result
    _emit_pair(canonical_path, canonical_bytes, manifest_path, manifest_bytes)
    return CanonResult(
        artifact_path=canonical_path,
        manifest_path=manifest_path,
        fingerprint=fingerprint,
        mte=mte,
    )
    # [-----END [005]-----]

# [-----END [020]-----]


# [50000] Beacon intent: binary-mode canonization pipeline

# [010] Function intent: canonize a binary input, producing byte-exact artifact and paired manifest
# [FSDC] public entry point for AGBS binary canonization; byte-exact pass-through paired with a manifest recording `encoding: "binary"` per the agbs-canonize binary-mode design
# [PRE] `input_path` is a readable file (any format); the collaborator local offset is resolvable per the Mint Authority Ladder
# [POST] returns a CanonResult describing the emitted artifact, manifest, fingerprint, and MTE on success
# [SIDE] reads input bytes from disk; writes two persistent files (artifact and manifest); calls the Mint Authority Ladder
# [ERR] raises CanonizationError on any failure: input read, MTE acquisition, manifest emission

def canonize_binary(
    input_path: Path,
    *,
    output_dir: Path | None = None,
    classification: str = "Project-File Piton (PFP)",
    protocol: str = "none",
    protocol_version: str = "v0.0.0",
) -> CanonResult:

    # [001] read input and acquire a fresh MTE for this event
    canonical_bytes = _read_input_or_fail(input_path)
    mte = _acquire_mte_or_fail()
    # [-----END [001]-----]

    # [002] mint canonical filename and resolve to the output directory
    canonical_path = _resolve_output_path(
        mint_canonical_filename(input_path, mte),
        output_dir,
    )
    # [-----END [002]-----]

    # [003] compute fingerprint and build manifest from the raw bytes
    fingerprint = compute_fingerprint(canonical_bytes)
    manifest_dict = build_manifest(
        artifact_filename=canonical_path.name,
        artifact_bytes=canonical_bytes,
        fingerprint=fingerprint,
        mte=mte,
        classification=classification,
        protocol=protocol,
        protocol_version=protocol_version,
        mode="binary",
    )
    manifest_bytes = serialize_manifest(manifest_dict)
    manifest_path = _manifest_path_for(canonical_path)
    # [-----END [003]-----]

    # [004] emit the pair and return the result
    _emit_pair(canonical_path, canonical_bytes, manifest_path, manifest_bytes)
    return CanonResult(
        artifact_path=canonical_path,
        manifest_path=manifest_path,
        fingerprint=fingerprint,
        mte=mte,
    )
    # [-----END [004]-----]

# [-----END [010]-----]

# [----- END FILE -----]