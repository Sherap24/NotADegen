"""Baseline score models. ``build_model`` turns a config dict into a model instance."""

from __future__ import annotations

from notadegen.models.base import ScoreModel
from notadegen.models.elo import EloConfig, EloModel
from notadegen.models.goals import GoalModel, GoalModelConfig
from notadegen.models.naive import NaiveConfig, NaiveModel

MODEL_NAMES = ("naive", "poisson", "dixon_coles", "elo")


def build_model(cfg: dict) -> ScoreModel:
    cfg = dict(cfg)
    name = cfg.pop("model")
    if name == "naive":
        return NaiveModel(NaiveConfig(**cfg))
    if name in ("poisson", "dixon_coles"):
        cfg.setdefault("dixon_coles", name == "dixon_coles")
        return GoalModel(GoalModelConfig(**cfg))
    if name == "elo":
        return EloModel(EloConfig(**cfg))
    raise ValueError(f"unknown model {name}")
