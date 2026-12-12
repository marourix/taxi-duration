"""API + formulaire, servis ensemble pour éviter un second serveur frontend."""

from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.predictor import PredictionRejected, load_predictor
from app.schemas import TripPrediction, TripRequest

ROOT = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).resolve().parent / "static"
logger = logging.getLogger(__name__)


def create_app(model_dir: Path | None = None, loader=load_predictor) -> FastAPI:
    directory = model_dir or Path(os.environ.get("MODEL_DIR", str(ROOT / "models")))

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        # Une seule lecture du modèle par processus au démarrage.
        application.state.predictor = loader(directory)
        yield
        application.state.predictor = None

    application = FastAPI(
        title="NYC Taxi — estimation de durée",
        version="1.1.0",
        description="Démo historique : dates de février 2023, heure de New York, sans trafic en temps réel.",
        lifespan=lifespan,
    )
    application.mount("/static", StaticFiles(directory=STATIC), name="static")

    @application.get("/", include_in_schema=False)
    def home():
        return FileResponse(STATIC / "index.html")

    @application.get("/health")
    def health(request: Request):
        predictor = getattr(request.app.state, "predictor", None)
        if predictor is None:
            raise HTTPException(503, "Modèle indisponible")
        return {
            "status": "ok",
            "model_name": predictor.manifest["model_name"],
            "model_id": predictor.manifest["model_sha256"][:12],
        }

    @application.post("/predict", response_model=TripPrediction)
    def predict(trip: TripRequest, request: Request):
        predictor = getattr(request.app.state, "predictor", None)
        if predictor is None:
            raise HTTPException(503, "Modèle indisponible")
        try:
            return predictor.predict(trip)
        except PredictionRejected as error:
            raise HTTPException(422, detail=str(error)) from error
        except Exception as error:
            logger.exception("Échec de prédiction")
            raise HTTPException(500, detail="Erreur interne pendant la prédiction.") from error

    return application


app = create_app()
