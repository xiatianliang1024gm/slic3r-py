import importlib.util
from importlib import import_module
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))

from slic3r import Slic3rClient, Slic3rTransforms, apply_transforms, load_config, load_model, save_config, validate_config


HAS_NATIVE_MODULE = any(importlib.util.find_spec(name) is not None for name in ("_slic3r_native", "slic3r_native"))
E_AXIS_RE = re.compile(r"\bE(-?\d+(?:\.\d+)?)")


def _gcode_metrics(path: Path) -> dict[str, float]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    total_positive_extrusion = 0.0
    last_e = None
    for line in lines:
        match = E_AXIS_RE.search(line)
        if match is None:
            continue
        current_e = float(match.group(1))
        if last_e is not None and current_e > last_e:
            total_positive_extrusion += current_e - last_e
        last_e = current_e
    return {
        "line_count": float(len(lines)),
        "g1_count": float(sum(1 for line in lines if line.startswith("G1 "))),
        "extrusion_move_count": float(sum(1 for line in lines if line.startswith("G1 ") and " E" in line)),
        "total_positive_extrusion": round(total_positive_extrusion, 5),
    }


def _gcode_signature(path: Path) -> dict[str, object]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    command_lines = [line for line in lines if line and not line.startswith(";")]
    tail_comments = [line for line in lines if line.startswith("; ")][-10:]
    return {
        "header_markers": [
            lines[0],
            "; Git Commit: (Unknown revision)",
            "; external perimeters extrusion width = 0.20mm (1.22mm^3/s)",
        ],
        "startup_commands": command_lines[:8],
        "tail_comments": tail_comments,
        "contains_temperature_setup": "M104 S200 ; set temperature" in lines and "M109 S200 ; set temperature and wait for it to be reached" in lines,
        "contains_homing": "G28 ; home all axes" in lines,
    }


