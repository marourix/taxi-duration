"""Exporter TON fichier du notebook, sans réentraîner et sans modèle de remplacement."""

import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import shutil
import warnings

import joblib
import numpy as np
import pandas as pd
from sklearn.exceptions import InconsistentVersionWarning

from app.features import FEATURE_COLUMNS, build_features

ROOT = Path(__file__).resolve().parents[1]


def prepare(source: Path, destination: Path, requirements: Path) -> dict:
    model_path = source / "Linear_zones_temps.joblib"
    metadata_path = source / "experiment_metadata.json"
    for path in (model_path, metadata_path):
        if not path.is_file():
            raise FileNotFoundError(f"Fichier du notebook absent : {path.resolve()}")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if metadata.get("selected_on_january") != "Linear_zones_temps":
        raise ValueError("Ce service est préparé pour la régression enrichie sélectionnée dans ton notebook.")
    if metadata.get("feature_version") != "zones_route_hour_weekday_v1":
        raise ValueError("Version de features inconnue ; ne pas exporter un modèle incompatible.")
    if metadata.get("features") != FEATURE_COLUMNS:
        raise ValueError("Les features du notebook ne correspondent pas à l'application.")
    if metadata.get("duration_scope_minutes") != [1, 60]:
        raise ValueError("Le service est limité au périmètre [1,60] minutes.")
    # Vérifier les versions connues AVANT de désérialiser le fichier.
    mapping = {"numpy": "numpy", "pandas": "pandas", "sklearn": "scikit-learn"}
    for key, package in mapping.items():
        if metadata["versions"][key] != version(package):
            raise RuntimeError(f"{package} diffère de l'entraînement : lancer l'export depuis .venv311 du notebook.")
    python_version = ".".join(platform.python_version().split(".")[:2])
    training_python = ".".join(metadata["versions"]["python"].split(".")[:2])
    if python_version != training_python:
        raise RuntimeError("Lancer l'export avec le Python utilisé pour l'entraînement.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", InconsistentVersionWarning)
        bundle = joblib.load(model_path)
    if not isinstance(bundle, dict) or bundle.get("columns") != FEATURE_COLUMNS:
        raise ValueError("Le .joblib attendu doit contenir pipeline et columns.")
    pipeline = bundle["pipeline"]
    if "dictvectorizer" not in pipeline.named_steps or "linearregression" not in pipeline.named_steps:
        raise ValueError("La pipeline doit contenir DictVectorizer et LinearRegression.")

    parity = "not_available"
    examples_path = source / "prediction_examples.csv"
    if examples_path.is_file():
        examples = pd.read_csv(examples_path, nrows=20)
        if "prediction_selected" in examples.columns:
            features = build_features(examples)
            predicted = pipeline.predict(features[FEATURE_COLUMNS].to_dict(orient="records"))
            np.testing.assert_allclose(predicted, examples["prediction_selected"].to_numpy(), rtol=1e-6, atol=1e-6)
            parity = "passed_on_saved_examples"

    packages = {name: version(name) for name in ["numpy", "pandas", "scipy", "scikit-learn", "joblib"]}
    manifest = {
        "model_name": "Linear_zones_temps",
        "model_sha256": sha256(model_path.read_bytes()).hexdigest(),
        "feature_version": metadata["feature_version"],
        "columns": FEATURE_COLUMNS,
        "python_major_minor": python_version,
        "packages": packages,
        "training_period": metadata["training_period"],
        "duration_scope_minutes": [1, 60],
        "timezone": "America/New_York",
        "notebook_prediction_check": parity,
    }
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(model_path, destination / "Linear_zones_temps.joblib")
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    requirements.write_text("# Généré depuis l'environnement du modèle ; ne pas modifier à la main.\n" +
                            "\n".join(f"{name}=={value}" for name, value in packages.items()) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT.parent / "artifacts_taxi")
    args = parser.parse_args()
    result = prepare(args.source, ROOT / "models", ROOT / "requirements-model.txt")
    print("Modèle exporté :", (ROOT / "models").resolve())
    print("Identifiant du fichier :", result["model_sha256"][:12])
    print("Vérification des exemples du notebook :", result["notebook_prediction_check"])
