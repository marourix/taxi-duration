# Réaliser toi-même la CI/CD : GitHub Actions → AWS EC2

Ce guide est pour TON application FastAPI déjà fonctionnelle en local. Il fournit les étapes, les fichiers exécutables et les règles IAM, sans créer de ressource à ta place. Le modèle reste la régression enrichie, avec ses fichiers de versions. Aucune nouvelle formation ML n'est nécessaire.

## 0. Le trajet d'une livraison

**Git push → tests → téléchargement du vrai modèle privé → build Docker → test de la vraie image → publication ECR → commande SSM à EC2 → contrôle de santé.** Si le remplacement échoue, le script tente de relancer l'ancien conteneur.

| Élément | Rôle |
|---|---|
| GitHub | Code, tests, Dockerfile et workflows |
| GitHub Actions | Runner qui exécute la CI/CD |
| S3 privé | Archive approuvée contenant ton .joblib, son manifeste et ses versions |
| ECR privé | Registre des images Docker publiées |
| EC2 | Machine qui exécute l'application |
| Systems Manager / SSM | Canal AWS qui transmet la commande au serveur |
| IAM / OIDC | Autorisations temporaires de GitHub et autorisations de l'instance |

Nous utilisons **ECR plutôt que GHCR** pour cette version : les images contenant ton modèle restent dans AWS avec les autorisations IAM, sans jeton GitHub Packages à installer sur EC2. Les étapes CI/build/push/pull restent les mêmes dans leur principe. Le modèle MLflow et une image Docker ne sont pas la même chose : ECR stocke l'image du service, MLflow conserve l'historique ML.

**Compte et crédits :** ta capture indique 100 USD et 183 jours restants au 11 décembre 2026. C'est une limite de plan/crédits, pas une promesse que ton instance peut tourner 183 jours avec ce solde. EC2, son disque, son adresse IPv4, le stockage S3/ECR et les transferts éventuels consomment des ressources. Vérifier la disponibilité des services et le coût estimé dans ta console ; garder le plan gratuit si c'est ton choix, surveiller Billing et les crédits. Ne pas basculer en plan payant pour contourner une option indisponible sans en comprendre la conséquence.

## 1. Valider l'application et Docker localement

Appliquer UI_UPDATE.md, puis :

```powershell
cd C:\Users\MAROURI\Desktop\mlops\taxi_service
..\.venv311\Scripts\python.exe -m unittest discover -s tests -v
docker build -t taxi-duration:local .
docker run --rm --name taxi-local -p 127.0.0.1:8000:8000 taxi-duration:local
```

Arrêter d'abord Uvicorn pour libérer 8000. Tester le formulaire et `/health`. Puis arrêter le conteneur (`Ctrl+C`). Si Docker Desktop n'est pas encore installé : https://docs.docker.com/desktop/setup/install/windows-install/

Le Dockerfile de la première archive reste valable. Il exige le modèle exporté et requirements-model.txt. Il n'envoie ni les Parquet ni la base MLflow dans l'image.

## 2. Mettre LE SERVICE à la racine d'un dépôt GitHub

Important : le dossier contenant `app`, `Dockerfile` et `.github` doit être la **racine du dépôt de l'application**, car le workflow est écrit avec ces chemins. Le notebook peut rester à côté dans `mlops`. Ce guide n'impose pas de déplacer ou supprimer ton ancien dépôt de cours.

Créer dans GitHub un nouveau dépôt, par exemple `taxi-duration-app`, vide (pas de README généré si tu vas pousser les fichiers locaux). Copie son URL HTTPS réelle. Depuis `taxi_service` :

```powershell
git init
git status
git add .
git status
git commit -m "Add taxi API, February demo and CI/CD"
git branch -M main
git remote add origin https://github.com/TON_COMPTE/taxi-duration-app.git
git push -u origin main
```

