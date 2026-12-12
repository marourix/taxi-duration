"""Démarrer la vraie image localement sur le runner avant publication."""

import json
import subprocess
import sys
import time
from urllib.request import Request, urlopen


def smoke(image: str):
    name = "taxi-ci-smoke"
    try:
        subprocess.run(["docker", "run", "-d", "--name", name,
                        "-p", "127.0.0.1:18080:8000", image], check=True)
        for attempt in range(60):
            try:
                with urlopen("http://127.0.0.1:18080/health", timeout=3) as response:
                    health = json.load(response)
                if health["status"] == "ok":
                    break
            except Exception:
                pass
            time.sleep(2)
        else:
            raise RuntimeError("L'image ne devient pas disponible.")
        payload = {"pickup_zone": 140, "dropoff_zone": 68, "departure_datetime": "2023-02-20T19:29:12"}
        request = Request("http://127.0.0.1:18080/predict", data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=10) as response:
            result = json.load(response)
        assert 1 <= result["duration_minutes"] <= 60
        assert result["model_id"] == health["model_id"]
        print("Vraie image : chargement du modèle et prédiction vérifiés.")
    except Exception:
        subprocess.run(["docker", "logs", name], check=False)
        raise
    finally:
        subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)


if __name__ == "__main__":
    smoke(sys.argv[1])
