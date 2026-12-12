"""Générer des JSON IAM à examiner et coller soi-même dans la console AWS. Aucun appel AWS."""

import argparse
import json
from pathlib import Path
import re


def policies(account: str, region: str, repo: str, bucket: str, key: str, instance: str):
    checks = [(r"\d{12}", account), (r"[a-z]{2}-[a-z]+-\d", region),
              (r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo),
              (r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket),
              (r"taxi-models/[a-f0-9]{64}\.zip", key), (r"i-[a-f0-9]+", instance)]
    if not all(re.fullmatch(pattern, value) for pattern, value in checks):
        raise ValueError("Un argument est invalide. Utiliser les identifiants réels, pas les textes d'exemple.")
    ecr = f"arn:aws:ecr:{region}:{account}:repository/taxi-duration"
    trust = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Federated": f"arn:aws:iam::{account}:oidc-provider/token.actions.githubusercontent.com"},
        "Action": "sts:AssumeRoleWithWebIdentity", "Condition": {"StringEquals": {
            "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
            "token.actions.githubusercontent.com:sub": f"repo:{repo}:environment:production",
        }},
    }]}
    deploy = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{bucket}/{key}"},
        {"Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*"},
        {"Effect": "Allow", "Action": ["ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart",
          "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:DescribeImages"], "Resource": ecr},
        {"Effect": "Allow", "Action": "ssm:SendCommand", "Resource": [
            f"arn:aws:ec2:{region}:{account}:instance/{instance}",
            f"arn:aws:ssm:{region}::document/AWS-RunShellScript",
        ]},
        {"Effect": "Allow", "Action": "ssm:GetCommandInvocation", "Resource": "*"},
    ]}
    pull = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*"},
        {"Effect": "Allow", "Action": ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"], "Resource": ecr},
    ]}
    return {"github-trust.json": trust, "github-permissions.json": deploy, "ec2-pull-ecr.json": pull}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ["account", "region", "repo", "bucket", "key", "instance"]:
        parser.add_argument("--" + field, required=True)
    args = parser.parse_args()
    output = Path("deploy/iam-generated")
    result = policies(**vars(args))
    output.mkdir(parents=True, exist_ok=True)
    for name, value in result.items():
        (output / name).write_text(json.dumps(value, indent=2), encoding="utf-8")
    print("JSON générés dans", output.resolve(), "— aucune ressource AWS n'a été créée.")
