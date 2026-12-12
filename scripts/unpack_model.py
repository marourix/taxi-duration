"""Vérifier et extraire l'archive S3 sur le runner, sans désérialiser le modèle."""

from hashlib import sha256
import json
from pathlib import Path
import sys
import zipfile

ALLOWED = {"models/Linear_zones_temps.joblib", "models/manifest.json", "requirements-model.txt"}


def unpack(source: Path, expected: str, root: Path):
    if sha256(source.read_bytes()).hexdigest() != expected:
        raise ValueError("L'archive S3 ne correspond pas au SHA-256 approuvé.")
    with zipfile.ZipFile(source) as archive:
        if len(archive.namelist()) != 3 or set(archive.namelist()) != ALLOWED:
            raise ValueError("Contenu inattendu dans l'archive modèle.")
        # Pas de chemin arbitraire fourni par l'archive : liste autorisée exacte.
        for member in sorted(ALLOWED):
            target = root / member
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(member))
    manifest = json.loads((root / "models/manifest.json").read_text())
    digest = sha256((root / "models/Linear_zones_temps.joblib").read_bytes()).hexdigest()
    if digest != manifest["model_sha256"]:
        raise ValueError("Fichier modèle et manifeste incohérents.")
    print("Archive vérifiée et modèle préparé pour le build.")


if __name__ == "__main__":
    unpack(Path(sys.argv[1]), sys.argv[2], Path.cwd())
