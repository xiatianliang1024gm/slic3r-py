import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))

from slic3r.cli import resolve_command


def _make_executable(path: Path, body: str = "#!/bin/sh\nexit 0\n") -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class ResolveCommandTests(unittest.TestCase):
    def test_prefers_configured_native_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            native = root / "custom-cli"
            _make_executable(native)

            command = resolve_command(
                ["--help"],
                repo_root=root,
                env={"SLIC3R_NATIVE_CLI": str(native)},
            )

            self.assertEqual(command.kind, "native")
            self.assertEqual(command.argv, (str(native), "--help"))

    def test_falls_back_to_perl_entrypoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            perl_entry = root / "slic3r.pl"
            perl_entry.write_text("#!/usr/bin/env perl\n", encoding="utf-8")

            command = resolve_command(["--version"], repo_root=root, env={})

            self.assertEqual(command.kind, "perl")
            self.assertEqual(command.argv, ("perl", str(perl_entry), "--version"))

    def test_raises_when_fallback_disabled_and_native_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            with self.assertRaises(FileNotFoundError):
                resolve_command(
                    ["--help"],
                    repo_root=root,
                    env={"SLIC3R_ALLOW_PERL_FALLBACK": "0"},
                )

    def test_detects_default_native_build_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            native = root / "build" / "src" / "slic3r"
            native.parent.mkdir(parents=True)
            _make_executable(native)

            command = resolve_command(["cube.stl"], repo_root=root, env={})

            self.assertEqual(command.kind, "native")
            self.assertEqual(command.argv, (str(native), "cube.stl"))


if __name__ == "__main__":
    unittest.main()
