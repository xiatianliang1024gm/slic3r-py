from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional, Sequence

from .backend import Slic3rBackend, Slic3rRunResult


def _serialize_override(value: object) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (list, tuple)):
        return ",".join(str(item) for item in value)
    return str(value)


@dataclass(frozen=True)
class Slic3rNativeConfigHandle:
    raw: object


@dataclass(frozen=True)
class Slic3rNativeModelHandle:
    raw: object


@dataclass(frozen=True)
class Slic3rConfig:
    load_paths: tuple[Path, ...] = ()
    cli_overrides: dict[str, str] = field(default_factory=dict)
    repeated_cli_overrides: dict[str, tuple[str, ...]] = field(default_factory=dict)
    native_handle: Slic3rNativeConfigHandle | None = None

    def to_cli_args(self) -> list[str]:
        args: list[str] = []
        for path in self.load_paths:
            args.extend(["--load", str(path)])
        for key, value in self.cli_overrides.items():
            flag = f"--{key.replace('_', '-')}"
            args.extend([flag, value])
        for key, values in self.repeated_cli_overrides.items():
            flag = f"--{key.replace('_', '-')}"
            for value in values:
                args.extend([flag, value])
        return args

    def with_overrides(
        self,
        cli_overrides: Optional[Mapping[str, object]] = None,
        repeated_cli_overrides: Optional[Mapping[str, Sequence[object]]] = None,
    ) -> "Slic3rConfig":
        merged_overrides = dict(self.cli_overrides)
        merged_overrides.update(
            {
                key: _serialize_override(value)
                for key, value in (cli_overrides or {}).items()
                if value is not None
            }
        )
        merged_repeated = dict(self.repeated_cli_overrides)
        merged_repeated.update(
            {
                key: tuple(_serialize_override(value) for value in values)
                for key, values in (repeated_cli_overrides or {}).items()
                if values
            }
        )
        return Slic3rConfig(self.load_paths, merged_overrides, merged_repeated)

    def merge(self, other: "Slic3rConfig") -> "Slic3rConfig":
        merged_load_paths = self.load_paths + tuple(path for path in other.load_paths if path not in self.load_paths)
        merged_overrides = dict(self.cli_overrides)
        merged_overrides.update(other.cli_overrides)
        merged_repeated = dict(self.repeated_cli_overrides)
        merged_repeated.update(other.repeated_cli_overrides)
        return Slic3rConfig(merged_load_paths, merged_overrides, merged_repeated)

    def with_native_handle(self, native_handle: object | Slic3rNativeConfigHandle | None) -> "Slic3rConfig":
        if native_handle is not None and not isinstance(native_handle, Slic3rNativeConfigHandle):
            native_handle = Slic3rNativeConfigHandle(native_handle)
        return Slic3rConfig(self.load_paths, dict(self.cli_overrides), dict(self.repeated_cli_overrides), native_handle)


@dataclass(frozen=True)
class Slic3rModel:
    path: Path
    native_handle: Slic3rNativeModelHandle | None = None

    def with_native_handle(self, native_handle: object | Slic3rNativeModelHandle | None) -> "Slic3rModel":
        if native_handle is not None and not isinstance(native_handle, Slic3rNativeModelHandle):
            native_handle = Slic3rNativeModelHandle(native_handle)
        return Slic3rModel(self.path, native_handle)


@dataclass(frozen=True)
class Slic3rTransforms:
    merge: bool = False
    duplicate: Optional[int] = None
    duplicate_grid: Optional[tuple[int, int]] = None
    center: Optional[tuple[float, float]] = None
    align_xy: Optional[tuple[float, float]] = None
    rotate: Optional[float] = None
    rotate_x: Optional[float] = None
    rotate_y: Optional[float] = None
    scale: Optional[float] = None
    scale_to_fit: Optional[tuple[float, float, float]] = None
    cut: Optional[float] = None
    cut_x: Optional[float] = None
    cut_y: Optional[float] = None
    cut_grid: Optional[tuple[float, float]] = None
    split: bool = False
    repair: bool = False
    dont_arrange: bool = False

    def to_cli_args(self) -> list[str]:
        args: list[str] = []
        if self.merge:
            args.append("--merge")
        if self.duplicate is not None:
            args.extend(["--duplicate", str(self.duplicate)])
        if self.duplicate_grid is not None:
            args.extend(["--duplicate-grid", f"{self.duplicate_grid[0]},{self.duplicate_grid[1]}"])
        if self.center is not None:
            args.extend(["--center", f"{self.center[0]},{self.center[1]}"])
        if self.align_xy is not None:
            args.extend(["--align-xy", f"{self.align_xy[0]},{self.align_xy[1]}"])
        if self.rotate is not None:
            args.extend(["--rotate", str(self.rotate)])
        if self.rotate_x is not None:
            args.extend(["--rotate-x", str(self.rotate_x)])
        if self.rotate_y is not None:
            args.extend(["--rotate-y", str(self.rotate_y)])
        if self.scale is not None:
            args.extend(["--scale", str(self.scale)])
        if self.scale_to_fit is not None:
            args.extend(
                ["--scale-to-fit", ",".join(str(component) for component in self.scale_to_fit)]
            )
        if self.cut is not None:
            args.extend(["--cut", str(self.cut)])
        if self.cut_x is not None:
            args.extend(["--cut-x", str(self.cut_x)])
        if self.cut_y is not None:
            args.extend(["--cut-y", str(self.cut_y)])
        if self.cut_grid is not None:
            args.extend(["--cut-grid", f"{self.cut_grid[0]},{self.cut_grid[1]}"])
        if self.split:
            args.append("--split")
        if self.repair:
            args.append("--repair")
        if self.dont_arrange:
            args.append("--dont-arrange")
        return args

    def to_native_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {}
        for key in (
            "merge",
            "duplicate",
            "duplicate_grid",
            "center",
            "align_xy",
            "rotate",
            "rotate_x",
            "rotate_y",
            "scale",
            "scale_to_fit",
            "cut",
            "cut_x",
            "cut_y",
            "cut_grid",
            "split",
            "repair",
            "dont_arrange",
        ):
            value = getattr(self, key)
            if value is None or value is False:
                continue
            payload[key] = value
        return payload

    def supports_native_handle(self) -> bool:
        return True