Remplacer TON_COMPTE. Si Git demande l'identité, configurer `git config user.name "Youssef Marouri"` et `git config user.email "TON_EMAIL_GIT"` dans ce dépôt. Si tu as déjà un dépôt configuré ici, vérifier `git remote -v` avant de changer quoi que ce soit ; pas de push forcé.

Examiner `git status` avant le commit : les environnements, les modèles exportés, `releases`, `_taxi_update`, clés et fichiers MLflow doivent être exclus. Le .gitignore fourni l'applique. **Ne pas supprimer l'exclusion des modèles pour résoudre un build : la livraison les récupérera depuis S3.**

Installer le nouveau `.github/workflows/ci-cd.yml` et supprimer l'ancien ci.yml comme indiqué dans UI_UPDATE.md. Dans GitHub → Actions, voir le job `test` : il doit passer. Le job `release` est pour l'instant `Skipped`, ce qui est normal.

## 3. Préparer l'archive du vrai modèle et S3

Depuis `taxi_service` :

```powershell
..\.venv311\Scripts\python.exe -m scripts.package_model
```

Si models/manifest.json ou requirements-model.txt manque, exécuter d'abord l'export déjà utilisé :

```powershell
..\.venv311\Scripts\python.exe -m scripts.prepare_model --source ..\artifacts_taxi
```

`package_model` génère `releases/<SHA256>.zip` et `releases/release-info.json`. L'archive contient seulement trois fichiers : modèle, manifeste, versions ML. Le SHA-256 est l'empreinte de l'archive, différente de celle du modèle. La CI le vérifie avant extraction. Garder la valeur et `s3_key` indiquées.

Dans la console AWS : https://console.aws.amazon.com/s3/

1. Choisir une région pour TOUTE cette démo, par exemple **Paris, eu-west-3**.
2. Créer un bucket au nom mondialement unique, par exemple `taxi-models-TON_SUFFIXE` (minuscules).
3. Garder **Block all public access** activé et le chiffrement par défaut S3. Le modèle ne doit pas être publié comme un fichier web.
4. Créer un dossier/préfixe `taxi-models`.
5. Dans ce préfixe, téléverser le ZIP `<SHA256>.zip` généré, pas un ZIP contenant seulement ton code.
6. Vérifier que la clé finale correspond à `taxi-models/<SHA256>.zip` du JSON.

Aucune clé AWS n'est nécessaire dans PowerShell pour cette étape : tu peux téléverser depuis la console. Changer de modèle plus tard impliquera un nouvel export, une nouvelle archive, une nouvelle clé et la mise à jour de la configuration approuvée.

## 4. Créer le registre Docker ECR

Console : https://console.aws.amazon.com/ecr/

Dans la même région : Private registry → Repositories → Create repository.

