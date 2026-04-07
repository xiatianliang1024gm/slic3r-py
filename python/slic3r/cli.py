from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

import subprocess


@dataclass(frozen=True)
class ResolvedCommand:
    program: Path
    argv: tuple[str, ...]
    kind: str


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _is_executable_file(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _native_candidates(root: Path) -> list[Path]:
    return [
        root / "build" / "src" / "slic3r",
        root / "build" / "src" / "Release" / "slic3r.exe",
        root / "build" / "src" / "Debug" / "slic3r.exe",
        root / "build" / "Release" / "slic3r.exe",
        root / "build" / "Debug" / "slic3r.exe",
        root / "build" / "slic3r",
        root / "cmake-build-release" / "src" / "slic3r",
        root / "cmake-build-debug" / "src" / "slic3r",
        root / "src" / "slic3r",
        root / "src" / "Release" / "slic3r.exe",
        root / "src" / "Debug" / "slic3r.exe",
    ]


def _perl_candidates(root: Path) -> list[Path]:
    return [root / "slic3r.pl"]


def resolve_command(
    forwarded_args: Sequence[str],
    *,
    repo_root: Optional[Path] = None,
    env: Optional[dict[str, str]] = None,
) -> ResolvedCommand:
    root = repo_root or _repo_root()
    env_map = os.environ if env is None else env

    configured_native = env_map.get("SLIC3R_NATIVE_CLI")
    if configured_native:
        native_path = Path(configured_native).expanduser()
        if not native_path.is_absolute():
            native_path = root / native_path
        if _is_executable_file(native_path):
            return ResolvedCommand(native_path, (str(native_path), *forwarded_args), "native")
        raise FileNotFoundError(f"SLIC3R_NATIVE_CLI points to a missing or non-executable file: {native_path}")

    configured_perl = env_map.get("SLIC3R_PERL_ENTRYPOINT")
    allow_perl_fallback = env_map.get("SLIC3R_ALLOW_PERL_FALLBACK", "1") != "0"

    for candidate in _native_candidates(root):
        if _is_executable_file(candidate):
            return ResolvedCommand(candidate, (str(candidate), *forwarded_args), "native")

    if not allow_perl_fallback:
        raise FileNotFoundError(
            "No native Slic3r CLI executable was found. Build the C++ CLI or enable Perl fallback."
        )

    perl_entrypoint = Path(configured_perl).expanduser() if configured_perl else None
    if perl_entrypoint is not None and not perl_entrypoint.is_absolute():
        perl_entrypoint = root / perl_entrypoint

    candidates: Iterable[Path]
    candidates = [perl_entrypoint] if perl_entrypoint is not None else _perl_candidates(root)
    for candidate in candidates:
        if candidate is None:
            continue
        if candidate.is_file():
            return ResolvedCommand(candidate, ("perl", str(candidate), *forwarded_args), "perl")

    raise FileNotFoundError(
        "Unable to locate a runnable Slic3r entrypoint. Checked native build outputs and Perl fallback."
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="slic3r-python",
        description="Python migration entrypoint for Slic3r. All unknown arguments are forwarded unchanged.",
        add_help=True,
    )
    parser.add_argument(
        "--print-command",
        action="store_true",
        help="Print the resolved underlying command and exit.",
    )
    parser.add_argument(
        "--no-exec",
        action="store_true",
        help="Resolve the underlying command without executing it.",
    )
    return parser


def _format_command(argv: Sequence[str]) -> str:
    return " ".join(subprocess.list2cmdline([part]) for part in argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    parsed, forwarded = parser.parse_known_args(argv)

    try:
        resolved = resolve_command(forwarded)
    except FileNotFoundError as exc:
        parser.exit(2, f"{exc}\n")

    if parsed.print_command or parsed.no_exec:
        sys.stdout.write(_format_command(resolved.argv) + "\n")
        return 0

    completed = subprocess.run(resolved.argv, check=False)
    return completed.returncode
