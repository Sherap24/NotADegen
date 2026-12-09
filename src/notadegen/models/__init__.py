"""Baseline score models. ``build_model`` turns a config dict into a model instance."""

from __future__ import annotations

from notadegen.models.base import ScoreModel
from notadegen.models.elo import EloConfig, EloModel
from notadegen.models.goals import GoalModel, GoalModelConfig
from notadegen.models.naive import NaiveConfig, NaiveModel
from notadegen.models.totals import TotalsShrinkConfig, TotalsShrinkModel

MODEL_NAMES = ("naive", "poisson", "dixon_coles", "elo")


SHRINK_KEYS = ("totals_shrink", "league_half_life_days", "league_window_days")


def build_model(cfg: dict) -> ScoreModel:
    cfg = {k: v for k, v in cfg.items() if k not in ("label", "version")}
    shrink = {k: cfg.pop(k) for k in SHRINK_KEYS if k in cfg}
    base = _build_base(cfg)
    if shrink:
        return TotalsShrinkModel(base, TotalsShrinkConfig(**shrink))
    return base


def _build_base(cfg: dict) -> ScoreModel:
    name = cfg.pop("model")
    if name == "naive":
        return NaiveModel(NaiveConfig(**cfg))
    if name in ("poisson", "dixon_coles"):
        cfg.setdefault("dixon_coles", name == "dixon_coles")
        return GoalModel(GoalModelConfig(**cfg))
    if name == "elo":
        return EloModel(EloConfig(**cfg))
    raise ValueError(f"unknown model {name}")
