from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from scripts.package_model import package
from scripts.unpack_model import unpack
from scripts.generate_iam import policies


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "models").mkdir()
        # Octets de test : jamais chargés comme modèle.
        content = b"test-only-not-a-real-model"
        (self.root / "models/Linear_zones_temps.joblib").write_bytes(content)
        (self.root / "models/manifest.json").write_text(json.dumps({"model_sha256": sha256(content).hexdigest()}))
        (self.root / "requirements-model.txt").write_text("joblib==1.5.3\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_bundle_reproducible_and_extractable(self):
        first = package(self.root)
        second = package(self.root)
        self.assertEqual(first["sha256"], second["sha256"])
        destination = self.root / "runner"
        unpack(Path(first["file"]), first["sha256"], destination)
        self.assertEqual((destination / "models/Linear_zones_temps.joblib").read_bytes(), b"test-only-not-a-real-model")

    def test_bundle_mismatch_rejected(self):
        result = package(self.root)
        with self.assertRaises(ValueError):
            unpack(Path(result["file"]), "0" * 64, self.root / "runner")

    def test_zip_arbitrary_paths_rejected(self):
        archive = self.root / "invalid.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("../../unexpected.txt", "not allowed")
        digest = sha256(archive.read_bytes()).hexdigest()
        with self.assertRaises(ValueError):
            unpack(archive, digest, self.root / "runner")

    def test_iam_scoped_to_environment_instance_and_model(self):
        data = policies("123456789012", "eu-west-3", "owner/taxi", "taxi-test-bucket", "taxi-models/" + "a" * 64 + ".zip", "i-123abc")
        trust = data["github-trust.json"]["Statement"][0]["Condition"]["StringEquals"]
        self.assertEqual(trust["token.actions.githubusercontent.com:sub"], "repo:owner/taxi:environment:production")
        self.assertEqual(data["github-permissions.json"]["Statement"][0]["Action"], "s3:GetObject")
        self.assertIn("instance/i-123abc", data["github-permissions.json"]["Statement"][3]["Resource"][0])

    def test_iam_rejects_placeholder_values(self):
        with self.assertRaises(ValueError):
            policies("ACCOUNT_ID", "eu-west-3", "owner/taxi", "taxi-test-bucket", "taxi-models/" + "a" * 64 + ".zip", "i-123abc")
