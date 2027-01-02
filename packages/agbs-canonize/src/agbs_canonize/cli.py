# SPDX-License-Identifier: Apache-2.0
"""
agbs-canonize command-line interface.

Provides the `agbs-canonize` console command with four subcommands:

    agbs-canonize text <input>       -- canonize a text file per AGBS PAP
    agbs-canonize binary <input>     -- canonize any file byte-exact
    agbs-canonize verify <artifact>  -- verify a canonized artifact
    agbs-canonize config show        -- show the active configuration

The CLI is intentionally minimal. Library callers consume the
`canonize_text`, `canonize_binary`, and `verify` functions from the
`agbs_canonize` package; this CLI exists for ad-hoc inspection, script
automation, and debugging.
"""

# [10000] Beacon intent: imports

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from agbs_canonize._version import __version__
from agbs_canonize.core import (
    CanonizationError,
    CanonResult,
    canonize_binary,
    canonize_text,
)
from agbs_canonize.preflight import PREFLIGHT_MAX_ATTEMPTS
from agbs_canonize.verify import verify

# Module-level logger; configured in main() based on --verbose flag.
logger = logging.getLogger("agbs_canonize")


# [20000] Beacon intent: argument parser construction

# [010] Function intent: build the argparse tree for all subcommands

def _build_parser() -> argparse.ArgumentParser:

    # [001] root parser with version and verbosity flags
    parser = argparse.ArgumentParser(
        prog="agbs-canonize",
        description=(
            "AGBS canonization engine -- produce canonical artifact and "
            "manifest pairs per the AGBS Persistence Artifact Protocol."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="enable debug-level logging to stderr",
    )
    # [-----END [001]-----]

    # [002] subparser registry shared across all subcommands
    subparsers = parser.add_subparsers(
        dest="command",
        metavar="COMMAND",
        required=True,
    )
    # [-----END [002]-----]

    # [003] `text` subcommand -- full PAP text canonization
    text_parser = subparsers.add_parser(
        "text",
        help="canonize a text file per AGBS PAP",
        description=(
            "Canonize a text file per the AGBS text-mode pipeline: "
            "UTF-8 + LF normalization, TITLEBLOCK retimestamping, "
            "preflight verification with retry. Emits a canonical "
            "artifact and paired .manifest.json."
        ),
    )
    _add_canonize_flags(text_parser)
    # [-----END [003]-----]

    # [004] `binary` subcommand -- byte-exact pass-through canonization
    binary_parser = subparsers.add_parser(
        "binary",
        help="canonize a file byte-exact with manifest pairing",
        description=(
            "Canonize any file in binary mode: byte-exact pass-through "
            "paired with a manifest recording `encoding: \"binary\"`. "
            "Artifact bytes are emitted unchanged."
        ),
    )
    _add_canonize_flags(binary_parser)
    # [-----END [004]-----]

    # [005] `verify` subcommand -- validate a canonized artifact against its manifest
    verify_parser = subparsers.add_parser(
        "verify",
        help="verify a canonized artifact against its paired manifest",
        description=(
            "Verify an artifact per the AGBS Raw Hash Supremacy Rule. "
            "Exits 0 on success, 1 on verification failure."
        ),
    )
    verify_parser.add_argument(
        "artifact",
        metavar="ARTIFACT",
        type=Path,
        help="path to the canonical artifact",
    )
    verify_parser.add_argument(
        "--manifest",
        metavar="PATH",
        type=Path,
        help="path to the paired manifest (default: <artifact>.manifest.json)",
    )
    # [-----END [005]-----]

    # [006] `config` subcommand -- inspect active configuration
    config_parser = subparsers.add_parser(
        "config",
        help="inspect canonize configuration",
    )
    config_subparsers = config_parser.add_subparsers(
        dest="config_command",
        metavar="SUBCOMMAND",
        required=True,
    )
    config_subparsers.add_parser(
        "show",
        help="show the active configuration as JSON",
    )
    # [-----END [006]-----]

    # [007] return fully-assembled parser
    return parser
    # [-----END [007]-----]

# [-----END [010]-----]


# [020] Function intent: attach shared canonize flags (output-dir, classification, protocol) to a subparser

def _add_canonize_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "input",
        metavar="INPUT",
        type=Path,
        help="path to the input file to canonize",
    )
    parser.add_argument(
        "--output-dir",
        metavar="DIR",
        type=Path,
        help="directory to emit artifact and manifest into (default: alongside INPUT)",
    )
    parser.add_argument(
        "--classification",
        metavar="STRING",
        default="Project-File Piton (PFP)",
        help="artifact classification string for the manifest (default: PFP)",
    )
    parser.add_argument(
        "--protocol",
        metavar="STRING",
        default="none",
        help="protocol identifier for the manifest (default: none)",
    )
    parser.add_argument(
        "--protocol-version",
        metavar="STRING",
        default="v0.0.0",
        help="protocol version for the manifest (default: v0.0.0)",
    )