@unittest.skipUnless(HAS_NATIVE_MODULE, "native module is not importable")
class NativeIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Slic3rClient()
        self.native_module = import_module("_slic3r_native")
        self.repo_root = Path(__file__).resolve().parents[2]
        self.sample_model = self.repo_root / "src/test/inputs/test_cli/20mmbox.stl"
        self.sample_config = self.repo_root / "src/test/inputs/test_cli/20mmbox_config.ini"

    def test_native_validate_and_save_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "saved.ini"
            config = load_config([self.sample_config], {"layer_height": 0.2})

            result = validate_config(config, client=self.client)
            self.assertEqual(result.returncode, 0)

            result = save_config(config, output, client=self.client)
            self.assertEqual(result.returncode, 0)
            self.assertTrue(output.exists())
            self.assertIn("layer_height = 0.2", output.read_text(encoding="utf-8"))

    def test_native_apply_transforms_exports_stl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            result = apply_transforms(
                load_model(self.sample_model),
                Slic3rTransforms(rotate=45, scale=1.1),
                load_config([self.sample_config]),
                output_dir=output_dir,
                export_format="stl",
                client=self.client,
            )

            self.assertEqual(result.returncode, 0)
            outputs = list(output_dir.glob("*.stl"))
            self.assertEqual(len(outputs), 1)
            self.assertGreater(outputs[0].stat().st_size, 0)

    def test_native_slice_to_gcode_with_transform(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "box.gcode"
            result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config([self.sample_config]),
                output,
                transforms=Slic3rTransforms(rotate=15),
            )

            self.assertEqual(result.returncode, 0)
            self.assertTrue(output.exists())
            metrics = _gcode_metrics(output)
            self.assertGreater(metrics["line_count"], 0)
            self.assertGreater(metrics["extrusion_move_count"], 0)
            self.assertGreater(metrics["total_positive_extrusion"], 0.0)

    def test_native_handle_slice_matches_native_cli_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            handle_output = tmpdir / "handle.gcode"
            cli_output = tmpdir / "cli.gcode"

            result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config([self.sample_config]),
                handle_output,
            )
            self.assertEqual(result.returncode, 0)

            exit_code = self.native_module.run_cli(
                [
                    "--load",
                    str(self.sample_config),
                    "--output",
                    str(cli_output),
                    "--export-gcode",
                    str(self.sample_model),
                ]
            )
            self.assertEqual(exit_code, 0)
            self.assertTrue(handle_output.exists())
            self.assertTrue(cli_output.exists())
            self.assertEqual(_gcode_metrics(handle_output), _gcode_metrics(cli_output))
            self.assertEqual(_gcode_signature(handle_output), _gcode_signature(cli_output))

    def test_native_transformed_single_model_preserves_baseline_gcode_shape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            baseline_output = tmpdir / "baseline.gcode"
            transformed_output = tmpdir / "transformed.gcode"

            baseline_result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config([self.sample_config]),
                baseline_output,
            )
            transformed_result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config([self.sample_config]),
                transformed_output,
                transforms=Slic3rTransforms(rotate=15),
            )

            self.assertEqual(baseline_result.returncode, 0)
            self.assertEqual(transformed_result.returncode, 0)
            baseline_metrics = _gcode_metrics(baseline_output)
            transformed_metrics = _gcode_metrics(transformed_output)
            baseline_signature = _gcode_signature(baseline_output)
            transformed_signature = _gcode_signature(transformed_output)
            self.assertEqual(transformed_metrics["line_count"], baseline_metrics["line_count"])
            self.assertEqual(transformed_metrics["extrusion_move_count"], baseline_metrics["extrusion_move_count"])
            self.assertEqual(
                transformed_metrics["total_positive_extrusion"],
                baseline_metrics["total_positive_extrusion"],
            )
            self.assertEqual(transformed_signature["startup_commands"], baseline_signature["startup_commands"])
            self.assertEqual(transformed_signature["tail_comments"], baseline_signature["tail_comments"])
            self.assertTrue(transformed_signature["contains_temperature_setup"])
            self.assertTrue(transformed_signature["contains_homing"])

    def test_native_handle_slice_supports_merged_multi_model_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            single_output = tmpdir / "single.gcode"
            merged_output = tmpdir / "merged.gcode"
            single_result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config([self.sample_config]),
                single_output,
            )
            merged_result = self.client.slice_to_gcode(
                [load_model(self.sample_model), load_model(self.sample_model)],
                load_config([self.sample_config]),
                merged_output,
                transforms=Slic3rTransforms(merge=True, rotate=10),
            )

            self.assertEqual(single_result.returncode, 0)
            self.assertEqual(merged_result.returncode, 0)
            self.assertTrue(merged_output.exists())
            single_metrics = _gcode_metrics(single_output)
            merged_metrics = _gcode_metrics(merged_output)
            merged_signature = _gcode_signature(merged_output)
            self.assertGreater(merged_metrics["line_count"], single_metrics["line_count"])
            self.assertGreater(merged_metrics["extrusion_move_count"], single_metrics["extrusion_move_count"])
            self.assertGreater(
                merged_metrics["total_positive_extrusion"],
                single_metrics["total_positive_extrusion"],
            )
            self.assertTrue(merged_signature["contains_temperature_setup"])
            self.assertTrue(merged_signature["contains_homing"])
            self.assertEqual(
                merged_signature["tail_comments"],
                _gcode_signature(single_output)["tail_comments"],
            )

    def test_native_slice_metrics_react_to_finer_layer_height_and_more_perimeters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            baseline_output = tmpdir / "baseline.gcode"
            finer_output = tmpdir / "finer.gcode"
            perimeters_output = tmpdir / "perimeters.gcode"

            baseline_result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config([self.sample_config]),
                baseline_output,
            )
            finer_result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config([self.sample_config], {"layer_height": 0.2}),
                finer_output,
            )
            perimeters_result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config([self.sample_config], {"perimeters": 3}),
                perimeters_output,
            )

            self.assertEqual(baseline_result.returncode, 0)
            self.assertEqual(finer_result.returncode, 0)
            self.assertEqual(perimeters_result.returncode, 0)

            baseline_metrics = _gcode_metrics(baseline_output)
            finer_metrics = _gcode_metrics(finer_output)
            perimeters_metrics = _gcode_metrics(perimeters_output)

            self.assertGreater(finer_metrics["line_count"], baseline_metrics["line_count"])
            self.assertGreater(finer_metrics["extrusion_move_count"], baseline_metrics["extrusion_move_count"])
            self.assertGreater(
                finer_metrics["total_positive_extrusion"],
                baseline_metrics["total_positive_extrusion"],
            )

            self.assertGreater(
                perimeters_metrics["extrusion_move_count"],
                baseline_metrics["extrusion_move_count"],
            )
            self.assertGreater(
                perimeters_metrics["total_positive_extrusion"],
                baseline_metrics["total_positive_extrusion"],
            )
            self.assertEqual(
                _gcode_signature(perimeters_output)["startup_commands"],
                _gcode_signature(baseline_output)["startup_commands"],
            )

    def test_native_slice_metrics_react_to_fill_density_and_combined_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            baseline_output = tmpdir / "baseline.gcode"
            fill_output = tmpdir / "fill.gcode"
            combined_output = tmpdir / "combined.gcode"

            baseline_result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config([self.sample_config]),
                baseline_output,
            )
            fill_result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config([self.sample_config], {"fill_density": "20%"}),
                fill_output,
            )
            combined_result = self.client.slice_to_gcode(
                [load_model(self.sample_model)],
                load_config(
                    [self.sample_config],
                    {"layer_height": 0.2, "perimeters": 3, "fill_density": "20%"},
                ),
                combined_output,
            )

            self.assertEqual(baseline_result.returncode, 0)
            self.assertEqual(fill_result.returncode, 0)
            self.assertEqual(combined_result.returncode, 0)

            baseline_metrics = _gcode_metrics(baseline_output)
            fill_metrics = _gcode_metrics(fill_output)
            combined_metrics = _gcode_metrics(combined_output)
            baseline_signature = _gcode_signature(baseline_output)
            fill_signature = _gcode_signature(fill_output)
            combined_signature = _gcode_signature(combined_output)

            self.assertGreater(fill_metrics["line_count"], baseline_metrics["line_count"])
            self.assertGreater(fill_metrics["extrusion_move_count"], baseline_metrics["extrusion_move_count"])
            self.assertGreater(
                fill_metrics["total_positive_extrusion"],
                baseline_metrics["total_positive_extrusion"],
            )

            self.assertGreater(combined_metrics["line_count"], fill_metrics["line_count"])
            self.assertGreater(
                combined_metrics["extrusion_move_count"],
                fill_metrics["extrusion_move_count"],
            )
            self.assertGreater(
                combined_metrics["total_positive_extrusion"],
                fill_metrics["total_positive_extrusion"],
            )

            self.assertEqual(fill_signature["startup_commands"], baseline_signature["startup_commands"])
            self.assertEqual(combined_signature["startup_commands"], baseline_signature["startup_commands"])
            self.assertEqual(fill_signature["tail_comments"], baseline_signature["tail_comments"])
            self.assertEqual(combined_signature["tail_comments"], baseline_signature["tail_comments"])


if __name__ == "__main__":
    unittest.main()
