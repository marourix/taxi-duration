# NYC Taxi — de ton notebook à une application locale

Cette application utilise **ta régression enrichie sauvegardée** (`Linear_zones_temps.joblib`), pas CatBoost et pas un nouveau modèle. FastAPI sert le formulaire HTML et l'API depuis le même processus. Le serveur lit le modèle une fois au démarrage puis prédit sans entraînement.

Le modèle réel n'est pas dans cette archive : il se trouve dans ton dossier local `artifacts_taxi`. Le service refuse de démarrer sans lui. Aucun modèle synthétique ne le remplace.

## 1. Où placer les fichiers sur Windows

Garde ton notebook, tes données et `.venv311` dans `C:\Users\MAROURI\Desktop\mlops`.

Télécharge `taxi_service.zip`. Depuis ce dossier PowerShell :

```powershell
cd C:\Users\MAROURI\Desktop\mlops
Expand-Archive -LiteralPath "$HOME\Downloads\taxi_service.zip" -DestinationPath .\taxi_service
cd .\taxi_service
```

Adapte uniquement le chemin de l'archive si ton navigateur l'a enregistrée ailleurs. L'archive contient directement `app`, `scripts`, etc., pas un dossier parent supplémentaire. Ne pas utiliser `-Force` pour écraser un autre projet ; si le dossier existe, extraire dans un nouveau dossier.

Organisation après extraction :

```text
mlops/
    .venv311/
    artifacts_taxi/
        Linear_zones_temps.joblib
        experiment_metadata.json
        prediction_examples.csv
    data/
    Taxi_ML_CatBoost.ipynb
    taxi_service/
        app/
        scripts/
        tests/
        models/
        Dockerfile
        requirements.txt
        requirements-test.txt
        README.md
        GUIDE_CODE.md
```

## 2. Installer uniquement les outils web

Depuis `mlops\taxi_service`, utiliser explicitement le Python 3.11 du notebook :

```powershell
..\.venv311\Scripts\python.exe -m pip install -r requirements.txt
```

Pas besoin de `conda`, `source`, d'un nouveau notebook, de MLflow en fonctionnement ni de rouvrir Jupyter pour servir le modèle. Le préfixe `(.venv)` affiché dans le terminal est sans importance pour ces commandes : leur chemin explicite utilise `.venv311`.

Ne pas installer `requirements-test.txt` dans `.venv311` à cette étape : ses versions sont destinées à l'environnement de test, pas à modifier celui du modèle existant.

## 3. Préparer le vrai modèle

```powershell
..\.venv311\Scripts\python.exe -m scripts.prepare_model --source ..\artifacts_taxi
```

Cette commande :

1. Vérifie que le gagnant et la recette des features correspondent au service.
2. Compare Python, NumPy, Pandas et scikit-learn avec les versions documentées lors de l'entraînement.
3. Charge ton fichier de confiance sans réentraîner.
4. Si `prediction_examples.csv` contient `prediction_selected`, compare jusqu'à 20 prédictions sauvegardées avec celles reproduites par le modèle et la fonction `build_features`. Un écart arrête l'export.
5. Copie le `.joblib` dans `models` et écrit `models/manifest.json` (identité du fichier, colonnes, versions).
6. Génère `requirements-model.txt` avec les versions exactes des bibliothèques ML de cet environnement.

Résultat attendu : `Modèle exporté`, un identifiant court et `passed_on_saved_examples` si le CSV est disponible. `not_available` indique que le contrôle sur exemples n'a pas été possible ; ne pas le présenter comme validé.

Le hash identifie le fichier, pas une version du Model Registry MLflow. Tu as enregistré le modèle comme artifact MLflow ; cette application prend ici sa copie locale. Le Registry et le téléchargement automatique d'une version MLflow pourront être ajoutés ultérieurement.

Si une erreur de version apparaît, utiliser le Python de l'entraînement et vérifier les versions, sans remplacer ton modèle ni l'environnement au hasard. La compatibilité entre versions scikit-learn n'est pas garantie. Un `.joblib` peut exécuter du code : ne charger que le fichier produit par ton propre notebook.

## 4. Démarrer l'application

