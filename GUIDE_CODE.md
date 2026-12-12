# Code expliqué — service FastAPI NYC Taxi

Ce guide accompagne le projet complet. Tu n’as pas besoin de recopier chaque fichier : ils sont déjà dans l’archive. Lis d’abord README.md pour le lancement, puis les explications ci-dessous avec le code regroupé.

## Les rôles à retenir

- **Le modèle entraîné** contient les coefficients et l’encodeur appris.
- **La fonction de features** reproduit la préparation du notebook.
- **FastAPI** reçoit, valide, prédit et renvoie du JSON.
- **Le navigateur** affiche un formulaire et la réponse.
- **Uvicorn** est le serveur qui exécute FastAPI.
- **Docker** emballe le code, l’environnement et le modèle.
- **GitHub Actions** exécutera les contrôles automatiquement.
- **EC2** exécutera ultérieurement le conteneur.
- **MLflow** reste l’historique des expériences, pas le serveur de chaque prédiction dans cette première version.

## Exemple de bout en bout

L’utilisateur envoie la zone 140, la zone 68 et le lundi à 19h29 à New York. La fonction prépare les chaînes `140`, `68`, `140_68`, `19`, `0`, `0_19`. La pipeline encode ces catégories avec son vocabulaire existant puis calcule une durée. L’API vérifie la sortie et renvoie la réponse au formulaire. Aucune soustraction avec une heure d’arrivée et aucun entraînement à cette étape.

Les plages 1–263 (IDs) et 1–60 (durée) ne sont pas la même chose. La première contrôle les entrées géographiques proposées ; la seconde est une politique d’abstention sur la sortie liée au périmètre historique du modèle.


## 1. app/features.py

C’est le lien entre le notebook et le service. Cette fonction ne fait pas d’apprentissage : elle fabrique X.

- `FEATURE_COLUMNS` fixe les six noms et leur ordre.
- `DataFrame(index=data.index)` garde les correspondances entre les lignes.
- `astype(str)` transforme les IDs en catégories : le modèle ne doit pas interpréter 140 comme une grandeur supérieure à 68.
- `route` joint les deux IDs avec `_` ; ce n’est ni une soustraction, ni une distance, ni un itinéraire GPS.
- `pd.to_datetime` permet `.dt.hour` et `.dt.dayofweek` ; lundi vaut 0.
- `weekday_hour` explicite l’association jour/heure pour la régression.
- `return features` renvoie les six colonnes. La durée réelle n’en fait pas partie.

La fonction est volontairement identique à la recette v1 du notebook. Changer les features sans réentraîner et reversionner le modèle créerait une incohérence.

```python
"""Recette identique à build_features dans le notebook (version v1)."""

import pandas as pd

FEATURE_COLUMNS = [
    "pickup_zone", "dropoff_zone", "route", "hour", "day_of_week", "weekday_hour"
]


def build_features(data: pd.DataFrame) -> pd.DataFrame:
    # L'index conserve la correspondance entre les colonnes d'une même course.
    features = pd.DataFrame(index=data.index)
    features["pickup_zone"] = data["PULocationID"].astype(str)
    features["dropoff_zone"] = data["DOLocationID"].astype(str)
    # Couple de zones, pas itinéraire GPS.
    features["route"] = features["pickup_zone"] + "_" + features["dropoff_zone"]
    departure = pd.to_datetime(data["tpep_pickup_datetime"])
    features["hour"] = departure.dt.hour.astype(str)
    features["day_of_week"] = departure.dt.dayofweek.astype(str)
    features["weekday_hour"] = features["day_of_week"] + "_" + features["hour"]
    return features

```

## 2. app/schemas.py

Ce fichier décrit le JSON attendu et celui renvoyé. Un schéma n’est pas un algorithme ML.

- `BaseModel` et `Field` sont des outils Pydantic utilisés par FastAPI.
- `extra="forbid"` refuse par exemple une entrée contenant `duration` ou une faute dans un nom de champ.
- `strict=True` impose un vrai entier JSON pour les zones ; une chaîne `"140"` ou un nombre 140.5 n’est pas accepté.
- `ge=1`, `le=263` fixent les bornes des IDs géographiques proposés.
- `datetime` convertit une date ISO lisible en objet Python ; une date illisible produit une réponse 422.
- `TripPrediction` documente la réponse : durée, nom et identité du modèle, avertissements, fuseau et périmètre.
- Le fuseau déclaré est celui du dataset, pas forcément celui du visiteur. Une entrée sans fuseau signifie ici heure locale de New York.

