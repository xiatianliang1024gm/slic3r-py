from __future__ import annotations

import subprocess
from importlib import import_module
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence

from .cli import ResolvedCommand, resolve_command


class Slic3rCommandError(RuntimeError):
    def __init__(self, result: "Slic3rRunResult"):
        command = " ".join(result.command)
        message = f"Slic3r command failed with exit code {result.returncode}: {command}"
        if result.stderr:
            message = f"{message}\n{result.stderr.strip()}"
        super().__init__(message)
        self.result = result


@dataclass(frozen=True)
class Slic3rRunResult:
    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str

    def check_returncode(self) -> "Slic3rRunResult":
        if self.returncode != 0:
            raise Slic3rCommandError(self)
        return self


class Slic3rBackend:
    def __init__(
        self,
        *,
        repo_root: Optional[Path] = None,
        env: Optional[dict[str, str]] = None,
    ):
        self.repo_root = repo_root
        self.env = env

    def resolve(self, cli_args: Sequence[str]) -> ResolvedCommand:
        return resolve_command(cli_args, repo_root=self.repo_root, env=self.env)

    def _prefer_external_command(self) -> bool:
        env_map = self.env or {}
        return bool(env_map.get("SLIC3R_NATIVE_CLI"))

    def _load_native_module(self):
        for module_name in ("slic3r_native", "_slic3r_native"):
            try:
                module = import_module(module_name)
            except ModuleNotFoundError:
                continue
            if hasattr(module, "run_cli"):
                return module
        return None

    def _native_result(
        self,
        command: Sequence[str],
        returncode: int,
        *,
        stdout: str = "",
        stderr: str = "",
    ) -> Slic3rRunResult:
        return Slic3rRunResult(
            command=tuple(command),
            returncode=int(returncode),
            stdout=stdout,
            stderr=stderr,
        )

    def create_native(self, method_name: str, *args: Any) -> Any | None:
        if self._prefer_external_command():
            return None
        native_module = self._load_native_module()
        if native_module is None or not hasattr(native_module, method_name):
            return None
        try:
            return getattr(native_module, method_name)(*args)
        except Exception:
            return None

    def call_native(self, method_name: str, *args: Any, command: Optional[Sequence[str]] = None) -> Optional[Slic3rRunResult]:
        if self._prefer_external_command():
            return None
        native_module = self._load_native_module()
        if native_module is None or not hasattr(native_module, method_name):
            return None

        result = getattr(native_module, method_name)(*args)
        if isinstance(result, tuple):
            if len(result) == 3:
                return self._native_result(command or (method_name,), result[0], stdout=result[1], stderr=result[2])
            if len(result) == 1:
                return self._native_result(command or (method_name,), result[0])
        return self._native_result(command or (method_name,), result)

    def run(self, cli_args: Sequence[str]) -> Slic3rRunResult:
        native_result = self.call_native("run_cli", list(cli_args), command=tuple(cli_args))
        if native_result is not None:
            return native_result

        resolved = self.resolve(cli_args)
        completed = subprocess.run(
            resolved.argv,
            check=False,
            capture_output=True,
            text=True,
        )
        return Slic3rRunResult(
            command=tuple(resolved.argv),
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