```powershell
..\.venv311\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Garder PowerShell ouvert. Le serveur est prêt lorsque le démarrage est terminé et qu'aucune erreur n'est affichée. URLs :

- Formulaire : http://127.0.0.1:8000
- Documentation interactive : http://127.0.0.1:8000/docs
- Santé du service : http://127.0.0.1:8000/health
- MLflow, s'il est lancé séparément : http://127.0.0.1:5000

`app.main:app` signifie : module Python `app/main.py`, objet nommé `app`. Le port 8000 est distinct de celui de MLflow. `127.0.0.1` limite l'accès à ton ordinateur. `Ctrl+C` arrête le service. Pour le développement, tu peux ajouter `--reload`, mais le modèle sera alors rechargé à chaque redémarrage du processus.

## 5. Essayer une course

Dans le formulaire, commence par les valeurs préremplies : départ 140, arrivée 68, 20 février 2023 à 19h29, **heure de New York**. Il ne faut pas copier la date d'arrivée : elle ne fait pas partie des entrées.

Dans `/docs`, ouvre `POST /predict`, `Try it out`, puis colle :

```json
{
  "pickup_zone": 140,
  "dropoff_zone": 68,
  "departure_datetime": "2023-02-20T19:29:12"
}
```

La valeur dépend de ton fichier entraîné. Exemple de forme de réponse (valeurs illustratives, pas un score réel) :

```json
{
  "duration_minutes": 18.5,
  "model_name": "Linear_zones_temps",
  "model_id": "identifiant",
  "warnings": [],
  "timezone": "America/New_York",
  "supported_duration_minutes": [1, 60]
}
```

Alternative PowerShell :

```powershell
$trip = @{
    pickup_zone = 140
    dropoff_zone = 68
    departure_datetime = "2023-02-20T19:29:12"
} | ConvertTo-Json