```python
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

```

## 3. app/predictor.py

Ce fichier contient la logique de prédiction et la lecture du modèle.

**`PredictionRejected`** distingue une réponse inutilisable d’une panne inattendue. **`TaxiPredictor`** regroupe la pipeline déjà entraînée, les colonnes attendues et son manifeste.

Dans `predict` :

1. Lire la date de départ. Si elle possède un fuseau, convertir à New York puis retirer le fuseau pour retrouver le format historique du notebook ; sinon conserver l’heure locale saisie.
2. Construire une ligne avec les noms TLC attendus par `build_features`.
3. Fabriquer les six catégories. Récupérer `vocabulary_`, c’est-à-dire les catégories connues par l’encodeur entraîné.
4. Refuser une zone jamais vue. Si seuls les deux IDs sont connus mais pas leur association, conserver les effets généraux et signaler le couple inconnu.
5. Transformer la ligne en dictionnaire, puis appeler **uniquement `pipeline.predict`**. La pipeline réutilise son encodeur et ses coefficients appris. Pas de `fit` dans l’application.
6. Vérifier qu’il y a une seule sortie finie et comprise dans [1,60]. Sinon, s’abstenir avec un message. Ne pas remplacer une prédiction négative par 1 minute.
7. Arrondir la durée acceptée à deux décimales pour l’affichage et renvoyer l’identité du fichier utilisé.

Dans `load_predictor` :

- Vérifier les fichiers, la version de features et les colonnes.
- Comparer les versions de Python et des bibliothèques avec l’export. La stabilité des objets scikit-learn sérialisés exige de garder un environnement compatible.
- Comparer le SHA-256 du `.joblib` à celui du manifeste pour détecter un mélange de fichiers. Ce hash identifie le fichier ; ce n’est pas une preuve d’origine si un attaquant remplace aussi le manifeste.
- Charger le bundle avec `joblib.load`, uniquement parce que c’est ton propre fichier de confiance. La désérialisation n’est pas une opération sûre pour des fichiers inconnus.
- Vérifier que la pipeline contient l’encodeur entraîné.

Le modèle n’est pas téléchargé depuis MLflow à chaque demande ; la version utilisée est une copie locale explicite.

```python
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

```

## 4. app/main.py

Ce fichier assemble le serveur HTTP. Une route relie une URL à une fonction Python.

- `ROOT` et `STATIC` sont construits depuis l’emplacement du fichier Python, pas depuis une hypothèse sur le terminal.
- `create_app` construit une application ; ce mécanisme facilite aussi les tests.
- `lifespan` charge le modèle avant de servir des demandes. Le code avant `yield` correspond au démarrage ; celui après `yield` à l’arrêt.
- `application.state.predictor` conserve le modèle en mémoire. Chaque processus serveur le charge une fois. Ajouter plusieurs workers multiplierait les copies ; cette démo utilise un seul worker.
- `FastAPI(...)` active notamment la documentation `/docs` et le schéma `/openapi.json`.
- `mount("/static", ...)` sert le CSS et JavaScript.
- `GET /` renvoie le fichier HTML. `include_in_schema=False` évite de mélanger la page web avec les opérations API documentées.
- `GET /health` indique que le processus a bien chargé le modèle ; ne mesure ni la précision ni un RMSE en production.
- `POST /predict` reçoit le schéma `TripRequest`, appelle le prédicteur et applique `TripPrediction` à la réponse.
- Les fonctions de route sont synchrones : FastAPI peut les exécuter dans son mécanisme de threadpool ; nous n’écrivons pas une fonction async qui bloque directement la boucle avec du calcul ML.
- `HTTPException(422, ...)` donne un message utilisateur. Une exception imprévue est journalisée côté serveur et donne un 500 générique.
- `app = create_app()` est l’objet chargé par `uvicorn app.main:app` ; le modèle n’est réellement chargé qu’au démarrage du lifespan.

