import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))

from slic3r import (
    Slic3rBackend,
    Slic3rClient,
    Slic3rCommandError,
    Slic3rNativeConfigHandle,
    Slic3rNativeModelHandle,
    Slic3rTransforms,
    apply_transforms,
    load_config,
    load_model,
    save_config,
    slice_to_gcode,
    validate_config,
)


def _make_executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class ApiTests(unittest.TestCase):
    def test_load_config_serializes_cli_overrides(self) -> None:
        config = load_config(["a.ini"], {"threads": 4, "gcode_comments": True, "bed_shape": [0, 0, 10, 10]})
        self.assertEqual(
            config.to_cli_args(),
            ["--load", "a.ini", "--threads", "4", "--gcode-comments", "1", "--bed-shape", "0,0,10,10"],
        )

    def test_load_config_supports_repeated_cli_overrides(self) -> None:
        config = load_config(
            ["a.ini"],
            {"threads": 4},
            {"post_process": ["one.py", "two.py"]},
        )
        self.assertEqual(
            config.to_cli_args(),
            ["--load", "a.ini", "--threads", "4", "--post-process", "one.py", "--post-process", "two.py"],
        )

    def test_config_merge_and_with_overrides(self) -> None:
        base = load_config(["a.ini"], {"threads": 4}, {"post_process": ["one.py"]})
        merged = base.merge(load_config(["b.ini"], {"fill_density": "15%"})).with_overrides(
            {"layer_height": 0.2},
            {"post_process": ["two.py"]},
        )
        self.assertEqual(
            merged.to_cli_args(),
            [
                "--load",
                "a.ini",
                "--load",
                "b.ini",
                "--threads",
                "4",
                "--fill-density",
                "15%",
                "--layer-height",
                "0.2",
                "--post-process",
                "two.py",
            ],
        )

    def test_materialize_wraps_native_handles_in_typed_refs(self) -> None:
        backend = Slic3rBackend()
        client = Slic3rClient(backend=backend)
        raw_config = object()
        raw_model = object()
        module = SimpleNamespace(create_config=lambda *args: raw_config, load_model=lambda path: raw_model)

        with patch.object(backend, "_load_native_module", return_value=module):
            config = client._materialize_config(load_config(["printer.ini"]))
            model = client._materialize_models([load_model("cube.stl")])[0]

        self.assertIsInstance(config.native_handle, Slic3rNativeConfigHandle)
        self.assertIs(config.native_handle.raw, raw_config)
        self.assertIsInstance(model.native_handle, Slic3rNativeModelHandle)
        self.assertIs(model.native_handle.raw, raw_model)

    def test_slice_to_gcode_uses_backend_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "native-cli"
            capture = root / "captured.txt"
            _make_executable(
                script,
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                f"pathlib.Path({str(capture)!r}).write_text('\\n'.join(sys.argv[1:]), encoding='utf-8')\n"
                "sys.stdout.write('ok\\n')\n",
            )

            backend = Slic3rBackend(repo_root=root, env={"SLIC3R_NATIVE_CLI": str(script)})
            client = Slic3rClient(backend=backend)
            result = client.slice_to_gcode(
                [load_model("cube.stl")],
                load_config(["printer.ini"], {"layer_height": 0.2}),
                "cube.gcode",
                transforms=Slic3rTransforms(rotate=45),
            )

            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "ok\n")
            self.assertEqual(
                capture.read_text(encoding="utf-8").splitlines(),
                [
                    "--load",
                    "printer.ini",
                    "--layer-height",
                    "0.2",
                    "--rotate",
                    "45",
                    "--output",
                    "cube.gcode",
                    "--export-gcode",
                    "cube.stl",
                ],
            )

    def test_slice_to_gcode_supports_post_process_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "native-cli"
            capture = root / "captured.txt"
            _make_executable(
                script,
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                f"pathlib.Path({str(capture)!r}).write_text('\\n'.join(sys.argv[1:]), encoding='utf-8')\n",
            )

            backend = Slic3rBackend(repo_root=root, env={"SLIC3R_NATIVE_CLI": str(script)})
            result = slice_to_gcode(
                load_model("cube.stl"),
                load_config(["printer.ini"]),
                "cube.gcode",
                post_process=["first.py", "second.py"],
                client=Slic3rClient(backend=backend),
            )

            self.assertEqual(result.returncode, 0)
            self.assertEqual(
                capture.read_text(encoding="utf-8").splitlines(),
                [
                    "--load",
                    "printer.ini",
                    "--post-process",
                    "first.py",
                    "--post-process",
                    "second.py",
                    "--output",
                    "cube.gcode",
                    "--export-gcode",
                    "cube.stl",
                ],
            )

    def test_apply_transforms_exports_requested_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "native-cli"
            capture = root / "captured.txt"
            _make_executable(
                script,
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                f"pathlib.Path({str(capture)!r}).write_text('\\n'.join(sys.argv[1:]), encoding='utf-8')\n",
            )

            backend = Slic3rBackend(repo_root=root, env={"SLIC3R_NATIVE_CLI": str(script)})
            result = apply_transforms(
                [load_model("a.stl"), load_model("b.stl")],
                Slic3rTransforms(merge=True, duplicate=2),
                load_config([], {"fill_density": "20%"}),
                output_dir="out",
                export_format="obj",
                client=Slic3rClient(backend=backend),
            )

            self.assertEqual(result.returncode, 0)
            self.assertEqual(
                capture.read_text(encoding="utf-8").splitlines(),
                [
                    "--fill-density",
                    "20%",
                    "--merge",
                    "--duplicate",
                    "2",
                    "--output",
                    "out",
                    "--export-obj",
                    "a.stl",
                    "b.stl",
                ],
            )

    def test_apply_transforms_prefers_native_specific_method(self) -> None:
        backend = Slic3rBackend()
        called = {}

        def native_apply(model_paths, load_paths, cli_overrides, repeated, transform_args, output_dir, export_format):
            called["model_paths"] = model_paths
            called["load_paths"] = load_paths
            called["cli_overrides"] = cli_overrides
            called["repeated"] = repeated
            called["transform_args"] = transform_args
            called["output_dir"] = output_dir
            called["export_format"] = export_format
            return 0

        module = SimpleNamespace(apply_transforms=native_apply)

        with patch.object(backend, "_load_native_module", return_value=module):
            result = apply_transforms(
                [load_model("a.stl"), load_model("b.stl")],
                Slic3rTransforms(merge=True, duplicate=2),
                load_config(["printer.ini"], {"fill_density": "20%"}),
                output_dir="out",
                export_format="obj",
                client=Slic3rClient(backend=backend),
            )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(called["model_paths"], ["a.stl", "b.stl"])
        self.assertEqual(called["load_paths"], ["printer.ini"])
        self.assertEqual(called["cli_overrides"], {"fill_density": "20%"})
        self.assertEqual(called["repeated"], {})
        self.assertEqual(called["transform_args"], ["--merge", "--duplicate", "2"])
        self.assertEqual(called["output_dir"], "out")
        self.assertEqual(called["export_format"], "obj")

    def test_apply_transforms_prefers_native_handles_when_available(self) -> None:
        backend = Slic3rBackend()
        called = {}
        native_config = object()
        native_model_a = object()
        native_model_b = object()

        def create_config(load_paths, cli_overrides, repeated):
            called["load_paths"] = load_paths
            called["cli_overrides"] = cli_overrides
            called["repeated"] = repeated
            return native_config

        def native_load_model(path):
            called.setdefault("model_paths", []).append(path)
            return native_model_a if path == "a.stl" else native_model_b

        def native_apply_handles(model_handles, config_handle, transform_payload, output_dir, export_format):
            called["model_handles"] = model_handles
            called["config_handle"] = config_handle
            called["transform_payload"] = transform_payload
            called["output_dir"] = output_dir
            called["export_format"] = export_format
            return 0

        module = SimpleNamespace(
            create_config=create_config,
            load_model=native_load_model,
            apply_transforms_handle=native_apply_handles,
        )

        with patch.object(backend, "_load_native_module", return_value=module):
            result = apply_transforms(
                [load_model("a.stl"), load_model("b.stl")],
                Slic3rTransforms(merge=True, duplicate=2, rotate=45),
                load_config(["printer.ini"], {"fill_density": "20%"}),
                output_dir="out",
                export_format="obj",
                client=Slic3rClient(backend=backend),
            )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(called["model_paths"], ["a.stl", "b.stl"])
        self.assertEqual(called["load_paths"], ["printer.ini"])
        self.assertEqual(called["cli_overrides"], {"fill_density": "20%"})
        self.assertEqual(called["repeated"], {})
        self.assertEqual(called["model_handles"], [native_model_a, native_model_b])
        self.assertIs(called["config_handle"], native_config)
        self.assertEqual(called["transform_payload"], {"merge": True, "duplicate": 2, "rotate": 45})
        self.assertEqual(called["output_dir"], "out")
        self.assertEqual(called["export_format"], "obj")

    def test_apply_transforms_cut_prefers_native_handles(self) -> None:
        backend = Slic3rBackend()
        called = {}
        native_config = object()
        native_model = object()

        def create_config(load_paths, cli_overrides, repeated):
            return native_config

        def native_load_model(path):
            return native_model

        def native_apply_handles(model_handles, config_handle, transform_payload, output_dir, export_format):
            called["model_handles"] = model_handles
            called["config_handle"] = config_handle
            called["transform_payload"] = transform_payload
            called["output_dir"] = output_dir
            called["export_format"] = export_format
            return 0

        module = SimpleNamespace(
            create_config=create_config,
            load_model=native_load_model,
            apply_transforms_handle=native_apply_handles,
        )

        with patch.object(backend, "_load_native_module", return_value=module):
            result = apply_transforms(
                load_model("a.stl"),
                Slic3rTransforms(cut=1.5),
                load_config(["printer.ini"]),
                output_dir="out",
                export_format="stl",
                client=Slic3rClient(backend=backend),
            )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(called["model_handles"], [native_model])
        self.assertIs(called["config_handle"], native_config)
        self.assertEqual(called["transform_payload"], {"cut": 1.5})
        self.assertEqual(called["output_dir"], "out")
        self.assertEqual(called["export_format"], "stl")

    def test_backend_prefers_in_process_native_module(self) -> None:
        backend = Slic3rBackend()
        module = SimpleNamespace(run_cli=lambda args: 7 if args == ["--help"] else 1)

        with patch.object(backend, "_load_native_module", return_value=module):
            result = backend.run(["--help"])

        self.assertEqual(result.command, ("--help",))
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_validate_config_forwards_help_probe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "native-cli"
            capture = root / "captured.txt"
            _make_executable(
                script,
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                f"pathlib.Path({str(capture)!r}).write_text('\\n'.join(sys.argv[1:]), encoding='utf-8')\n",
            )

            backend = Slic3rBackend(repo_root=root, env={"SLIC3R_NATIVE_CLI": str(script)})
            result = validate_config(
                load_config(["printer.ini"], {"layer_height": 0.2}),
                client=Slic3rClient(backend=backend),
            )

            self.assertEqual(result.returncode, 0)
            self.assertEqual(
                capture.read_text(encoding="utf-8").splitlines(),
                ["--load", "printer.ini", "--layer-height", "0.2", "--help"],
            )

    def test_validate_config_prefers_native_specific_method(self) -> None:
        backend = Slic3rBackend()
        module = SimpleNamespace(validate_config=lambda load_paths, cli_overrides, repeated: 0)

        with patch.object(backend, "_load_native_module", return_value=module):
            result = validate_config(
                load_config(["printer.ini"], {"layer_height": 0.2}),
                client=Slic3rClient(backend=backend),
            )

        self.assertEqual(result.command, ("--load", "printer.ini", "--layer-height", "0.2", "--help"))
        self.assertEqual(result.returncode, 0)

    def test_validate_config_prefers_native_handle_when_available(self) -> None:
        backend = Slic3rBackend()
        called = {}
        native_config = object()

        def create_config(load_paths, cli_overrides, repeated):
            called["load_paths"] = load_paths
            called["cli_overrides"] = cli_overrides
            called["repeated"] = repeated
            return native_config

        module = SimpleNamespace(
            create_config=create_config,
            validate_config_handle=lambda handle: 0 if handle is native_config else 1,
        )

        with patch.object(backend, "_load_native_module", return_value=module):
            result = validate_config(
                load_config(["printer.ini"], {"layer_height": 0.2}),
                client=Slic3rClient(backend=backend),
            )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(called["load_paths"], ["printer.ini"])
        self.assertEqual(called["cli_overrides"], {"layer_height": "0.2"})
        self.assertEqual(called["repeated"], {})

    def test_save_config_invokes_save_action(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "native-cli"
            capture = root / "captured.txt"
            _make_executable(
                script,
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                f"pathlib.Path({str(capture)!r}).write_text('\\n'.join(sys.argv[1:]), encoding='utf-8')\n",
            )

            backend = Slic3rBackend(repo_root=root, env={"SLIC3R_NATIVE_CLI": str(script)})
            result = save_config(
                load_config([], {"fill_density": "20%"}),
                "saved.ini",
                client=Slic3rClient(backend=backend),
            )

            self.assertEqual(result.returncode, 0)
            self.assertEqual(
                capture.read_text(encoding="utf-8").splitlines(),
                ["--fill-density", "20%", "--save", "saved.ini"],
            )

    def test_save_config_prefers_native_handle_when_available(self) -> None:
        backend = Slic3rBackend()
        called = {}
        native_config = object()

        def create_config(load_paths, cli_overrides, repeated):
            called["load_paths"] = load_paths
            called["cli_overrides"] = cli_overrides
            called["repeated"] = repeated
            return native_config

        def save_config_handle(handle, output_path):
            called["handle"] = handle
            called["output_path"] = output_path
            return 0

        module = SimpleNamespace(
            create_config=create_config,
            save_config_handle=save_config_handle,
        )

        with patch.object(backend, "_load_native_module", return_value=module):
            result = save_config(
                load_config([], {"fill_density": "20%"}),
                "saved.ini",
                client=Slic3rClient(backend=backend),
            )

        self.assertEqual(result.returncode, 0)
        self.assertIs(called["handle"], native_config)
        self.assertEqual(called["output_path"], "saved.ini")

    def test_slice_to_gcode_prefers_native_specific_method(self) -> None:
        backend = Slic3rBackend()
        called = {}

        def native_slice(model_paths, load_paths, cli_overrides, repeated, transform_args, output_path):
            called["model_paths"] = model_paths
            called["load_paths"] = load_paths
            called["cli_overrides"] = cli_overrides
            called["repeated"] = repeated
            called["transform_args"] = transform_args
            called["output_path"] = output_path
            return 0

        module = SimpleNamespace(slice_to_gcode=native_slice)

        with patch.object(backend, "_load_native_module", return_value=module):
            result = slice_to_gcode(
                load_model("cube.stl"),
                load_config(["printer.ini"], {"layer_height": 0.2}, {"post_process": ["after.py"]}),
                "cube.gcode",
                transforms=Slic3rTransforms(rotate=45),
                client=Slic3rClient(backend=backend),
            )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(called["model_paths"], ["cube.stl"])
        self.assertEqual(called["load_paths"], ["printer.ini"])
        self.assertEqual(called["cli_overrides"], {"layer_height": "0.2"})
        self.assertEqual(called["repeated"], {"post_process": ["after.py"]})
        self.assertEqual(called["transform_args"], ["--rotate", "45"])
        self.assertEqual(called["output_path"], "cube.gcode")

    def test_slice_to_gcode_prefers_native_handles_without_transforms(self) -> None:
        backend = Slic3rBackend()
        called = {}
        native_config = object()
        native_model = object()

        def create_config(load_paths, cli_overrides, repeated):
            called["load_paths"] = load_paths
            called["cli_overrides"] = cli_overrides
            called["repeated"] = repeated
            return native_config

        def native_load_model(path):
            called["model_path"] = path
            return native_model

        def native_slice_handle(model_handles, config_handle, transform_payload, output_path):
            called["model_handles"] = model_handles
            called["config_handle"] = config_handle
            called["transform_payload"] = transform_payload
            called["output_path"] = output_path
            return 0

        module = SimpleNamespace(
            create_config=create_config,
            load_model=native_load_model,
            slice_to_gcode_handles=native_slice_handle,
        )

        with patch.object(backend, "_load_native_module", return_value=module):
            result = slice_to_gcode(
                load_model("cube.stl"),
                load_config(["printer.ini"], {"layer_height": 0.2}, {"post_process": ["after.py"]}),
                "cube.gcode",
                client=Slic3rClient(backend=backend),
            )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(called["load_paths"], ["printer.ini"])
        self.assertEqual(called["cli_overrides"], {"layer_height": "0.2"})
        self.assertEqual(called["repeated"], {"post_process": ["after.py"]})
        self.assertEqual(called["model_path"], "cube.stl")
        self.assertEqual(called["model_handles"], [native_model])
        self.assertIs(called["config_handle"], native_config)
        self.assertEqual(called["transform_payload"], {})
        self.assertEqual(called["output_path"], "cube.gcode")

    def test_slice_to_gcode_prefers_native_handles_with_merge_transform(self) -> None:
        backend = Slic3rBackend()
        called = {}
        native_config = object()
        native_model_a = object()
        native_model_b = object()

        def create_config(load_paths, cli_overrides, repeated):
            return native_config

        def native_load_model(path):
            return native_model_a if path == "a.stl" else native_model_b

        def native_slice_handles(model_handles, config_handle, transform_payload, output_path):
            called["model_handles"] = model_handles
            called["config_handle"] = config_handle
            called["transform_payload"] = transform_payload
            called["output_path"] = output_path
            return 0

        module = SimpleNamespace(
            create_config=create_config,
            load_model=native_load_model,
            slice_to_gcode_handles=native_slice_handles,
        )

        with patch.object(backend, "_load_native_module", return_value=module):
            result = slice_to_gcode(
                [load_model("a.stl"), load_model("b.stl")],
                load_config(["printer.ini"]),
                "merged.gcode",
                transforms=Slic3rTransforms(merge=True, rotate=45),
                client=Slic3rClient(backend=backend),
            )

        self.assertEqual(result.returncode, 0)
        self.assertEqual(called["model_handles"], [native_model_a, native_model_b])
        self.assertIs(called["config_handle"], native_config)
        self.assertEqual(called["transform_payload"], {"merge": True, "rotate": 45})
        self.assertEqual(called["output_path"], "merged.gcode")

    def test_check_returncode_raises_command_error(self) -> None:
        backend = Slic3rBackend()
        module = SimpleNamespace(run_cli=lambda args: 3)

        with patch.object(backend, "_load_native_module", return_value=module):
            with self.assertRaises(Slic3rCommandError):
                slice_to_gcode(
                    load_model("cube.stl"),
                    load_config(["printer.ini"]),
                    "cube.gcode",
                    client=Slic3rClient(backend=backend),
                )


if __name__ == "__main__":
    unittest.main()