# [-----END [020]-----]


# [30000] Beacon intent: subcommand handlers

# [010] Function intent: handle the `text` subcommand
# [FSDC] CLI handler for text-mode canonization; translates CanonizationError to a non-zero exit code with a stderr message
# [PRE] `args` has `input`, `output_dir`, `classification`, `protocol`, `protocol_version` attributes
# [POST] returns 0 on success; prints the CanonResult to stdout as JSON
# [SIDE] delegates to canonize_text which reads input and writes artifact + manifest
# [ERR] catches CanonizationError and writes the message to stderr; returns 1

def _cmd_text(args: argparse.Namespace) -> int:
    try:
        result = canonize_text(
            args.input,
            output_dir=args.output_dir,
            classification=args.classification,
            protocol=args.protocol,
            protocol_version=args.protocol_version,
        )
    except CanonizationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _print_result(result)
    return 0

# [-----END [010]-----]


# [020] Function intent: handle the `binary` subcommand
# [FSDC] CLI handler for binary-mode canonization; translates CanonizationError to a non-zero exit code with a stderr message
# [PRE] `args` has `input`, `output_dir`, `classification`, `protocol`, `protocol_version` attributes
# [POST] returns 0 on success; prints the CanonResult to stdout as JSON
# [SIDE] delegates to canonize_binary which reads input and writes artifact + manifest
# [ERR] catches CanonizationError and writes the message to stderr; returns 1

def _cmd_binary(args: argparse.Namespace) -> int:
    try:
        result = canonize_binary(
            args.input,
            output_dir=args.output_dir,
            classification=args.classification,
            protocol=args.protocol,
            protocol_version=args.protocol_version,
        )
    except CanonizationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _print_result(result)
    return 0

# [-----END [020]-----]


# [030] Function intent: handle the `verify` subcommand
# [FSDC] CLI handler for artifact verification; maps CanonVerifyResult to exit codes 0 (ok) or 1 (failure)
# [PRE] `args.artifact` is a Path to a canonical artifact; `args.manifest` is optional (defaults handled by verify())
# [POST] returns 0 on ok, 1 on any verification error
# [SIDE] writes warnings and errors to stderr; delegates to verify() which reads both files
# [ERR] no exceptions expected; verify() never raises under normal operation

def _cmd_verify(args: argparse.Namespace) -> int:
    result = verify(args.artifact, args.manifest)
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if not result.ok:
        for err in result.errors:
            print(f"error: {err}", file=sys.stderr)
        return 1
    print("ok")
    return 0

# [-----END [030]-----]


# [040] Function intent: handle the `config show` subcommand

def _cmd_config_show(args: argparse.Namespace) -> int:
    config = {
        "agbs_canonize_version": __version__,
        "preflight_max_attempts": PREFLIGHT_MAX_ATTEMPTS,
        "default_classification": "Project-File Piton (PFP)",
        "default_protocol": "none",
        "default_protocol_version": "v0.0.0",
        "supported_modes": ["text", "binary"],
    }
    print(json.dumps(config, indent=2))
    return 0

# [-----END [040]-----]


# [050] Function intent: print a CanonResult to stdout as JSON

def _print_result(result: CanonResult) -> None:
    payload = {
        "artifact_path": str(result.artifact_path),
        "manifest_path": str(result.manifest_path),
        "fingerprint": result.fingerprint,
        "mte": result.mte.to_dict(),
    }
    print(json.dumps(payload, indent=2))

# [-----END [050]-----]


# [40000] Beacon intent: main entry point and script guard

# [010] Function intent: main -- process argv, configure logging, dispatch subcommand
# [SCOPE] parses argv, configures stderr logging, and returns the exit code of the dispatched subcommand handler
# [OUT-OF-SCOPE] file I/O, direct canonization or verification (delegated to handlers)

def main(argv: list[str] | None = None) -> int:

    # [001] parse command-line arguments
    parser = _build_parser()
    args = parser.parse_args(argv)
    # [-----END [001]-----]

    # [002] configure stderr logging based on verbosity flag
    log_level = logging.DEBUG if args.verbose else logging.WARNING
    logging.basicConfig(
        level=log_level,
        format="%(name)s: %(levelname)s: %(message)s",
        stream=sys.stderr,
    )
    # [-----END [002]-----]

    # [003] dispatch to subcommand handler
    if args.command == "text":
        return _cmd_text(args)
    if args.command == "binary":
        return _cmd_binary(args)
    if args.command == "verify":
        return _cmd_verify(args)
    if args.command == "config" and args.config_command == "show":
        return _cmd_config_show(args)
    # [-----END [003]-----]

    # [004] unreachable when argparse validation is correct, but fail closed
    parser.error(f"unhandled command: {args.command}")
    return 2
    # [-----END [004]-----]

# [-----END [010]-----]


# [020] enforce script entry per AGBS Runnable Program Constraints

if __name__ == "__main__":
    sys.exit(main())
# [-----END [020]-----]

# [----- END FILE -----]