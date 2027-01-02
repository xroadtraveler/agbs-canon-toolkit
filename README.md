# agbs-canon-toolkit

Reference implementation of AGBS canonical operations: deterministic canonization, timestamping, and `.artc` packaging.

`agbs-canon-toolkit` is the open-source reference implementation of canonical operations defined by the [AGBS (Agent Governance & Behavior Standards)](https://github.com/xroadtraveler/agbs) protocol. It provides:

- Deterministic canonization of files into a canonical form with a matching cryptographic manifest.
- RFC 3161-compatible timestamping with a graceful-degradation Mint Authority Ladder.
- The `.artc` container format for clean artifact handoff.

The toolkit is structured as a workspace containing four packages with a layered dependency graph:

```
agbs-timestamp  ← primitive (library + CLI, no GUI)
      ↑
agbs-canonize   ← canonization engine (library + GUI + CLI)
      ↑
agbs-artc       ← .artc packaging (library + GUI + CLI)

agbs-toolkit-gui ← unified PyQt6 shell that discovers and hosts panels
```

| Package | Purpose | Depends On |
|---------|---------|------------|
| `agbs-timestamp` | Timestamp acquisition with source attribution | (none) |
| `agbs-canonize` | Canonical form + manifest generation | `agbs-timestamp` |
| `agbs-artc` | `.artc` container pack/unpack | `agbs-canonize` |
| `agbs-toolkit-gui` | Tabbed PyQt6 GUI shell | (optional, via panel discovery) |

Each backend package is independently installable. The GUI shell discovers installed packages at startup and shows panels only for what is present, so lean installs feel complete rather than feature-gated.

## Status

**Pre-release.** Specifications and code are under active development. APIs and schemas may change before v1.0.

## Documentation

Specifications live in [`docs/`](docs/):

- [`manifest-schema_v0.1.0.md`](docs/manifest-schema_v0.1.0.md) — `.manifest.json` schema
- [`timestamp-sources_v0.1.0.md`](docs/timestamp-sources_v0.1.0.md) — Mint Authority Ladder
- Additional specs in progress: signing envelope, canonization pipeline, `.artc` container format

## Installation

```bash
# Lean install — just canonization
pip install agbs-canonize

# Full install with GUI
pip install agbs-toolkit-gui[full]
```

(Packages will be published to PyPI on first stable release. Until then, install from source.)

## Quick Start

(Example usage will be added as packages reach functional milestones.)

## License

Apache License 2.0. See [LICENSE](LICENSE).

## Contributing

(Contributing guidelines forthcoming. The repository is private during initial development.)

## Relationship to AGBS

This toolkit is the open-source reference implementation of AGBS's canonization, timestamping, and packaging operations. It is designed to be AGBS-compliant by construction. Where the toolkit specifications diverge from current AGBS, those divergences are tracked and represent proposed AGBS amendments.

The toolkit has no dependencies on AGBS-internal infrastructure. It can be used standalone for byte-exact canonization of arbitrary files, with AGBS-specific features (canonical document header processing, Piton classification) activated automatically when AGBS-formatted documents are detected.
