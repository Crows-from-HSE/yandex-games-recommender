"""Рекомендации «Во что сыграть дальше?»: Recommender.load("artifacts").next(liked, disliked, genres, shown)."""

from .model import Card, Recommender

__all__ = ["Card", "Recommender"]
