from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass
class ModuleEntry:
    module_id: str
    enabled: bool
    weight: float
    timeout_sec: float
    manifest: dict[str, Any]


class ModuleRegistry:
    def __init__(
        self,
        modules_yaml: str | Path = "config/modules.yaml",
        plugins_dir: str | Path = "plugins",
        state_store: Any = None,
    ) -> None:
        self.modules_yaml = Path(modules_yaml)
        self.plugins_dir = Path(plugins_dir)
        self.state_store = state_store

    def load_config(self) -> dict[str, Any]:
        base: dict[str, Any] = {"plugins": {}, "connectors": {}}
        if self.modules_yaml.exists():
            loaded = yaml.safe_load(self.modules_yaml.read_text(encoding="utf-8")) or {}
            if isinstance(loaded, dict):
                base.update(loaded)
        if self.state_store is not None and hasattr(self.state_store, "get_system_state"):
            raw = self.state_store.get_system_state("modules_config_json")
            if raw:
                try:
                    override = json.loads(raw)
                    if isinstance(override, dict) and isinstance(override.get("plugins"), dict):
                        plugins_cfg = base.setdefault("plugins", {})
                        for mod_id, mod_vals in override["plugins"].items():
                            if isinstance(mod_vals, dict):
                                cur = dict(plugins_cfg.get(mod_id) or {})
                                cur.update(mod_vals)
                                plugins_cfg[mod_id] = cur
                except Exception:
                    pass
        return base

    def save_config(self, config: dict[str, Any]) -> None:
        self.modules_yaml.parent.mkdir(parents=True, exist_ok=True)
        self.modules_yaml.write_text(
            yaml.safe_dump(config, sort_keys=False), encoding="utf-8"
        )
        if self.state_store is not None and hasattr(self.state_store, "set_system_state"):
            self.state_store.set_system_state("modules_config_json", json.dumps(config))

    def list_plugins(self) -> list[ModuleEntry]:
        cfg = self.load_config().get("plugins", {})
        entries: list[ModuleEntry] = []
        if not self.plugins_dir.exists():
            return entries
        for folder in sorted(self.plugins_dir.iterdir()):
            if not folder.is_dir() or folder.name.startswith("_"):
                continue
            manifest_path = folder / "manifest.yaml"
            if not manifest_path.exists():
                continue
            manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
            mod_id = manifest.get("module_id", folder.name)
            mod_cfg = cfg.get(mod_id, {})
            entries.append(
                ModuleEntry(
                    module_id=mod_id,
                    enabled=bool(mod_cfg.get("enabled", True)),
                    weight=float(mod_cfg.get("weight", 0.2)),
                    timeout_sec=float(mod_cfg.get("timeout_sec", 3.0)),
                    manifest=manifest,
                )
            )
        return entries

    def set_plugin_enabled(self, module_id: str, enabled: bool) -> bool:
        cfg = self.load_config()
        plugins_cfg = cfg.setdefault("plugins", {})
        if module_id not in plugins_cfg:
            plugins_cfg[module_id] = {"enabled": enabled, "weight": 0.2, "timeout_sec": 3.0}
        else:
            plugins_cfg[module_id]["enabled"] = enabled
        self.save_config(cfg)
        return True

    def set_plugin_weight(self, module_id: str, weight: float) -> float:
        clamped = round(max(0.0, min(1.0, float(weight))), 2)
        cfg = self.load_config()
        plugins_cfg = cfg.setdefault("plugins", {})
        if module_id not in plugins_cfg:
            plugins_cfg[module_id] = {"enabled": True, "weight": clamped, "timeout_sec": 3.0}
        else:
            plugins_cfg[module_id]["weight"] = clamped
        self.save_config(cfg)
        return clamped

    def get_weights(self) -> dict[str, float]:
        return {p.module_id: p.weight for p in self.list_plugins() if p.weight > 0}
