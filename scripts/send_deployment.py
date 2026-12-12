"""Envoyer le script à l'instance par SSM et attendre son résultat."""

import base64
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time


def main():
    instance = os.environ["EC2_INSTANCE_ID"]
    region = os.environ["AWS_REGION"]
    registry = os.environ["ECR_REGISTRY"]
    image = os.environ["DEPLOY_IMAGE"]
    encoded = base64.b64encode(Path("deploy/ec2_deploy.sh").read_bytes()).decode()
    commands = [
        "mkdir -p /opt/taxi-duration",
        f"printf %s {shlex.quote(encoded)} | base64 --decode > /opt/taxi-duration/deploy.sh",
        "bash /opt/taxi-duration/deploy.sh " + " ".join(map(shlex.quote, [image, region, registry])),
    ]
    parameters = json.dumps({"commands": commands, "executionTimeout": ["900"]})
    response = subprocess.check_output([
        "aws", "ssm", "send-command", "--region", region,
        "--document-name", "AWS-RunShellScript", "--instance-ids", instance,
        "--timeout-seconds", "600", "--parameters", parameters,
        "--comment", "Deploy taxi duration image", "--output", "json",
    ], text=True)
    command_id = json.loads(response)["Command"]["CommandId"]
    print("Commande SSM :", command_id, flush=True)
    for attempt in range(240):
        result = subprocess.run([
            "aws", "ssm", "get-command-invocation", "--region", region,
            "--command-id", command_id, "--instance-id", instance, "--output", "json",
        ], capture_output=True, text=True)
        if result.returncode:
            if "InvocationDoesNotExist" in result.stderr:
                time.sleep(5)
                continue
            raise RuntimeError(result.stderr)
        output = json.loads(result.stdout)
        if output["Status"] in ["Pending", "InProgress", "Delayed"]:
            time.sleep(5)
            continue
        print(output.get("StandardOutputContent", ""))
        print(output.get("StandardErrorContent", ""), file=sys.stderr)
        if output["Status"] != "Success":
            raise RuntimeError("Déploiement SSM en échec : " + output["Status"])
        print("EC2 a confirmé le déploiement.")
        return
    raise TimeoutError("Commande SSM trop longue : vérifier sa progression dans AWS Systems Manager.")


if __name__ == "__main__":
    main()