Invoke-RestMethod -Uri "http://127.0.0.1:8000/predict" -Method Post -ContentType "application/json" -Body $trip
```

## 6. Le parcours d'une prédiction

1. Le navigateur collecte les deux zones et la date. JavaScript envoie du JSON avec `fetch` à `/predict`.
2. Pydantic vérifie le contrat : IDs entiers de 1 à 263, date lisible, aucun champ inattendu.
3. Une date sans fuseau est interprétée comme heure murale de New York. Une date avec fuseau est convertie à New York avant extraction de l'heure et du jour. Le formulaire ne convertit pas l'heure française automatiquement.
4. `build_features` fabrique les mêmes six chaînes que le notebook.
5. La pipeline réutilise son DictVectorizer déjà appris et ses coefficients de régression.
6. L'API vérifie la sortie puis renvoie un JSON. Le navigateur l'affiche. Aucun appel à `.fit()` dans le code d'application.

Ni dataset Parquet, ni date d'arrivée réelle, ni prix, ni pourboire, ni distance mesurée ne sont nécessaires pour une demande.

## 7. Périmètre et réponses impossibles

Les zones 264/265, catégories spéciales sans zone géographique ordinaire, ne sont pas proposées. Un ID géographique absent de l'apprentissage est refusé pour cette démonstration. Un couple absent mais composé de deux zones connues est accepté avec un avertissement : l'encodeur ignore l'indicatrice route inconnue et la régression utilise les effets généraux connus.

La régression n'est pas contrainte à produire des durées positives. Tu avais observé 32 prédictions négatives sur 30 000 courses. Cette version ne les remplace pas par 1 minute : une estimation non finie ou hors [1,60] donne un refus explicite HTTP 422. Les petites erreurs d'entrée donnent aussi 422 ; une erreur inattendue côté serveur donne 500 sans détails internes ; un modèle indisponible donne 503 (ou empêche le démarrage).

**Cette règle de service ne change pas les scores du notebook.** Les RMSE/MAE historiques ne constituent pas une mesure de cette politique d'abstention. Avant déploiement public, mesurer aussi la proportion de demandes refusées et l'erreur sur les demandes acceptées. Ne pas annoncer une accuracy ou un intervalle garanti.

Modèle entraîné sur janvier 2023, évaluation historique sur février. Pas de trafic en direct, d'accidents, de calcul d'itinéraire ni de garantie sur les trajets contemporains. Les heures d'hiver/été sont converties si l'entrée contient un fuseau ; le formulaire local ne distingue pas les deux occurrences d'une heure ambiguë lors du changement d'heure. Pour une API de production, privilégier un timestamp avec décalage explicite.

## 8. Tester le logiciel

Tests utilisant une petite pipeline entraînée sur des **données synthétiques**, sauvegardée dans un dossier temporaire puis supprimée. Cela teste le logiciel ; cela ne vérifie ni le RMSE de ton modèle ni sa précision métier.

Dans l'environnement du notebook, installer uniquement le client de test :

```powershell
..\.venv311\Scripts\python.exe -m pip install "httpx>=0.27,<1"
..\.venv311\Scripts\python.exe -m unittest discover -s tests -v
```

Les tests vérifient les six features, la parité API/pipeline, les entrées invalides, la conversion du fuseau, le chargement unique, les fichiers corrompus, les versions incompatibles et le refus de prédictions impossibles.

## 9. Docker (après le succès local)

Installer et démarrer Docker Desktop pour Windows si nécessaire : https://docs.docker.com/desktop/setup/install/windows-install/

Choisir les conteneurs Linux. Depuis `taxi_service`, après l'export de ton vrai modèle :

```powershell
docker version
docker build -t taxi-duration:local .
docker run --rm --name taxi-duration -p 127.0.0.1:8000:8000 taxi-duration:local
```

Arrêter d'abord le serveur Uvicorn local (`Ctrl+C`) pour libérer 8000. Puis retrouver le formulaire à http://127.0.0.1:8000 et `/health`. `Ctrl+C` arrête le conteneur lancé au premier plan ; `--rm` le supprime après arrêt, mais conserve l'image et tes fichiers locaux.

L'image contient le code, le modèle, son manifeste et les dépendances nécessaires, sans données d'entraînement ni base MLflow. La commande Docker utilise `0.0.0.0` à l'intérieur du conteneur pour recevoir les connexions publiées par Docker. La publication sur l'hôte reste limitée à `127.0.0.1` pour ce test local.

Le Dockerfile utilise Python 3.11, installe libgomp1 pour OpenMP, réinstalle les versions ML exportées et exécute l'app avec un utilisateur non-root. Un healthcheck interroge `/health`.

Si Docker n'est pas disponible, l'application reste utilisable avec Uvicorn ; on peut terminer cette étape plus tard. Aucun build Docker réel n'a été validé dans l'environnement de préparation de cette archive.

## 10. Première CI GitHub Actions

Le fichier `.github/workflows/ci.yml` est fourni. Il devient actif quand **le contenu de taxi_service est à la racine du dépôt GitHub**. Il installe Python 3.11 et les dépendances de test dans un runner Ubuntu, puis exécute les tests. Les mini-modèles sont créés uniquement dans les tests, pas réutilisés pour la livraison.

Cette CI ne nécessite ni AWS, ni identifiants, ni ton vrai modèle. Elle ne publie pas d'image et ne déploie rien. Le modèle réel et `requirements-model.txt` sont ignorés par Git ; un mécanisme distinct de récupération d'un modèle approuvé sera nécessaire avant un futur build de livraison automatisé.

Quand l'application locale fonctionne, pour un **nouveau dépôt** dont taxi_service sera la racine :

```powershell
git init
git status
git add .
git status
git commit -m "Add taxi prediction API, form and tests"
```

Examiner les fichiers proposés avant le commit : pas de .venv, dataset, clé ou base MLflow. La suite (`remote`, `push`) dépend de ton dépôt GitHub existant ou nouveau : ne pas inventer son URL ni forcer un push sur son historique.

## 11. Ce qu'on déploiera ensuite sur AWS

Une image Docker de CE service (formulaire + API + version précise du vrai modèle), pas le notebook et pas les datasets. EC2 exécutera le conteneur. GHCR stockera les images. GitHub Actions pourra tester, construire, publier puis mettre à jour EC2 avec un contrôle de santé et une possibilité de retour à la version précédente.

Le compte AWS, l'instance, la connexion du serveur, HTTPS et les autorisations de déploiement ne sont pas configurés dans cette archive. On les préparera avec tes informations réelles, après validation locale. Pas de fichier CD rempli avec de faux identifiants. Le serveur MLflow n'est pas nécessaire pour chaque prédiction dans cette première version.

Avant exposition publique : HTTPS, contrôle d'accès/limitation des requêtes selon l'usage, suivi des refus/erreurs et gestion explicite de la version du modèle. La démo locale n'est pas un service de navigation temps réel.

## 12. Dépannage

| Message | Action |
|---|---|
| `No module named fastapi` | Installer requirements.txt avec le Python `.venv311` explicite |
| `Modèle absent` | Exécuter prepare_model ; ne pas fabriquer un autre modèle pour passer le contrôle |
| `Version incompatible` | Vérifier les versions d'entraînement et le Python ; ne pas ignorer l'avertissement |
| `Application Control ... blocked` | Windows bloque un composant ; conserver le message exact, ne pas désactiver globalement les protections |
| `Address already in use` | Arrêter l'autre service utilisant 8000 ou lancer Uvicorn sur 8001 |
| `422` | Lire `detail` : entrée invalide, zone non vue ou durée hors périmètre |
| Docker ne trouve pas requirements-model.txt | Exécuter l'export avant docker build |
| Docker ne se connecte pas au daemon | Ouvrir Docker Desktop et attendre le démarrage du moteur |
| La CI ne démarre pas | Vérifier que .github/workflows est à la racine du dépôt |

## Sources techniques

- FastAPI, lifespan : https://fastapi.tiangolo.com/advanced/events/
- FastAPI, requêtes : https://fastapi.tiangolo.com/tutorial/body/
- Scikit-learn, persistance : https://scikit-learn.org/stable/model_persistence.html
- Docker, Dockerfile : https://docs.docker.com/build/concepts/dockerfile/
- GitHub Actions, Python : https://docs.github.com/en/actions/tutorials/build-and-test-code/python

Le fichier GUIDE_CODE.md explique le code fichier par fichier et reprend les sources regroupées pour les étudier sans les recopier à partir du chat.
