# Changelog

All notable changes to `agbs-canonize` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

Targeting v0.1.0.

### Added

- Text canonization mode: full AGBS PAP normalization pipeline with UTF-8 and
  LF enforcement, BOM stripping, header-block retimestamping per the AGBS
  Canonical Header Mutation Boundary rule, and preflight verification with
  bounded retry per the AGBS Preflight Retry & Self-Recovery rule.
- Binary canonization mode: byte-exact pass-through with paired manifest, for
  artifacts whose canonical form is their raw bytes.
- Manifest generation conforming to the AGBS Canonization Manifest Schema,
  with algorithm-agile `sha256:` fingerprint prefix per the AGBS
  Algorithm-Agile Fingerprint Requirement.
- Filename minting per the AGBS Timestamping Requirements
  (`<artifact>__YYYY-MM-DD_HHMMSS±HHMM.md` for text mode, using the local
  offset form).
- Verification per the AGBS Raw Hash Supremacy Rule.
- CLI with `text`, `binary`, `verify`, and `config show` subcommands.
- Extension point for markdown-specific normalization (`markdown.py` module
  stub; full markdown rules deferred beyond v0.1.0).

### Notes

- The `README.md` currently notes that the AGBS protocol document is not yet
  publicly available. The specification link will be restored in a future
  release once the protocol is published.
- Markdown-specific normalization (AGBS Horizontal Rule Canonical Form and
  related rules) is deferred beyond v0.1.0. The `markdown.py` module ships
  as a stub to reserve the extension point.