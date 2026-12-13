# Prédiction de durée des trajets — Projet MLOps

Application de prédiction de la durée des trajets de taxi à New York à partir des zones de départ et d’arrivée et de l’heure de départ. L’interface propose une démonstration historique sur février 2023.

## Modélisation et suivi des expériences

J’ai nettoyé les données, construit des variables géographiques et temporelles, puis comparé la régression linéaire et CatBoost.

J’ai utilisé **MLflow** pour enregistrer les paramètres, les métriques et les fichiers associés à chaque essai.

Le modèle retenu est une **régression linéaire enrichie**, sélectionnée sur une validation chronologique en janvier 2023, puis évaluée sur février.

**RMSE sur les données de février : environ 5,18 minutes.**

## Application et déploiement

J’ai développé l’API et l’interface web avec **FastAPI**, puis conteneurisé l’application avec **Docker**.

J’ai configuré **GitHub Actions** pour automatiser les tests, récupérer le modèle, construire et tester l’image Docker, puis la publier et la déployer sur AWS.

J’ai utilisé **S3** pour stocker l’archive du modèle, **ECR** pour héberger les images Docker et **EC2** pour exécuter l’application.

J’ai configuré les **rôles IAM et OIDC** pour les accès temporaires du pipeline, et utilisé **Systems Manager** pour transmettre les commandes de déploiement au serveur.

## Technologies

Python · Scikit-learn · CatBoost · MLflow · FastAPI · Docker · GitHub Actions · AWS S3 · ECR · EC2 · IAM · Systems Manager
