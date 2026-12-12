"""Contrat JSON et validation des informations reçues."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class TripRequest(BaseModel):
    # Refuser une clé inconnue plutôt que l'ignorer silencieusement.
    model_config = ConfigDict(extra="forbid")
    # 1..263 : zones géographiques TLC ; 264/265 sont exclues de ce formulaire.
    pickup_zone: int = Field(strict=True, ge=1, le=263)
    dropoff_zone: int = Field(strict=True, ge=1, le=263)
    # Sans fuseau : heure locale de New York. Avec fuseau : conversion à New York.
    departure_datetime: datetime


class TripPrediction(BaseModel):
    duration_minutes: float
    model_name: str
    model_id: str
    warnings: list[str]
    timezone: str = "America/New_York"
    supported_duration_minutes: list[int] = [1, 60]