```python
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
        version="1.0.0",
        description="Démonstration historique, sans trafic en temps réel. Entrées en heure de New York.",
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

```

## 5. app/static/index.html

C’est la page affichée par le navigateur, indépendante de Jupyter.

- Les champs `number` limitent les IDs dans le formulaire ; l’API valide aussi, car un client peut contourner le HTML.
- `datetime-local` recueille une date et heure sans fuseau. Le texte précise qu’il faut saisir l’heure de New York.
- Les noms des champs correspondent aux clés du JSON de l’API.
- `aria-live="polite"` annonce les mises à jour du résultat aux lecteurs d’écran.
- Le texte décrit une estimation historique, pas une durée exacte ni un routage temps réel.
- CSS et JavaScript sont chargés localement ; pas de CDN, police externe, bibliothèque frontend ou clé d’API nécessaire.

```html
<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>NYC Taxi — durée estimée</title>
  <link rel="stylesheet" href="/static/style.css">
  <script src="/static/app.js" defer></script>
</head>
<body>
  <main>
    <header><span class="brand">NYC TAXI / DATA PROJECT</span><a href="/docs">Documentation API ↗</a></header>
    <section class="intro"><span class="eyebrow">PRÉDICTION DE DURÉE</span>
      <h1>Une course.<br>Une durée estimée.</h1>
      <p>Choisissez les zones de départ et d’arrivée et le moment du départ. Le modèle estime la durée à partir des trajets historiques de New York.</p>
    </section>
    <section class="workspace">
      <form id="trip-form" class="card">
        <h2>Votre trajet</h2>
        <div class="zones">
          <label>Zone de départ<input name="pickup_zone" type="number" min="1" max="263" step="1" value="140" required></label>
          <label>Zone d’arrivée<input name="dropoff_zone" type="number" min="1" max="263" step="1" value="68" required></label>
        </div>
        <p class="hint">Identifiants des zones TLC, de 1 à 263. Ce ne sont pas des adresses ni des coordonnées GPS.</p>
        <label>Date et heure du départ<input name="departure_datetime" type="datetime-local" value="2023-02-20T19:29" required></label>
        <p class="hint">Heure locale de New York (America/New_York), même si votre ordinateur est en France.</p>
        <button id="submit-button" type="submit">Estimer la durée <span>→</span></button>
      </form>
      <section class="card result" aria-live="polite" aria-atomic="true">
        <span class="eyebrow">ESTIMATION DU MODÈLE</span>
        <p id="status">Prêt à estimer</p>
        <div id="estimate">— <span>min</span></div>
        <p id="message">La durée s’affichera ici après votre demande.</p>
        <p id="model-info" class="hint"></p>
      </section>
    </section>
    <footer><strong>Démonstration sur données historiques.</strong> Modèle entraîné sur janvier 2023 ; périmètre évalué de 1 à 60 minutes. Aucune information de trafic, d’accident ou d’itinéraire en temps réel. La durée estimée n’est pas une garantie d’arrivée.</footer>
  </main>
</body>
</html>

```

## 6. app/static/app.js

Ce JavaScript s’exécute dans le navigateur, pas dans Python.

- `querySelector` récupère les éléments de la page.
- L’événement `submit` déclenche le traitement du formulaire.
- `preventDefault` empêche le rechargement complet de la page.
- `reportValidity` applique les contrôles HTML et montre une erreur de saisie si nécessaire.
- Le bouton est désactivé pendant l’appel pour éviter les doubles clics.
- `FormData` lit les champs. `Number` produit les entiers JSON attendus pour les zones.
- `fetch('/predict', ...)` appelle l’API de la même origine. Le navigateur envoie une requête POST contenant du JSON.
- `JSON.stringify` transforme un objet JavaScript en texte JSON ; `response.json()` effectue l’opération inverse sur la réponse.
- `AbortSignal.timeout(15000)` limite l’attente côté navigateur à 15 secondes ; il ne constitue pas un timeout global du serveur.
- En cas d’erreur HTTP, `detail` fournit le message explicite. En cas d’échec réseau, le navigateur affiche une indisponibilité.
- `textContent` et `createTextNode` affichent les valeurs sans les interpréter comme du HTML.
- `finally` réactive toujours le bouton. Le code ne connaît pas les coefficients du modèle : il présente la réponse reçue.