def load_config(
    paths: Sequence[str | Path] = (),
    cli_overrides: Optional[Mapping[str, object]] = None,
    repeated_cli_overrides: Optional[Mapping[str, Sequence[object]]] = None,
) -> Slic3rConfig:
    overrides = {
        key: _serialize_override(value)
        for key, value in (cli_overrides or {}).items()
        if value is not None
    }
    repeated = {
        key: tuple(_serialize_override(value) for value in values)
        for key, values in (repeated_cli_overrides or {}).items()
        if values
    }
    return Slic3rConfig(tuple(Path(path) for path in paths), overrides, repeated)


def load_model(path: str | Path) -> Slic3rModel:
    return Slic3rModel(Path(path))


class Slic3rClient:
    def __init__(self, backend: Optional[Slic3rBackend] = None):
        self.backend = backend or Slic3rBackend()

    def _run(self, cli_args: Sequence[str], *, check: bool = True) -> Slic3rRunResult:
        result = self.backend.run(cli_args)
        return result.check_returncode() if check else result

    def _materialize_config(self, config: Slic3rConfig) -> Slic3rConfig:
        if config.native_handle is not None:
            return config
        native_handle = self.backend.create_native(
            "create_config",
            [str(path) for path in config.load_paths],
            dict(config.cli_overrides),
            {key: list(values) for key, values in config.repeated_cli_overrides.items()},
        )
        return config if native_handle is None else config.with_native_handle(native_handle)

    def _materialize_models(self, models: Sequence[Slic3rModel]) -> list[Slic3rModel]:
        materialized: list[Slic3rModel] = []
        for model in models:
            if model.native_handle is not None:
                materialized.append(model)
                continue
            native_handle = self.backend.create_native("load_model", str(model.path))
            materialized.append(model if native_handle is None else model.with_native_handle(native_handle))
        return materialized

    def validate_config(self, config: Slic3rConfig, *, check: bool = True) -> Slic3rRunResult:
        config = self._materialize_config(config)
        cli_args = config.to_cli_args()
        cli_args.append("--help")
        if config.native_handle is not None:
            result = self.backend.call_native(
                "validate_config_handle",
                config.native_handle.raw,
                command=cli_args,
            )
            if result is not None:
                return result.check_returncode() if check else result
        result = self.backend.call_native(
            "validate_config",
            [str(path) for path in config.load_paths],
            dict(config.cli_overrides),
            {key: list(values) for key, values in config.repeated_cli_overrides.items()},
            command=cli_args,
        )
        if result is None:
            result = self.backend.run(cli_args)
        return result.check_returncode() if check else result

    def save_config(
        self,
        config: Slic3rConfig,
        output_path: str | Path,
        *,
        check: bool = True,
    ) -> Slic3rRunResult:
        config = self._materialize_config(config)
        cli_args = config.to_cli_args()
        cli_args.extend(["--save", str(output_path)])
        if config.native_handle is not None:
            result = self.backend.call_native(
                "save_config_handle",
                config.native_handle.raw,
                str(output_path),
                command=cli_args,
            )
            if result is not None:
                return result.check_returncode() if check else result
        result = self.backend.call_native(
            "save_config",
            [str(path) for path in config.load_paths],
            dict(config.cli_overrides),
            {key: list(values) for key, values in config.repeated_cli_overrides.items()},
            str(output_path),
            command=cli_args,
        )
        if result is None:
            result = self.backend.run(cli_args)
        return result.check_returncode() if check else result

    def apply_transforms(
        self,
        models: Sequence[Slic3rModel],
        transforms: Optional[Slic3rTransforms] = None,
        config: Optional[Slic3rConfig] = None,
        *,
        output_dir: Optional[str | Path] = None,
        export_format: str = "stl",
        check: bool = True,
    ) -> Slic3rRunResult:
        cli_args: list[str] = []
        effective_config = self._materialize_config(config or Slic3rConfig())
        materialized_models = self._materialize_models(models)
        native_handles = [model.native_handle for model in materialized_models]
        cli_args.extend(effective_config.to_cli_args())
        if transforms is not None:
            cli_args.extend(transforms.to_cli_args())
        if output_dir is not None:
            cli_args.extend(["--output", str(output_dir)])
        cli_args.append(f"--export-{export_format}")
        cli_args.extend(str(model.path) for model in materialized_models)
        if (
            all(handle is not None for handle in native_handles)
            and effective_config.native_handle is not None
            and (transforms is None or transforms.supports_native_handle())
        ):
            result = self.backend.call_native(
                "apply_transforms_handle",
                [handle.raw for handle in native_handles if handle is not None],
                effective_config.native_handle.raw,
                transforms.to_native_payload() if transforms is not None else {},
                str(output_dir) if output_dir is not None else "",
                export_format,
                command=cli_args,
            )
            if result is not None:
                return result.check_returncode() if check else result
        result = self.backend.call_native(
            "apply_transforms",
            [str(model.path) for model in materialized_models],
            [str(path) for path in effective_config.load_paths],
            dict(effective_config.cli_overrides),
            {key: list(values) for key, values in effective_config.repeated_cli_overrides.items()},
            transforms.to_cli_args() if transforms is not None else [],
            str(output_dir) if output_dir is not None else "",
            export_format,
            command=cli_args,
        )
        if result is None:
            result = self.backend.run(cli_args)
        return result.check_returncode() if check else result

    def slice_to_gcode(
        self,
        models: Sequence[Slic3rModel],
        config: Slic3rConfig,
        output_path: str | Path,
        *,
        transforms: Optional[Slic3rTransforms] = None,
        post_process: Sequence[str | Path] = (),
        check: bool = True,
    ) -> Slic3rRunResult:
        effective_config = config.with_overrides(
            repeated_cli_overrides={"post_process": [str(path) for path in post_process]}
        ) if post_process else config
        effective_config = self._materialize_config(effective_config)
        materialized_models = self._materialize_models(models)
        cli_args = effective_config.to_cli_args()
        if transforms is not None:
            cli_args.extend(transforms.to_cli_args())
        cli_args.extend(["--output", str(output_path), "--export-gcode"])
        cli_args.extend(str(model.path) for model in materialized_models)
        if (
            len(materialized_models) >= 1
            and effective_config.native_handle is not None
            and all(model.native_handle is not None for model in materialized_models)
            and (
                len(materialized_models) == 1
                or (transforms is not None and transforms.merge)
            )
        ):
            result = self.backend.call_native(
                "slice_to_gcode_handles",
                [model.native_handle.raw for model in materialized_models if model.native_handle is not None],
                effective_config.native_handle.raw,
                transforms.to_native_payload() if transforms is not None else {},
                str(output_path),
                command=cli_args,
            )
            if result is not None:
                return result.check_returncode() if check else result
        result = self.backend.call_native(
            "slice_to_gcode",
            [str(model.path) for model in materialized_models],
            [str(path) for path in effective_config.load_paths],
            dict(effective_config.cli_overrides),
            {key: list(values) for key, values in effective_config.repeated_cli_overrides.items()},
            transforms.to_cli_args() if transforms is not None else [],
            str(output_path),
            command=cli_args,
        )
        if result is None:
            result = self.backend.run(cli_args)
        return result.check_returncode() if check else result


