# agbs-canonize

AGBS canonization engine — produces canonical Persistence Artifacts paired with verification manifests per the AGBS Persistence Artifact Protocol (PAP).

Implements two canonization modes:

- **Text mode** — full PAP normalization pipeline (UTF-8 encoding, LF newlines, BOM stripping, header-block retimestamping, preflight verification with retry).
- **Binary mode** — byte-exact pass-through with manifest pairing, for artifacts whose canonical form is their raw bytes.

Part of the [agbs-canon-toolkit](https://github.com/xroadtraveler/agbs-canon-toolkit).

## Installation

```bash
pip install agbs-canonize
```

Or, for editable workspace installs alongside `agbs-timestamp`:

```bash
pip install -e packages/agbs-timestamp
pip install -e packages/agbs-canonize
```

Python 3.11+ required. The only runtime dependency is `agbs-timestamp` for Mint Time Envelope (MTE) acquisition.

## Quick start

### Library

```python
from agbs_canonize import canonize_text, canonize_binary

# Text canonization — produces <input>__YYYY-MM-DD_HHMMSS±HHMM.md
# and its paired .manifest.json
result = canonize_text("draft.md")
print(result.artifact_path)
print(result.manifest_path)
print(result.fingerprint)  # "sha256:..."

# Binary canonization — byte-exact pass-through
result = canonize_binary("design.step")
```

### CLI

```bash
# Text canonization
agbs-canonize text draft.md

# Binary canonization
agbs-canonize binary design.step

# Verify a canonized artifact
agbs-canonize verify draft__2026-05-25_120606-0700.md

# Inspect the active configuration
agbs-canonize config show
```

## What canonization produces

Each successful canonization emits two retrievable files per the AGBS Canonical Artifact Emission Requirement:

1. **Canonical artifact** — the normalized (text mode) or byte-exact (binary mode) content, with a freshly-minted filename containing the canonization timestamp.
2. **Manifest** — a `.manifest.json` file paired by name, containing the artifact fingerprint (algorithm-agile `sha256:` prefix), byte and line counts, canonization timestamps (local + UTC), and MTE provenance.

Verification is governed by the AGBS Raw Hash Supremacy Rule: an artifact is canonical if and only if its bytes hash to the value recorded in its paired manifest.

## Failure behavior

`agbs-canonize` follows the AGBS Fail-Closed Rule. If any step of the canonization pipeline cannot be completed — missing timezone, non-UTF-8 input in text mode, preflight verification failure after retry — the tool emits no canonized output and raises a `CanonizationError` (library) or exits non-zero (CLI).

The text-mode pipeline includes a bounded retry loop for fixable preflight failures (formatting, whitespace, timestamp-line conformance) per the AGBS Preflight Retry & Self-Recovery Rule, before falling through to fail-closed.

## Specification

The full canonization specification lives in the AGBS protocol document. The relevant governing rules are:

- Canonical Artifact Format (UTF-8, LF, byte-stable)
- Persistence Artifact Guardrails (manifest naming, format preservation)
- Algorithm-Agile Fingerprint Requirement
- Timestamping Requirements (filename and header timestamp rules)
- Canonical Minting and Canonization Procedure
- Canonization Finalization and Verification Ordering
- Canonization Manifest Schema
- Canonical Anti-Drift Hardening (Raw Hash Supremacy, Preflight Retry)

See the [AGBS protocol](https://github.com/xroadtraveler/agbs) for the authoritative text of these rules.

## License

Apache-2.0. See [LICENSE](../../LICENSE) in the workspace root.