```javascript
// Le formulaire et l'API partagent la même origine : pas de serveur frontend séparé.
const form = document.querySelector('#trip-form');
const button = document.querySelector('#submit-button');
const panel = document.querySelector('.result');
const statusText = document.querySelector('#status');
const estimate = document.querySelector('#estimate');
const message = document.querySelector('#message');
const modelInfo = document.querySelector('#model-info');

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!form.reportValidity()) return;
  button.disabled = true;
  panel.classList.remove('error');
  statusText.textContent = 'Calcul en cours…';
  estimate.textContent = '…';
  modelInfo.textContent = '';
  message.textContent = 'Le modèle traite votre demande.';
  const fields = new FormData(form);
  try {
    const response = await fetch('/predict', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        pickup_zone: Number(fields.get('pickup_zone')),
        dropoff_zone: Number(fields.get('dropoff_zone')),
        departure_datetime: fields.get('departure_datetime'),
      }),
      signal: AbortSignal.timeout(15000),
    });
    const data = await response.json();
    if (!response.ok) {
      const detail = typeof data.detail === 'string'
        ? data.detail
        : 'Vérifiez les zones et la date saisies.';
      throw new Error(detail);
    }
    statusText.textContent = 'Durée estimée du trajet';
    estimate.replaceChildren(document.createTextNode(data.duration_minutes.toLocaleString('fr-FR') + ' '));
    const unit = document.createElement('span');
    unit.textContent = 'min';
    estimate.append(unit);
    message.textContent = data.warnings.length
      ? data.warnings.join(' ')
      : 'Estimation historique, sans prise en compte du trafic en direct.';
    modelInfo.textContent = `Modèle : ${data.model_name} · Version du fichier : ${data.model_id}`;
  } catch (error) {
    panel.classList.add('error');
    statusText.textContent = 'Estimation indisponible';
    estimate.textContent = '—';
    message.textContent = error.name === 'TimeoutError'
      ? 'Le serveur met trop de temps à répondre. Réessayez.'
      : error.message;
  } finally {
    button.disabled = false;
  }
});

```

## 7. app/static/style.css

Le CSS ne modifie aucun calcul. Il définit les couleurs, les espacements, les cartes, l’état d’erreur et les tailles. `grid-template-columns` crée deux colonnes sur grand écran ; la règle `@media` les empile sur petit écran. Le résultat a une zone dédiée pour éviter les déplacements brutaux de page.

```css
:root{font-family:Segoe UI,Arial,sans-serif;color:#14251e;background:#f4f3ed;font-synthesis:none}*{box-sizing:border-box}body{margin:0}main{max-width:1080px;margin:auto;padding:32px 28px 40px}header{display:flex;justify-content:space-between;align-items:center;gap:20px;padding-bottom:24px;border-bottom:1px solid #d5dad1}.brand{font-size:12px;letter-spacing:2px;font-weight:800}a{color:#295d42;font-size:13px;text-decoration:none}.intro{padding:48px 0 30px}.eyebrow{font-size:11px;font-weight:800;letter-spacing:2px;color:#52705e}h1{font-size:clamp(38px,6vw,64px);line-height:1.04;letter-spacing:-2px;margin:17px 0 20px}.intro p{max-width:650px;color:#58665d;line-height:1.7;font-size:16px}.workspace{display:grid;grid-template-columns:1.1fr 1fr;gap:22px}.card{background:white;border:1px solid #dce1d7;border-radius:20px;padding:30px}h2{font-size:21px;margin:0 0 25px}.zones{display:grid;grid-template-columns:1fr 1fr;gap:16px}label{display:block;font-size:13px;font-weight:600}input{display:block;width:100%;margin-top:9px;padding:13px 12px;border:1px solid #bdc9bc;border-radius:9px;font:inherit;background:#fcfcf8;color:#14251e}input:focus{outline:2px solid #82ab88;outline-offset:2px}.hint{font-size:12px;color:#6b756d;line-height:1.6;margin:12px 0 23px}button{width:100%;display:flex;justify-content:space-between;padding:15px 18px;font:inherit;font-weight:600;border:0;border-radius:10px;background:#1a4934;color:white;cursor:pointer;margin-top:24px}button:disabled{opacity:.6;cursor:wait}.result{background:#e8eddf;display:flex;flex-direction:column;justify-content:center;min-height:320px}#status{font-size:14px;color:#526250;margin:24px 0 5px}#estimate{font-size:76px;font-weight:650;letter-spacing:-4px;line-height:1.15}#estimate span{font-size:23px;letter-spacing:0;font-weight:400}#message{font-size:14px;line-height:1.65;color:#425540}#model-info{margin-bottom:0}footer{margin-top:30px;font-size:12px;line-height:1.8;color:#677263;max-width:900px}.error #status,.error #message{color:#8f2f25}.error{background:#f8e9df}@media(max-width:700px){main{padding:24px 18px}.workspace{grid-template-columns:1fr}.card{padding:24px}.intro{padding-top:32px}header{align-items:flex-start}.zones{gap:12px}#estimate{font-size:64px}}

```