def apply_transforms(
    model_or_models: Sequence[Slic3rModel] | Slic3rModel,
    transforms: Optional[Slic3rTransforms] = None,
    config: Optional[Slic3rConfig] = None,
    *,
    output_dir: Optional[str | Path] = None,
    export_format: str = "stl",
    client: Optional[Slic3rClient] = None,
    check: bool = True,
):
    models = [model_or_models] if isinstance(model_or_models, Slic3rModel) else list(model_or_models)
    return (client or Slic3rClient()).apply_transforms(
        models,
        transforms,
        config,
        output_dir=output_dir,
        export_format=export_format,
        check=check,
    )


def slice_to_gcode(
    models: Sequence[Slic3rModel] | Slic3rModel,
    config: Slic3rConfig,
    output_path: str | Path,
    *,
    transforms: Optional[Slic3rTransforms] = None,
    post_process: Sequence[str | Path] = (),
    client: Optional[Slic3rClient] = None,
    check: bool = True,
):
    model_list = [models] if isinstance(models, Slic3rModel) else list(models)
    return (client or Slic3rClient()).slice_to_gcode(
        model_list,
        config,
        output_path,
        transforms=transforms,
        post_process=post_process,
        check=check,
    )


def validate_config(
    config: Slic3rConfig,
    *,
    client: Optional[Slic3rClient] = None,
    check: bool = True,
) -> Slic3rRunResult:
    return (client or Slic3rClient()).validate_config(config, check=check)


def save_config(
    config: Slic3rConfig,
    output_path: str | Path,
    *,
    client: Optional[Slic3rClient] = None,
    check: bool = True,
) -> Slic3rRunResult:
    return (client or Slic3rClient()).save_config(config, output_path, check=check)
