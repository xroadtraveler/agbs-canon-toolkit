# SPDX-License-Identifier: Apache-2.0
"""
agbs-timestamp command-line interface.

Provides the `agbs-timestamp` console command with three subcommands:

    agbs-timestamp now              — Acquire and print a timestamp.
    agbs-timestamp config show      — Show the active LadderConfig.
    agbs-timestamp verify <value>   — Verify a timestamp value or MTE file.

The CLI is intentionally minimal. Most users will consume agbs-timestamp
as a library; this CLI exists for ad-hoc inspection, scripting, and
debugging.

Specification: docs/timestamp-sources_v0.1.0.md
"""

# [10000] Beacon intent: imports

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from agbs_timestamp._version import __version__
from agbs_timestamp.core import acquire
from agbs_timestamp.sources import (
    TimestampAcquisitionError,
    load_default_config,
)
from agbs_timestamp.verify import verify

# [100] Module-level logger; configured in main() based on --verbose flag
logger = logging.getLogger("agbs_timestamp")
# [-----END [100]-----]


# [20000] Beacon intent: argument parser construction


# [100] _build_parser — assemble the argparse tree
def _build_parser() -> argparse.ArgumentParser:
    """
    Build the argparse parser for the agbs-timestamp CLI.

    Returns the root parser with all subcommands registered.
    """

    # [010] root parser with version and verbosity flags
    parser = argparse.ArgumentParser(
        prog="agbs-timestamp",
        description=(
            "AGBS timestamping primitive — acquire, inspect, and verify "
            "Mint Time Envelopes (MTEs) per AGBS §4350-§4356."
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
    # [-----END [010]-----]

    # [020] subparser registry shared across all subcommands
    subparsers = parser.add_subparsers(
        dest="command",
        metavar="COMMAND",
        required=True,
    )
    # [-----END [020]-----]

    # [030] `now` subcommand — acquire a timestamp via the configured ladder
    now_parser = subparsers.add_parser(
        "now",
        help="acquire and print a timestamp",
        description=(
            "Walk the configured Mint Authority Ladder and print the "
            "resulting MTE as JSON. Replay and manual inputs are supported "
            "via flags. Exits non-zero if all rungs fail."
        ),
    )
    now_parser.add_argument(
        "--replay-timestamp",
        metavar="ISO8601_UTC",
        help="ISO-8601 UTC timestamp to replay (Rung 1)",
    )
    now_parser.add_argument(
        "--replay-provenance",
        metavar="STRING",
        help="provenance reference for replay (required with --replay-timestamp)",
    )
    now_parser.add_argument(
        "--manual-timestamp",
        metavar="ISO8601_UTC",
        help="manually-entered ISO-8601 UTC timestamp (Rung 6, last resort)",
    )
    # [-----END [030]-----]

    # [040] `config` subcommand — inspect the loaded LadderConfig
    config_parser = subparsers.add_parser(
        "config",
        help="inspect timestamp configuration",
    )
    config_subparsers = config_parser.add_subparsers(
        dest="config_command",
        metavar="SUBCOMMAND",
        required=True,
    )
    config_subparsers.add_parser(
        "show",
        help="show the active LadderConfig as JSON",
    )
    # [-----END [040]-----]

    # [050] `verify` subcommand — validate a timestamp value or MTE file
    verify_parser = subparsers.add_parser(
        "verify",
        help="verify a timestamp value or MTE file",
        description=(
            "Verify a timestamp value or MTE. Accepts either a literal "
            "ISO-8601 UTC string or a path to a JSON file containing an "
            "MTE. Exits 0 on success, 1 on validation failure, 2 on "
            "input error."
        ),
    )
    verify_parser.add_argument(
        "value",
        metavar="VALUE_OR_PATH",
        help=(
            "ISO-8601 UTC string (e.g., '2026-05-03T19:00:00Z') "
            "or path to a JSON file containing an MTE"
        ),
    )
    # [-----END [050]-----]

    # [060] return fully-assembled parser
    return parser
    # [-----END [060]-----]


# [-----END [100]-----]


# [30000] Beacon intent: subcommand handlers


# [100] _cmd_now — handle the `now` subcommand
def _cmd_now(args: argparse.Namespace) -> int:
    """
    Handle the `agbs-timestamp now` subcommand.

    Acquires an MTE via acquire() and prints it as JSON to stdout.
    Returns 0 on success, 1 on TimestampAcquisitionError.
    """
    # [SCOPE] runs the acquire() MAL entry point with CLI-supplied inputs, prints
    #         the resulting MTE as JSON to stdout, and returns a CLI exit code
    # [OUT-OF-SCOPE] filesystem writes, non-stderr diagnostic output, mutation of
    #                args, direct rung invocation

    # [010] attempt acquisition with optional replay/manual inputs
    try:
        mte = acquire(
            replay_timestamp=args.replay_timestamp,
            replay_provenance=args.replay_provenance,
            manual_timestamp=args.manual_timestamp,
        )
    except TimestampAcquisitionError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    # [-----END [010]-----]

    # [020] serialize the MTE to JSON and print to stdout
    print(json.dumps(mte.to_dict(), indent=2))
    return 0
    # [-----END [020]-----]


# [-----END [100]-----]


# [200] _cmd_config_show — handle the `config show` subcommand
def _cmd_config_show(args: argparse.Namespace) -> int:
    """
    Handle the `agbs-timestamp config show` subcommand.

    Loads the active LadderConfig and prints it as JSON to stdout.
    Returns 0 unconditionally; load_default_config() always succeeds
    (falling back to defaults when no file is present).
    """
    # [SCOPE] loads the active LadderConfig and prints it as JSON to stdout;
    #         always returns exit code 0 in the current implementation
    # [OUT-OF-SCOPE] mutation of the loaded config, filesystem writes, network
    #                calls

    # [010] load configuration via the same path acquire() uses
    cfg = load_default_config()
    # [-----END [010]-----]

    # [020] convert dataclass to dict for JSON serialization
    cfg_dict = asdict(cfg)
    # [-----END [020]-----]

    # [030] print as JSON to stdout
    print(json.dumps(cfg_dict, indent=2))
    return 0
    # [-----END [030]-----]


# [-----END [200]-----]


# [300] _cmd_verify — handle the `verify` subcommand
def _cmd_verify(args: argparse.Namespace) -> int:
    """
    Handle the `agbs-timestamp verify` subcommand.

    The argument may be either an ISO-8601 UTC string or a path to a JSON
    file containing an MTE. The handler distinguishes the two by checking
    whether the argument is a readable file.

    Returns 0 on success, 1 on validation failure, 2 on input error.
    """
    # [SCOPE] loads the input (literal string or JSON file), dispatches to
    #         verify(), and returns a CLI exit code reflecting the outcome
    # [OUT-OF-SCOPE] mutation of the input value, network calls, cryptographic
    #                signature verification

    # [010] decide whether the input is a file path or a literal string
    candidate_path = Path(args.value)
    is_file = candidate_path.is_file()
    # [-----END [010]-----]

    # [020] load and parse JSON if the input is a file
    if is_file:
        try:
            with candidate_path.open("rb") as f:
                payload: Any = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            print(f"error: failed to load JSON from {candidate_path}: {e}", file=sys.stderr)
            return 2
    else:
        payload = args.value
    # [-----END [020]-----]

    # [030] dispatch to the verify() function with the prepared payload
    result = verify(payload)
    # [-----END [030]-----]

    # [040] emit warnings to stderr (informational, do not affect exit code)
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    # [-----END [040]-----]

    # [050] emit errors and return failure exit code on validation failure
    if not result.ok:
        for err in result.errors:
            print(f"error: {err}", file=sys.stderr)
        return 1
    # [-----END [050]-----]

    # [060] success — emit confirmation to stdout
    print("ok")
    return 0
    # [-----END [060]-----]


# [-----END [300]-----]


# [40000] Beacon intent: main entry point


# [100] main — process argv, configure logging, dispatch subcommand
def main(argv: list[str] | None = None) -> int:
    """
    CLI entry point. Returns a process exit code (int).

    Args:
        argv: Optional list of argument strings. If None, uses sys.argv[1:].
              Exposed as a parameter for testability.
    """
    # [FSDC] top-level CLI entry point invoked by the `agbs-timestamp` console
    #        script and by `python -m`; qualifying trigger #4 (non-trivial error
    #        semantics — exit-code contract with fail-closed unknown-command path)
    # [PRE] argv is either None (use sys.argv[1:]) or a list of argument strings
    #        as would appear on the command line
    # [POST] returns an integer exit code: 0 on success, 1 on validation failure,
    #        2 on argparse or dispatch error; stderr is configured with
    #        WARNING-level logging by default and DEBUG when --verbose is set
    # [SIDE] configures the root logger via logging.basicConfig; writes to stdout
    #        and stderr; may invoke subprocess and network I/O transitively via
    #        subcommand handlers
    # [ERR] argparse.parse_args() may call sys.exit() directly on malformed
    #        arguments; the unhandled-command branch calls parser.error() which
    #        also calls sys.exit(); returned exit code of 2 is a defensive
    #        fallback that should be unreachable when argparse validation is
    #        correct

    # [010] parse command-line arguments
    parser = _build_parser()
    args = parser.parse_args(argv)
    # [-----END [010]-----]

    # [020] configure stderr logging based on verbosity flag
    log_level = logging.DEBUG if args.verbose else logging.WARNING
    logging.basicConfig(
        level=log_level,
        format="%(name)s: %(levelname)s: %(message)s",
        stream=sys.stderr,
    )
    # [-----END [020]-----]

    # [030] dispatch to subcommand handler
    if args.command == "now":
        return _cmd_now(args)
    if args.command == "config" and args.config_command == "show":
        return _cmd_config_show(args)
    if args.command == "verify":
        return _cmd_verify(args)
    # [-----END [030]-----]

    # [040] unreachable when argparse validation is correct, but fail closed
    parser.error(f"unhandled command: {args.command}")
    return 2
    # [-----END [040]-----]


# [-----END [100]-----]


# [50000] Beacon intent: script entry guard

# [100] enforce script entry per AGBS §6410.8 (agbs-6410-8)
if __name__ == "__main__":
    sys.exit(main())
# [-----END [100]-----]
