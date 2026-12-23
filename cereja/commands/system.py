"""System command: hardware information and the Windows Explorer menu."""

from __future__ import annotations

import argparse
import sys
from typing import Optional, Sequence

from cereja.system import hardware
from cereja.system.hardware.formatting import render


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cereja system",
        description="Inspect operating system and hardware information, "
                    "or manage the Cereja menu in Windows Explorer.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    info_parser = commands.add_parser("info", help="Show system information.")
    info_parser.add_argument(
        "--full", action="store_true",
        help="Include additional technical details.",
    )
    info_parser.add_argument(
        "--sensitive", action="store_true",
        help="Include unique identifiers such as serial numbers when available.",
    )
    info_parser.add_argument(
        "--json", action="store_true",
        help="Emit deterministic JSON instead of the visual layout.",
    )
    info_parser.add_argument(
        "--section", action="append", choices=sorted(hardware.SECTIONS),
        help="Collect only one section; repeatable.",
    )
    menu_parser = commands.add_parser(
        "menu",
        help="Manage the Cereja menu in Windows Explorer (current user).",
        description="Add, remove or check the Cereja entries in the Windows Explorer "
                    "right-click menu. Uses the current user's registry; no administrator "
                    "rights are needed.",
    )
    menu_parser.add_argument("action", choices=("install", "uninstall", "status"))
    return parser


def _menu(action: str) -> int:
    from cereja.system._windows import shell_menu

    code = 0
    if action == "install":
        shell_menu.install()
        print("Cereja menu installed for the current user.")
    elif action == "uninstall":
        removed = shell_menu.uninstall()
        print("Cereja menu removed." if removed else "Cereja menu was not installed.")
    else:
        problems = shell_menu.status()
        for problem in problems:
            print(problem)
        if problems:
            code = 1
        else:
            print("Cereja menu is installed and up to date.")
    for note in shell_menu.legacy_entries():
        print(note)
    return code


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = create_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)

    if args.command == "menu":
        try:
            return _menu(args.action)
        except (RuntimeError, ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    try:
        result = hardware.info(
            detail="full" if args.full else "basic",
            include_sensitive=args.sensitive,
            sections=args.section,
        )
        if args.json:
            print(result.to_json(indent=2))
        else:
            print(render(result), end="")
        return 0
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