- Visibilité : **Private**.
- Nom : **taxi-duration**, exactement (c'est le nom utilisé par le YAML).
- Pour les premiers essais, conserver les tags modifiables si l'option est proposée ; relancer le même commit peut republier son tag. Le déploiement utilisera de toute façon le **digest immuable** `@sha256:...`, pas `latest`.

Note : ECR est le registre d'images, pas EC2 et pas le Model Registry de MLflow. Une image livrée contient une version de code et une version du modèle ; leurs identifiants sont enregistrés dans des labels et dans le manifeste.

## 5. Préparer une instance EC2 gérée par SSM

### 5a. Rôle de l'instance

Console IAM : https://console.aws.amazon.com/iam/

Roles → Create role → AWS service → **EC2**. Attacher la politique AWS **AmazonSSMManagedInstanceCore**. Nommer le rôle `TaxiEc2Role`.

Ce rôle est destiné à la machine EC2, pas à GitHub. On lui ajoutera l'autorisation de lire ton dépôt ECR après génération des JSON.

### 5b. Lancer l'instance

Console EC2 : https://console.aws.amazon.com/ec2/

Launch instance :

- Nom : `taxi-api-demo`.
- AMI : **Amazon Linux 2023**, officielle, architecture **x86_64**. Ne pas sélectionner ARM pour cette première image construite sur runner x86.
- Type : **t3.small** si éligible/disponible dans ton plan et ta région. Vérifier le coût et l'éligibilité affichés ; les 2 Go de RAM donnent plus de marge que 1 Go pour Python/ML et le contrôle candidat.
- Disque : par exemple 20 Go gp3, vérifier son estimation de coût.
- Réseau : sous-réseau public avec route vers une Internet Gateway et adresse IPv4 publique pour cette démo ; l'agent SSM et ECR doivent être joignables en HTTPS sortant.
- Security group : une règle **Custom TCP 8000 depuis My IP** pour essayer l'application depuis ton ordinateur. Aucun accès SSH entrant n'est requis pour le parcours SSM.
- IAM instance profile, dans Advanced details : **TaxiEc2Role**.
- Key pair : le parcours Session Manager ne dépend pas d'une clé SSH.

Dans **User data**, coller :

```bash
#!/bin/bash
set -eux
dnf install -y docker
systemctl enable --now docker
if ! command -v aws >/dev/null 2>&1; then
  dnf install -y awscli2
fi
```

Créer l'instance, attendre les contrôles d'état. Noter l'**Instance ID** (`i-...`) et son IPv4 publique. `User data` s'exécute au premier démarrage : ce n'est pas un script automatiquement rejoué à chaque modification de texte dans la console.

### 5c. Vérifier la connexion

Sélectionner l'instance → Connect → **Session Manager** → Connect. Dans cette session Linux :

```bash
sudo docker version
aws --version
sudo systemctl status amazon-ssm-agent --no-pager
```

Si l'instance n'apparaît pas connectée : vérifier rôle, agent SSM, accès réseau sortant et attendre la fin d'initialisation. Si Docker n'a pas été installé, consulter `/var/log/cloud-init-output.log` puis exécuter les commandes d'installation manuellement. Ne pas ouvrir 22 par défaut pour contourner le problème.

## 6. Générer les politiques IAM limitées à tes ressources

Il faut : compte AWS à 12 chiffres, région, propriétaire/nom exact du dépôt GitHub, nom de bucket, clé S3 du JSON, Instance ID. Aucun de ces éléments n'est un mot de passe ; ne pas communiquer tes clés privées ou codes MFA.

Depuis PowerShell dans `taxi_service`, remplacer TOUS les exemples :

```powershell
..\.venv311\Scripts\python.exe -m scripts.generate_iam --account "123456789012" --region "eu-west-3" --repo "TON_COMPTE/taxi-duration-app" --bucket "TON_BUCKET" --key "taxi-models/LE_SHA256_REEL.zip" --instance "i-IDENTIFIANT_REEL"
```

Le script refuse les valeurs de remplacement invalides et écrit trois fichiers sous `deploy/iam-generated`. Il ne crée ni rôle ni ressource AWS.

1. Ouvrir **ec2-pull-ecr.json**, examiner son contenu. Dans IAM → TaxiEc2Role → Add permissions → Create inline policy → JSON, coller cette politique. Elle autorise l'instance à récupérer les images du seul dépôt ECR `taxi-duration`.
2. Les deux autres fichiers seront utilisés pour le rôle GitHub ci-dessous.

## 7. Autoriser GitHub avec OIDC

**OIDC** permet au workflow de recevoir une session AWS temporaire. Pas d'Access Key AWS permanente à copier dans GitHub.

### 7a. Fournisseur d'identité

IAM → Identity providers → Add provider :

- Type : OpenID Connect.
- Provider URL : `https://token.actions.githubusercontent.com`.
- Audience : `sts.amazonaws.com`.

Si le fournisseur existe déjà, le réutiliser ; ne pas en créer un doublon.

### 7b. Rôle du workflow

IAM → Roles → Create role → **Custom trust policy** : coller **github-trust.json** généré. Nommer le rôle `TaxiGitHubDeployRole`. Après création, ajouter en inline policy le contenu de **github-permissions.json**.

La confiance est limitée à TON dépôt et à l'environnement GitHub **production**. Les permissions autorisent la lecture du seul objet modèle, la publication dans le seul dépôt ECR et l'envoi d'une commande à UNE instance. La commande SSM peut exécuter du shell sur cette instance ; donner ce rôle uniquement au workflow de livraison approuvé.

Copier l'ARN du rôle créé (`arn:aws:iam::...:role/TaxiGitHubDeployRole`). Ne pas utiliser l'ARN de TaxiEc2Role pour GitHub : ce sont deux identités différentes.

## 8. Configurer GitHub avant d'activer le CD

Dans le dépôt → Settings → Environments → New environment : **production**. Restreindre les branches de déploiement à **main**. Ajouter un reviewer si cette fonctionnalité est disponible sur ton offre GitHub et si tu souhaites une validation avant livraison.

Dans Settings → Secrets and variables → Actions → **Variables**, créer :

| Nom exact | Valeur |
|---|---|
| ENABLE_DEPLOY | `false` pendant la préparation, puis `true` |
| AWS_REGION | `eu-west-3` ou ta région réelle |
| AWS_ROLE_ARN | ARN de TaxiGitHubDeployRole |
| EC2_INSTANCE_ID | `i-...` réel |
| MODEL_BUCKET | Nom du bucket, sans `s3://` |
| MODEL_KEY | `taxi-models/<SHA256>.zip` |
| MODEL_BUNDLE_SHA256 | Les 64 caractères de l'empreinte d'archive |

Ce sont des variables de configuration, pas des clés secrètes. Ne pas créer AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY pour ce parcours. L'action OIDC les obtient temporairement.

Vérifier que le workflow est bien à la racine du dépôt, que la branche s'appelle main, que les tests passent et que la connexion Session Manager fonctionne. Puis passer **ENABLE_DEPLOY à true**.

## 9. Premier déploiement, puis mises à jour

GitHub → Actions → **CI et livraison AWS EC2** → Run workflow → main. Cette option existe parce que le YAML contient `workflow_dispatch`.

Le job `test` doit passer, puis `release` :

1. Vérifie les variables.
2. Assume le rôle via OIDC.
3. Télécharge l'archive privée du modèle depuis S3.
4. Vérifie SHA-256 et contenu, extrait seulement les trois fichiers attendus.
5. Construit l'image avec les versions ML du vrai modèle.
6. Lance la vraie image sur le runner, vérifie `/health` et une prédiction de février.
7. Publie l'image dans ECR avec un tag de commit.
8. Retrouve son digest immuable et l'envoie à EC2 par SSM.
9. Sur EC2, vérifie un conteneur candidat avant de remplacer l'application, puis vérifie la nouvelle instance. En cas d'échec, tente de restaurer le précédent conteneur.

Le script `deploy/ec2_deploy.sh` est envoyé par `scripts/send_deployment.py`. La connexion SSM n'utilise pas d'IP SSH publique, de clé .pem ni de port 22. L'instance tire l'image avec son propre rôle IAM.

Lorsque le job finit avec succès, ouvrir **http://IP_PUBLIQUE_EC2:8000** depuis l'IP autorisée dans le security group. Sur EC2 :

```bash
sudo docker ps
sudo docker logs --tail 80 taxi-api
curl -f http://127.0.0.1:8000/health
```

Ensuite, une modification de code committée et poussée sur main relance les tests et la livraison. Une pull request lance seulement les tests, sans accès AWS. Les déploiements sont sérialisés ; le job en cours n'est pas interrompu par un nouveau push.

## 10. Retour à la version précédente et limitations

La première livraison n'a pas de conteneur précédent. Après une mise à jour réussie, l'ancien reste arrêté sous le nom **taxi-rollback**. Le retour automatique est une tentative contrôlée, pas une garantie en cas de panne de la machine ou de manque de disque.

Pour revenir manuellement, d'abord vérifier `sudo docker ps -a`. S'il existe bien un taxi-rollback valide :

```bash
sudo docker stop taxi-api
sudo docker rename taxi-api taxi-failed
sudo docker rename taxi-rollback taxi-api
sudo docker start taxi-api
curl -f http://127.0.0.1:8000/health
```

Si taxi-failed existe déjà, choisir un autre nom avant cette opération. Le script de mise à jour crée un candidat puis remplace l'ancien service : il peut y avoir une courte interruption. Ce n'est pas une architecture haute disponibilité.

L'accès HTTP sur 8000 est une étape de démonstration depuis ton IP. Pour partager publiquement sur LinkedIn, préparer ensuite HTTPS, un nom de domaine ou point d'entrée adapté, limitation des requêtes selon l'usage, et supervision. Ne pas présenter le filtre My IP comme un accès public pour les recruteurs.

Cette première version ne réentraîne pas dans le pipeline, ne met pas à jour les modèles en fonction de nouveaux RMSE et n'enregistre pas chaque prédiction comme un run MLflow. Le modèle livré est l'archive S3 explicitement sélectionnée et vérifiée.

## 11. Coûts et arrêt de la démo

Surveiller Billing et les crédits. Arrêter l'instance quand tu n'en as plus besoin ; son disque et les archives/images conservées peuvent rester comptabilisés. L'IPv4 publique peut changer après arrêt/redémarrage : SSM cible l'Instance ID, mais le lien du navigateur devra être actualisé. Pour terminer complètement la démo, supprimer les ressources devenues inutiles : instance et volumes associés selon leur configuration, images ECR, objets/bucket S3, rôles devenus inutiles.

## 12. Dépannage par étape

| Échec | Vérifier |
|---|---|
| Job release Skipped | Branche main, événement, ENABLE_DEPLOY=true |
| OIDC AccessDenied | ARN du rôle, provider, audience, repo exact, environment production et branche autorisée |
| S3 AccessDenied/404 | Bucket, clé exacte, région, politique sur cet objet |
| SHA-256 différent | Mauvais ZIP ou mauvaise variable ; ne pas enlever la vérification |
| Build Docker absent modèle | Extraction de l'archive avant build |
| Image ne démarre pas | Logs Docker et versions de bibliothèques du modèle |
| ECR push refusé | Dépôt taxi-duration créé et politique GitHub correspondante |
| SSM InvalidInstanceId | Même région, Instance ID, rôle SSM, agent et connexion réseau |
| ECR pull refusé sur EC2 | Politique ec2-pull-ecr attachée à TaxiEc2Role |
| URL EC2 inaccessible | /health local, port 8000 publié, groupe de sécurité My IP, IPv4/subnet public |
| Date refusée | Février 2023 uniquement, en heure de New York |

## Sources primaires et vérification

- OIDC GitHub/AWS : https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws
- Action d'authentification AWS : https://github.com/aws-actions/configure-aws-credentials
- ECR login : https://github.com/aws-actions/amazon-ecr-login
- Rôle SSM d'instance : https://docs.aws.amazon.com/systems-manager/latest/userguide/setup-instance-permissions.html
- Session Manager : https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager.html
- AMI et agent SSM : https://docs.aws.amazon.com/systems-manager/latest/userguide/ami-preinstalled-agent.html
- Offre EC2 : https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-free-tier-usage.html

Les tests applicatifs, de validation de dates, d'archive et de génération IAM sont exécutés localement. Les YAML/JSON et le shell sont contrôlés syntaxiquement. **Ce pipeline n'a pas été exécuté dans ton compte : image Docker, rôles réels, droits effectifs et déploiement EC2 restent à valider en suivant les étapes.** Aucun crédit n'a été consommé par la préparation de ces fichiers.