## 8. scripts/prepare_model.py

C’est une étape d’export, distincte du serveur. À lancer explicitement avec le Python du notebook.

- `argparse` lit l’argument `--source`, qui pointe sur ton vrai dossier `artifacts_taxi`.
- `prepare` vérifie le gagnant attendu, la recette, le périmètre et les versions avant désérialisation.
- Le fichier est celui créé par `joblib.dump({"pipeline": ..., "columns": ...})` dans le notebook. Il ne faut pas fournir un simple estimateur sans ce bundle.
- La présence des étapes `dictvectorizer` et `linearregression` confirme le type de pipeline prévu.
- Le contrôle optionnel sur `prediction_examples.csv` compare des prédictions reproduites aux sorties sauvegardées ; il ne compare pas une prédiction à la durée réelle et ne recalcule pas un RMSE.
- `assert_allclose` tolère de très petits écarts numériques ; un écart important révèle une recette ou un modèle incohérent.
- `shutil.copyfile` copie le modèle, sans entraînement.
- `sha256` calcule son empreinte ; le nom abrégé sert à identifier la version du fichier dans les réponses.
- `packages` conserve les versions ML du contexte d’export. `requirements-model.txt` les fixe pour le service et Docker.
- `manifest.json` conserve les colonnes, l’empreinte, la période, le fuseau et le résultat du contrôle sur exemples.
- Le code sous `if __name__ == "__main__"` s’exécute lorsque tu lances `python -m scripts.prepare_model` ; il ne s’exécute pas quand les tests importent la fonction.

Ne pas lancer ce script depuis un Python dont les bibliothèques diffèrent du notebook. Réexporter un fichier avec de fausses versions ne corrige pas une incompatibilité.

```python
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

```

## 9. Dockerfile

Un Dockerfile est une recette de construction d’image.

- `FROM` choisit un Python 3.11 Linux.
- `ENV` simplifie les journaux et évite les fichiers `.pyc` inutiles.
- `WORKDIR` fixe le dossier de travail dans l’image.
- La commande `apt-get` installe libgomp1, une bibliothèque système utilisée par certaines dépendances ML.
- `COPY requirements...` puis `pip install` installent les outils web et les versions ML réelles de ton export.
- `useradd` crée un utilisateur non-root ; `COPY --chown` attribue le code et le modèle à cet utilisateur.
- `USER` active cet utilisateur pour le processus.
- `EXPOSE` documente le port ; seul `docker run -p ...` publie effectivement un port de l’hôte.
- `HEALTHCHECK` interroge `/health` périodiquement. Il ne mesure pas la qualité du modèle et ne redémarre pas à lui seul un conteneur malsain.
- `CMD` lance Uvicorn. `0.0.0.0` est nécessaire dans le conteneur ; pour le test local, la publication extérieure reste sur 127.0.0.1.

Avant `docker build`, il faut avoir exporté le vrai modèle et `requirements-model.txt`. Aucun modèle factice ne doit être ajouté pour rendre le build artificiellement vert.

```dockerfile
# Python doit correspondre au modèle exporté depuis .venv311.
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /service
# Bibliothèque OpenMP requise par certaines roues Linux scikit-learn.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
# Générer requirements-model.txt AVANT le build avec prepare_model.py.
COPY requirements.txt requirements-model.txt ./
RUN python -m pip install -r requirements.txt -r requirements-model.txt
RUN useradd --create-home --uid 10001 appuser
COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser models ./models
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"]
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

```

