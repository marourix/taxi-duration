# Mettre à jour TON application existante

Cette mise à jour conserve le modèle et le manifeste qui fonctionnent déjà dans `taxi_service/models`. Ne pas supprimer ni recréer le projet. Ne pas réentraîner. Les nouveautés : bannière « Démo historique · Février 2023 », calendrier du 1er au 28 février, contrôle équivalent côté API, rappel des périodes d'apprentissage et de démonstration.

## Installation depuis PowerShell

1. Arrêter Uvicorn avec `Ctrl+C` dans la fenêtre qui l'exécute.
2. Télécharger `taxi_update.zip`, puis exécuter depuis le service :

```powershell
cd C:\Users\MAROURI\Desktop\mlops\taxi_service
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
Copy-Item .\app -Destination ".\app_backup_$stamp" -Recurse
Expand-Archive -LiteralPath "$HOME\Downloads\taxi_update.zip" -DestinationPath .\_taxi_update
Copy-Item .\_taxi_update\app\* .\app -Recurse -Force
Copy-Item .\_taxi_update\tests\* .\tests -Recurse -Force
Copy-Item .\_taxi_update\scripts\* .\scripts -Recurse -Force
Copy-Item .\_taxi_update\deploy -Destination . -Recurse -Force
Copy-Item .\_taxi_update\CI_CD_AWS.md . -Force
Copy-Item .\_taxi_update\UI_UPDATE.md . -Force
Copy-Item .\_taxi_update\.gitignore . -Force
Copy-Item .\_taxi_update\.dockerignore . -Force
```

Si `_taxi_update` existe déjà après une première extraction, extraire dans un nouveau dossier et adapter les chemins, plutôt que réextraire aveuglément. Ces commandes remplacent le code de l'application, jamais `models` ni `requirements-model.txt` : ils ne figurent pas dans le ZIP.

Pour activer le nouveau workflow quand tu suivras le guide CI/CD :

```powershell
New-Item -ItemType Directory -Force .\.github\workflows
Copy-Item .\_taxi_update\.github\workflows\ci-cd.yml .\.github\workflows\ci-cd.yml -Force
if (Test-Path .\.github\workflows\ci.yml) { Remove-Item .\.github\workflows\ci.yml }
```

Supprimer l'ancien `ci.yml` évite d'exécuter deux fois les mêmes tests. Le nouveau workflow ne déploie rien tant que `ENABLE_DEPLOY` n'est pas activé dans GitHub.

3. Vérifier les tests (sans réentraîner ton vrai modèle) puis relancer :

```powershell
..\.venv311\Scripts\python.exe -m unittest discover -s tests -v
..\.venv311\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

4. Ouvrir http://127.0.0.1:8000 et faire `Ctrl+F5` pour vider le cache visuel du navigateur.

## Ce qui a changé

| Fichier | Modification |
|---|---|
| app/static/index.html | Bannière, texte explicatif, min/max du calendrier et repères des périodes |
| app/static/style.css | Styles de la bannière, des badges et du récapitulatif |
| app/predictor.py | Rejet des dates hors février 2023, après conversion à New York |
| app/main.py | Version API 1.1.0 et description actualisée |
| tests/test_service.py | Tests adaptés et contrôle des limites de date et du fuseau |
| scripts / deploy / workflow | Préparation de la livraison AWS, à configurer soi-même suivant le guide |

Le JavaScript existant utilise `reportValidity()` : les limites min/max du formulaire sont respectées sans changement de ce fichier.

Exemple de la nouvelle règle API : une date locale `2023-03-01T00:00` est refusée. Une date UTC `2023-03-01T04:30:00Z` est acceptée car elle correspond encore au 28 février à New York. C'est l'heure du dataset qui compte.

Le modèle est inchangé : la restriction à février rend la démo cohérente avec l'évaluation historique, mais n'améliore pas le RMSE. Elle ne prouve pas une précision garantie pour toutes les courses de ce mois.
