"""Chargement d'un modèle de confiance, contrôles et prédiction sans réentraînement."""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import warnings
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd
from sklearn.exceptions import InconsistentVersionWarning

from app.features import FEATURE_COLUMNS, build_features
from app.schemas import TripRequest


class PredictionRejected(ValueError):
    """Entrée non prise en charge ou estimation inexploitable."""


@dataclass
class TaxiPredictor:
    pipeline: object
    columns: list[str]
    manifest: dict

    def predict(self, trip: TripRequest) -> dict:
        # Le dataset historique est exprimé en heure locale de New York.
        departure: datetime = trip.departure_datetime
        if departure.tzinfo is not None:
            departure = departure.astimezone(ZoneInfo("America/New_York"))
            departure = departure.replace(tzinfo=None)
        # La démo rejoue le mois de validation historique, pas le trafic actuel.
        if not datetime(2023, 2, 1) <= departure < datetime(2023, 3, 1):
            raise PredictionRejected(
                "Choisis une date entre le 1er et le 28 février 2023, en heure de New York."
            )
        raw = pd.DataFrame([{
            "PULocationID": trip.pickup_zone,
            "DOLocationID": trip.dropoff_zone,
            "tpep_pickup_datetime": departure,
        }])
        features = build_features(raw)
        encoder = self.pipeline.named_steps["dictvectorizer"]
        vocabulary = encoder.vocabulary_
        # Refuser un ID absent de l'apprentissage plutôt que produire une réponse opaque.
        for column in ("pickup_zone", "dropoff_zone"):
            if f"{column}={features.iloc[0][column]}" not in vocabulary:
                raise PredictionRejected(
                    "Une zone choisie n'a pas été observée à l'entraînement. Choisis une autre zone."
                )
        notes = []
        if f"route={features.iloc[0]['route']}" not in vocabulary:
            notes.append("Ce couple de zones était absent de l'échantillon d'entraînement.")
        # Même format que la pipeline du notebook : liste de dictionnaires.
        records = features[self.columns].to_dict(orient="records")
        predicted = np.asarray(self.pipeline.predict(records), dtype=float).reshape(-1)
        if predicted.size != 1 or not np.isfinite(predicted[0]):
            raise PredictionRejected("Le modèle ne fournit pas d'estimation exploitable pour cette course.")
        minutes = float(predicted[0])
        # Règle de SERVICE, ajoutée après l'évaluation : pas de clamp silencieux.
        if not 1 <= minutes <= 60:
            raise PredictionRejected(
                "L'estimation est hors du périmètre de cette démonstration (1 à 60 minutes)."
            )
        return {
            "duration_minutes": round(minutes, 2),
            "model_name": self.manifest["model_name"],
            "model_id": self.manifest["model_sha256"][:12],
            "warnings": notes,
        }


def load_predictor(model_dir: Path) -> TaxiPredictor:
    model_path = model_dir / "Linear_zones_temps.joblib"
    manifest_path = model_dir / "manifest.json"
    if not model_path.is_file() or not manifest_path.is_file():
        raise RuntimeError(
            "Modèle absent. Exécuter scripts/prepare_model.py avec le dossier artifacts_taxi du notebook."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("feature_version") != "zones_route_hour_weekday_v1":
        raise RuntimeError("Recette de features incompatible avec cette application.")
    if manifest.get("columns") != FEATURE_COLUMNS:
        raise RuntimeError("Colonnes du modèle incompatibles.")
    if manifest.get("python_major_minor") != ".".join(platform.python_version().split(".")[:2]):
        raise RuntimeError("Utilise la même version majeure/mineure de Python que l'export du modèle.")
    for package, expected in manifest["packages"].items():
        actual = version(package)
        if actual != expected:
            raise RuntimeError(
                f"Version incompatible de {package} : {actual}, attendu {expected}. "
                "Installer requirements-model.txt dans l'environnement de service."
            )
    digest = sha256(model_path.read_bytes()).hexdigest()
    if digest != manifest["model_sha256"]:
        raise RuntimeError("Le fichier modèle ne correspond pas au manifeste ; refaire l'export.")
    # joblib peut exécuter du code : ne charger que le fichier issu de ton propre notebook.
    with warnings.catch_warnings():
        warnings.simplefilter("error", InconsistentVersionWarning)
        bundle = joblib.load(model_path)
    if not isinstance(bundle, dict) or bundle.get("columns") != FEATURE_COLUMNS:
        raise RuntimeError("Le fichier doit contenir la pipeline et les colonnes du notebook.")
    pipeline = bundle.get("pipeline")
    if not hasattr(pipeline, "predict") or "dictvectorizer" not in pipeline.named_steps:
        raise RuntimeError("Pipeline entraînée invalide.")
    if not hasattr(pipeline.named_steps["dictvectorizer"], "vocabulary_"):
        raise RuntimeError("L'encodeur n'est pas entraîné.")
    return TaxiPredictor(pipeline=pipeline, columns=bundle["columns"], manifest=manifest)
