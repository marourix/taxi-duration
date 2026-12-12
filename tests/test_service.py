"""Tests fonctionnels. Les données synthétiques ne sont jamais livrées comme vrai modèle."""

from datetime import datetime
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import make_pipeline

from app.features import FEATURE_COLUMNS, build_features
from app.main import create_app
from app.predictor import load_predictor
from scripts.prepare_model import prepare


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        # Mini dataset destiné uniquement à vérifier le logiciel, pas sa qualité métier.
        self.raw = pd.DataFrame([
            {"PULocationID": 140, "DOLocationID": 68, "tpep_pickup_datetime": "2023-01-09 18:20:00"},
            {"PULocationID": 140, "DOLocationID": 68, "tpep_pickup_datetime": "2023-01-09 08:20:00"},
            {"PULocationID": 68, "DOLocationID": 140, "tpep_pickup_datetime": "2023-01-10 18:20:00"},
            {"PULocationID": 68, "DOLocationID": 140, "tpep_pickup_datetime": "2023-01-10 08:20:00"},
            {"PULocationID": 140, "DOLocationID": 68, "tpep_pickup_datetime": "2023-01-15 18:20:00"},
            {"PULocationID": 68, "DOLocationID": 140, "tpep_pickup_datetime": "2023-01-15 08:20:00"},
        ])
        features = build_features(self.raw)
        pipeline = make_pipeline(DictVectorizer(sparse=True), LinearRegression())
        pipeline.fit(features.to_dict(orient="records"), [22., 14., 24., 13., 18., 11.])
        self.pipeline = pipeline
        self.source = self.directory / "source"
        self.source.mkdir()
        joblib.dump({"pipeline": pipeline, "columns": FEATURE_COLUMNS}, self.source / "Linear_zones_temps.joblib")
        self.metadata = {
            "selected_on_january": "Linear_zones_temps",
            "feature_version": "zones_route_hour_weekday_v1",
            "features": FEATURE_COLUMNS,
            "duration_scope_minutes": [1, 60],
            "training_period": ["2023-01-01", "2023-01-25 (exclu)"],
            "versions": {"python": platform.python_version(), "numpy": version("numpy"),
                         "pandas": version("pandas"), "sklearn": version("scikit-learn")},
        }
        (self.source / "experiment_metadata.json").write_text(json.dumps(self.metadata), encoding="utf-8")
        examples = self.raw.copy()
        examples["prediction_selected"] = pipeline.predict(features.to_dict(orient="records"))
        examples.to_csv(self.source / "prediction_examples.csv", index=False)
        self.models = self.directory / "models"
        self.requirements = self.directory / "requirements-model.txt"
        self.manifest = prepare(self.source, self.models, self.requirements)
        self.predictor = load_predictor(self.models)
        self.payload = {"pickup_zone": 140, "dropoff_zone": 68, "departure_datetime": "2023-02-06T18:20:00"}

    def tearDown(self):
        self.temporary.cleanup()

    def client(self):
        return TestClient(create_app(self.models))

    def test_feature_recipe_matches_expected_categories(self):
        self.assertEqual(build_features(self.raw).iloc[0].to_dict(), {
            "pickup_zone": "140", "dropoff_zone": "68", "route": "140_68",
            "hour": "18", "day_of_week": "0", "weekday_hour": "0_18",
        })

    def test_export_checks_saved_predictions(self):
        self.assertEqual(self.manifest["notebook_prediction_check"], "passed_on_saved_examples")
        self.assertIn(f"scikit-learn=={version('scikit-learn')}", self.requirements.read_text())

    def test_export_detects_wrong_notebook_features(self):
        self.metadata["features"] = ["duration"]
        (self.source / "experiment_metadata.json").write_text(json.dumps(self.metadata))
        with self.assertRaises(ValueError):
            prepare(self.source, self.models, self.requirements)

    def test_export_detects_prediction_mismatch(self):
        examples = pd.read_csv(self.source / "prediction_examples.csv")
        examples["prediction_selected"] += 10
        examples.to_csv(self.source / "prediction_examples.csv", index=False)
        with self.assertRaises(AssertionError):
            prepare(self.source, self.models, self.requirements)

    def test_api_matches_notebook_pipeline(self):
        expected = float(self.pipeline.predict(build_features(self.raw.iloc[:1]).to_dict(orient="records"))[0])
        with self.client() as client:
            response = client.post("/predict", json=self.payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertAlmostEqual(response.json()["duration_minutes"], expected, places=2)
        self.assertEqual(response.json()["warnings"], [])

    def test_health_and_home(self):
        with self.client() as client:
            self.assertEqual(client.get("/health").json()["status"], "ok")
            home = client.get("/")
            self.assertEqual(home.status_code, 200)
            self.assertIn("Votre trajet", home.text)
            self.assertEqual(client.get("/static/app.js").status_code, 200)
            self.assertEqual(client.get("/docs").status_code, 200)

    def test_model_loads_once_not_per_request(self):
        calls = []
        def loader(directory):
            calls.append(directory)
            return self.predictor
        with TestClient(create_app(self.models, loader=loader)) as client:
            client.post("/predict", json=self.payload)
            client.post("/predict", json=self.payload)
        self.assertEqual(len(calls), 1)

    def test_schema_rejects_bad_requests(self):
        invalid = [
            {**self.payload, "pickup_zone": 0},
            {**self.payload, "dropoff_zone": 264},
            {**self.payload, "pickup_zone": 140.5},
            {**self.payload, "pickup_zone": "140"},
            {**self.payload, "departure_datetime": "pas-une-date"},
            {**self.payload, "duration": 20},
            {"pickup_zone": 140},
        ]
        with self.client() as client:
            for payload in invalid:
                with self.subTest(payload=payload):
                    self.assertEqual(client.post("/predict", json=payload).status_code, 422)

    def test_unknown_zone_is_rejected(self):
        with self.client() as client:
            response = client.post("/predict", json={**self.payload, "pickup_zone": 263})
        self.assertEqual(response.status_code, 422)

    def test_unseen_route_uses_general_effects_and_warns(self):
        with TestClient(create_app(loader=lambda _: self.predictor)) as client:
            with patch.object(self.predictor.pipeline, "predict", return_value=np.array([15.])):
                response = client.post("/predict", json={**self.payload, "dropoff_zone": 140})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["warnings"])

    def test_impossible_predictions_are_not_clipped(self):
        with TestClient(create_app(loader=lambda _: self.predictor)) as client:
            for value in [-3., .5, 65., float("nan"), float("inf")]:
                with self.subTest(value=value):
                    with patch.object(self.predictor.pipeline, "predict", return_value=np.array([value])):
                        self.assertEqual(client.post("/predict", json=self.payload).status_code, 422)

    def test_timezone_is_converted_to_new_york(self):
        # En février : 23h20 UTC = 18h20 à New York.
        with self.client() as client:
            naive = client.post("/predict", json=self.payload).json()
            utc = client.post("/predict", json={**self.payload, "departure_datetime": "2023-02-06T23:20:00Z"}).json()
        self.assertEqual(naive["duration_minutes"], utc["duration_minutes"])

    def test_demo_rejects_dates_outside_february(self):
        with self.client() as client:
            for date in ["2023-01-31T23:59:00", "2023-03-01T00:00:00", "2026-02-06T18:20:00"]:
                response = client.post("/predict", json={**self.payload, "departure_datetime": date})
                self.assertEqual(response.status_code, 422)
                self.assertIn("février 2023", response.json()["detail"])

    def test_demo_boundaries_follow_new_york_timezone(self):
        with TestClient(create_app(loader=lambda _: self.predictor)) as client:
            with patch.object(self.predictor.pipeline, "predict", return_value=np.array([15.])):
                # Le 1er mars à 04h30 UTC est encore le 28 février à New York.
                accepted = client.post("/predict", json={**self.payload, "departure_datetime": "2023-03-01T04:30:00Z"})
                rejected = client.post("/predict", json={**self.payload, "departure_datetime": "2023-02-01T04:30:00Z"})
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(rejected.status_code, 422)

    def test_missing_model_stops_startup(self):
        with self.assertRaises(RuntimeError):
            with TestClient(create_app(self.directory / "absent")):
                pass

    def test_corrupted_model_is_rejected(self):
        with (self.models / "Linear_zones_temps.joblib").open("ab") as file:
            file.write(b"corrupted")
        with self.assertRaisesRegex(RuntimeError, "manifeste"):
            load_predictor(self.models)

    def test_version_mismatch_is_rejected(self):
        self.manifest["packages"]["scikit-learn"] = "0.0.0"
        (self.models / "manifest.json").write_text(json.dumps(self.manifest))
        with self.assertRaisesRegex(RuntimeError, "Version incompatible"):
            load_predictor(self.models)

    def test_internal_error_does_not_expose_exception(self):
        with TestClient(create_app(loader=lambda _: self.predictor)) as client:
            with patch.object(self.predictor.pipeline, "predict", side_effect=RuntimeError("private/path")):
                with self.assertLogs("app.main", level="ERROR"):
                    response = client.post("/predict", json=self.payload)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("private/path", response.text)


if __name__ == "__main__":
    unittest.main()
