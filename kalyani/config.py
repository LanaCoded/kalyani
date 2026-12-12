"""Config loading: config.yaml defaults + config.local.yaml overrides + env vars."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config.yaml"


def _deep_update(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
    return base


def _expand(obj):
    if isinstance(obj, dict):
        return {k: _expand(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand(v) for v in obj]
    if isinstance(obj, str):
        return os.path.expanduser(obj)
    return obj


def load_config() -> dict:
    with open(DEFAULT_CONFIG) as f:
        cfg = yaml.safe_load(f)
    local = ROOT / "config.local.yaml"
    if local.exists():
        with open(local) as f:
            _deep_update(cfg, yaml.safe_load(f) or {})
    # env always wins for secrets / quick switches
    cfg["llm"]["anthropic"]["api_key"] = os.environ.get("ANTHROPIC_API_KEY", "")
    cfg["llm"]["backend"] = os.environ.get("KALYANI_BACKEND", cfg["llm"]["backend"])
    cfg["llm"]["ollama"]["model"] = os.environ.get("KALYANI_OLLAMA_MODEL",
                                                   cfg["llm"]["ollama"]["model"])
    cfg["llm"].setdefault("groq", {"base_url": "https://api.groq.com/openai/v1",
                                   "model": "openai/gpt-oss-20b", "api_key": ""})
    cfg["llm"]["groq"]["api_key"] = os.environ.get("GROQ_API_KEY", "")
    cfg["llm"]["groq"]["model"] = os.environ.get("GROQ_MODEL", cfg["llm"]["groq"]["model"])
    cfg.setdefault("hud", {})
    cfg["hud"]["mode"] = os.environ.get("KALYANI_HUD_MODE", cfg["hud"].get("mode", "orb"))
    cfg["hud"]["open_browser"] = os.environ.get(
        "KALYANI_OPEN_BROWSER", str(cfg["hud"].get("open_browser", True))
    ).lower() in ("1", "true", "yes")
    return _expand(cfg)
