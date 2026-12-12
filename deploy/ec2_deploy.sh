#!/usr/bin/env bash
# Exécuté par SSM sur UNE instance EC2 préparée. Image immuable par digest.
set -Eeuo pipefail
IMAGE="${1:?image ECR attendue}"
REGION="${2:?région attendue}"
REGISTRY="${3:?registre attendu}"
[[ "$IMAGE" == "$REGISTRY/"*"@sha256:"* ]] || { echo "Référence image invalide"; exit 1; }
old_present=false
old_renamed=false
new_created=false

rollback() {
    result=$?
    trap - ERR
    echo "Échec de mise à jour ; tentative de restauration."
    docker rm -f taxi-candidate >/dev/null 2>&1 || true
    if $new_created; then docker rm -f taxi-api >/dev/null 2>&1 || true; fi
    if $old_renamed; then
        docker rename taxi-rollback taxi-api
        docker start taxi-api
        echo "Ancien conteneur restauré. Vérifier /health."
    elif $old_present; then
        docker start taxi-api >/dev/null || true
    fi
    exit "$result"
}
trap rollback ERR

healthy() {
    local name="$1"
    for attempt in $(seq 1 40); do
        if docker exec "$name" python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" >/dev/null 2>&1; then
            return 0
        fi
        sleep 2
    done
    docker logs --tail 60 "$name" || true
    return 1
}

aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY"
docker pull "$IMAGE"
docker rm -f taxi-candidate >/dev/null 2>&1 || true
# Le candidat ne publie aucun port : sa santé est contrôlée dans son conteneur.
docker run -d --name taxi-candidate --security-opt no-new-privileges:true "$IMAGE"
healthy taxi-candidate
docker rm -f taxi-candidate

docker rm -f taxi-rollback >/dev/null 2>&1 || true
if docker inspect taxi-api >/dev/null 2>&1; then
    old_present=true
    docker stop taxi-api
    docker rename taxi-api taxi-rollback
    old_renamed=true
fi
new_created=true
docker run -d --name taxi-api --restart unless-stopped \
    --security-opt no-new-privileges:true \
    --log-opt max-size=10m --log-opt max-file=3 \
    -p 8000:8000 "$IMAGE"
healthy taxi-api
trap - ERR
echo "Déploiement réussi : $IMAGE"
# L'ancien conteneur reste arrêté sous le nom taxi-rollback, pour un retour manuel.
