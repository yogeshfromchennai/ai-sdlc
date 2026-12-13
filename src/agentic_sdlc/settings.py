"""Project settings a person changes from the dashboard: the document format and the model each agent runs on.

Both live in sdlc.config.yaml (`documents.format`, `models`). Reading returns what is set, what each agent ends up
on and why; saving writes only those two sections of the repo's own config (never the company policy's effect,
which is applied again at load).
"""

from pathlib import Path
from typing import Any

import yaml

from . import config, generate, usage
from .stages import (BY_NAME, DEFAULT_MODEL_PROFILE, DEFAULT_ORCHESTRATOR_MODEL, MODEL_ALIASES, MODEL_PROFILES, STAGE_NAMES,
                     all_agents, default_model, stage_of_agent)

TIERS = ("haiku", "sonnet", "opus")


class SettingsError(Exception):
    pass


def _raw(root: Path) -> dict[str, Any]:
    return yaml.safe_load((root / config.CONFIG_FILE).read_text()) or {}


def read(root: Path) -> dict[str, Any]:
    cfg = config.load(root)  # with the company policy applied: what agents really run on
    raw_models = _raw(root).get("models") or {}
    stages = [s for s in STAGE_NAMES if any(stage_of_agent(a) == s for a in all_agents())]
    return {
        "documents": {"format": (cfg.get("documents") or {}).get("format") or generate.DEFAULT_FORMAT,
                      "formats": list(generate.FORMATS), "list": documents()},
        "models": {"profile": raw_models.get("profile") or "",
                   "orchestrator": raw_models.get("orchestrator") or "",
                   "default": raw_models.get("default") or "",
                   "stages": dict(raw_models.get("stages") or {}),
                   "agents": dict(raw_models.get("agents") or {})},
        "orchestrator": {"model": config.orchestrator_model(cfg), "builtin": DEFAULT_ORCHESTRATOR_MODEL},
        "profile": {"name": config.model_profile(cfg), "default": DEFAULT_MODEL_PROFILE, "choices": list(MODEL_PROFILES)},
        "agents": [{"agent": a, "stage": stage_of_agent(a), "builtin": default_model(a, config.model_profile(cfg)),
                    "profiles": {p: default_model(a, p) for p in MODEL_PROFILES},
                    **dict(zip(("model", "source"), config.agent_model_source(cfg, a)))} for a in all_agents()],
        "stages": [{"name": s, "title": BY_NAME[s].title} for s in stages],
        "development": {"parallel_coders": cfg["stages"]["development"].get("parallel_coders", 1), "max": 8},
        "choices": list(MODEL_ALIASES),
        "max_model": (cfg.get("models") or {}).get("max"),
        # USD per million input/output tokens, for the cost hint next to each choice
        "prices": {t: dict(zip(("input", "output"), usage.price(t, cfg)[:2])) for t in TIERS},
    }


def documents() -> list[dict[str, Any]]:
    """The documents agents write, with the template each format starts from and the short format's word limit."""
    from .standards import TEMPLATE_AGENTS, TEMPLATE_TITLES

    out = []
    for name, limit in generate.WORD_LIMITS.items():
        short = f"short/{name}"
        out.append({"name": name, "title": TEMPLATE_TITLES.get(name, name), "agents": TEMPLATE_AGENTS.get(name, []),
                    "group": name.split("/")[0].capitalize() if "/" in name else "Specs",
                    "short": {"template": generate.PROJECT_TEMPLATES.get(short, generate.PROJECT_TEMPLATES[name]),
                              "own_template": short in generate.PROJECT_TEMPLATES, "words": limit},
                    "long": {"template": generate.PROJECT_TEMPLATES[name], "own_template": False, "words": None}})
    return out


def _model(value: Any, where: str) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not (value in MODEL_ALIASES or value.startswith("claude-")):
        raise SettingsError(f"{where}: choose one of {', '.join(MODEL_ALIASES)}")
    return value


def save(root: Path, documents_format: str | None, models: dict[str, Any] | None) -> dict[str, Any]:
    """Write documents.format and models into sdlc.config.yaml. Empty values are removed, so that level falls
    back to the next one (agent → stage → default → the profile's built-in model)."""
    raw = _raw(root)
    if documents_format is not None:
        if documents_format not in generate.FORMATS:
            raise SettingsError(f"documents.format must be one of {', '.join(generate.FORMATS)}")
        raw.setdefault("documents", {})["format"] = documents_format
    if models is not None:
        out: dict[str, Any] = {k: v for k, v in (raw.get("models") or {}).items()
                               if k not in ("profile", "orchestrator", "default", "stages", "agents")}  # e.g. copilot
        if models.get("profile"):
            if models["profile"] not in MODEL_PROFILES:
                raise SettingsError(f"models.profile must be one of {', '.join(MODEL_PROFILES)}")
            out["profile"] = models["profile"]
        for key in ("orchestrator", "default"):
            m = _model(models.get(key), f"models.{key}")
            if m:
                out[key] = m
        for key in ("stages", "agents"):
            picked = {n: m for n, v in (models.get(key) or {}).items() if (m := _model(v, f"models.{key}.{n}"))}
            if picked:
                out[key] = picked
        if out:
            raw["models"] = out
        else:
            raw.pop("models", None)
    try:
        config.validate(raw)
    except config.ConfigError as e:
        raise SettingsError(str(e)) from e
    config.write(root, raw)
    generate.write_claude_md(root, config.load(root))  # CLAUDE.md states the document format
    return read(root)


def save_parallel_coders(root: Path, n: int) -> dict[str, Any]:
    """The project default for how many coders work on one item at once (stages.development.parallel_coders)."""
    if not (isinstance(n, int) and 1 <= n <= 8):
        raise SettingsError("parallel coders must be 1 to 8")
    raw = _raw(root)
    raw.setdefault("stages", {}).setdefault("development", {})["parallel_coders"] = n
    try:
        config.validate(raw)
    except config.ConfigError as e:
        raise SettingsError(str(e)) from e
    config.write(root, raw)
    return read(root)