## 10. .github/workflows/ci.yml

Cette première automatisation est de la CI, pas encore du CD.

- `on` sélectionne push, pull_request et lancement manuel.
- `permissions: contents: read` donne seulement l’accès au code nécessaire aux tests.
- Le job utilise un runner Ubuntu GitHub.
- `checkout` récupère le code du commit ; `setup-python` installe Python 3.11.
- L’installation des dépendances de test permet de créer une petite pipeline de test dans ce runner.
- `unittest discover` recherche et exécute les tests ; un échec fait échouer le job.
- Les modèles temporaires sont synthétiques, créés et supprimés pendant le test. Ils n’ont aucun lien avec les scores métier de ton notebook.

Le workflow doit être à la racine du dépôt. Le projet livré suppose que le contenu de taxi_service sera cette racine. Il ne récupère pas encore ton modèle réel, ne construit pas d’image de livraison et n’effectue aucune action AWS. La prochaine étape CD devra sélectionner un vrai modèle approuvé, publier une image immuable dans GHCR puis mettre à jour EC2.

```yaml
name: CI — tests du service taxi

on:
  push:
  pull_request:
  workflow_dispatch:

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - name: Récupérer le code
        uses: actions/checkout@v6
      - name: Installer Python
        uses: actions/setup-python@v6
        with:
          python-version: '3.11'
          cache: pip
          cache-dependency-path: requirements-test.txt
      - name: Installer les dépendances de test
        run: python -m pip install -r requirements-test.txt
      - name: Tester features, API et chargement
        run: python -m unittest discover -s tests -v

```

## 11. tests/test_service.py

Les tests ne réentraînent pas ton modèle de production. `setUp` construit une minuscule pipeline de contrôle, avec le même format de bundle que ton notebook, dans un dossier temporaire. `tearDown` supprime ce dossier.

Les 16 tests couvrent : recette des features ; export et parité des exemples ; incohérences de recette et de prédiction ; parité entre API et pipeline ; page/formulaire/santé/docs ; chargement une seule fois ; JSON invalide ; zone inconnue ; avertissement pour couple inconnu ; refus sans clamp des sorties négatives/non finies/hors périmètre ; conversion UTC/New York ; absence de modèle ; corruption ; incompatibilité de version ; erreur interne sans fuite de détails dans la réponse.

`TestClient` appelle l’application en mémoire sans ouvrir le port 8000, et son bloc `with` exécute le lifespan. Les tests de sorties impossibles utilisent un mock pour provoquer précisément ces situations : ce n’est pas le modèle servi à l’utilisateur.

Le succès de ces tests ne prouve pas le RMSE de ton vrai fichier et ne remplace pas un essai du formulaire avec ce fichier sur ton ordinateur.

```python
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
        self.payload = {"pickup_zone": 140, "dropoff_zone": 68, "departure_datetime": "2023-01-09T18:20:00"}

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
        # En janvier : 23h20 UTC = 18h20 à New York.
        with self.client() as client:
            naive = client.post("/predict", json=self.payload).json()
            utc = client.post("/predict", json={**self.payload, "departure_datetime": "2023-01-09T23:20:00Z"}).json()
        self.assertEqual(naive["duration_minutes"], utc["duration_minutes"])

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

```

## Dépendances et fichiers ignorés

`requirements.txt` décrit les outils web ; `requirements-model.txt` est généré depuis ton environnement ML ; `requirements-test.txt` crée un environnement de tests indépendant. La liste web est bornée mais pas un lockfile complet. Les dépendances transitives de l’image pourront être verrouillées et l’image de base fixée par digest au moment de la livraison AWS.

`.gitignore` exclut fichiers privés, environnements, datasets, modèles exportés et données MLflow du dépôt. `.dockerignore` limite le contexte envoyé à Docker : le vrai modèle reste inclus dans l’image, contrairement aux datasets et aux secrets. Ce sont deux mécanismes différents.

Le dossier artifacts_taxi de ton notebook n’est pas supprimé : l’export ne fait qu’en copier le modèle sélectionné. Les notebooks sont conservés à côté du service.
