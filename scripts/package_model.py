"""Préparer une archive privée du modèle exporté, à téléverser soi-même dans S3."""

from hashlib import sha256
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MEMBERS = ["models/Linear_zones_temps.joblib", "models/manifest.json", "requirements-model.txt"]


def package(root: Path = ROOT) -> dict:
    for member in MEMBERS:
        if not (root / member).is_file():
            raise FileNotFoundError(f"Manque {member}. Exécuter prepare_model avant package_model.")
    manifest = json.loads((root / MEMBERS[1]).read_text(encoding="utf-8"))
    if sha256((root / MEMBERS[0]).read_bytes()).hexdigest() != manifest["model_sha256"]:
        raise ValueError("Le modèle ne correspond pas au manifeste.")
    output = root / "releases"
    output.mkdir(exist_ok=True)
    temporary = output / "model-bundle.tmp"
    # Les dates fixes rendent l'archive reproductible si les fichiers ne changent pas.
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
        for member in MEMBERS:
            info = zipfile.ZipInfo(member, date_time=(2023, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, (root / member).read_bytes())
    checksum = sha256(temporary.read_bytes()).hexdigest()
    destination = output / f"{checksum}.zip"
    temporary.replace(destination)
    result = {"file": str(destination.resolve()), "sha256": checksum,
              "s3_key": f"taxi-models/{checksum}.zip", "model_sha256": manifest["model_sha256"]}
    (output / "release-info.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    print(json.dumps(package(), indent=2))
