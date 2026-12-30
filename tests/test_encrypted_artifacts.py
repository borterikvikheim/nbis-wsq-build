"""age artifact roundtrips with synthetic NBIS packages and temporary keys."""

import hashlib
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from test_package_release import COMMIT, ROOT, make_target

sys.path.insert(0, str(ROOT / "scripts"))
import decrypt_release_artifacts as decrypt
import encrypt_release_artifacts as encrypt
import package_release as pack


class EncryptedArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.age = shutil.which("age")
        cls.keygen = shutil.which("age-keygen")
        if not cls.age or not cls.keygen:
            raise unittest.SkipTest("age and age-keygen are needed for encryption tests")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        for target in pack.TARGETS:
            make_target(self.inputs, target)
        self.identity, self.recipient = self.keypair("first")
        self.downloads = self.root / "encrypted-downloads"
        self.downloads.mkdir()
        self.decrypted = self.root / "release-artifacts"

    def keypair(self, label):
        identity = self.root / f"{label}.agekey"
        subprocess.run([self.keygen, "-o", str(identity)], capture_output=True, check=True)
        recipient = subprocess.run([self.keygen, "-y", str(identity)],
                                   text=True, capture_output=True, check=True).stdout.strip()
        return identity, recipient

    def package(self, target):
        output = self.root / f"candidate-{target}"
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/package_release.py"),
             "--input-root", str(self.inputs), "--output-dir", str(output),
             "--target", target, "--kit-version", "0.1.0", "--commit", COMMIT,
             "--run-id", "12345", "--run-attempt", "1"],
            text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return output

    def encrypted(self, target):
        candidate = self.package(target)
        name = encrypt.artifact_name(target, COMMIT, "12345", "1")
        output = self.downloads / name
        encrypt.encrypt_candidate(candidate, output, target, "0.1.0", COMMIT,
                                  "12345", "1", self.recipient, Path(self.age))
        self.assertEqual({p.name for p in output.iterdir()},
                         {f"{name}.tar.gz.age", encrypt.ENCRYPTED_SUMS})
        self.assertNotIn(b"\r", (output / encrypt.ENCRYPTED_SUMS).read_bytes())
        return output

    def test_four_platform_roundtrip_passes_existing_release_validator(self):
        for target in pack.TARGETS:
            self.encrypted(target)
        decrypt.decrypt_artifacts(self.downloads, self.decrypted, self.identity, Path(self.age))
        self.assertEqual(len(list(self.decrypted.iterdir())), 4)
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/validate_release_set.py"),
             "--artifacts-dir", str(self.decrypted), "--commit", COMMIT,
             "--kit-version", "0.1.0"], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_or_invalid_recipient_fails_without_output(self):
        candidate = self.package("linux-x86_64")
        for recipient in ("", "age1invalid", "age1" + "q" * 58):
            with self.subTest(recipient=recipient[:12]):
                output = self.root / "invalid-output"
                with self.assertRaises(pack.PackageError):
                    encrypt.encrypt_candidate(candidate, output, "linux-x86_64", "0.1.0",
                                              COMMIT, "12345", "1", recipient, Path(self.age))
                self.assertFalse(output.exists())

    def test_official_age_archive_must_match_pinned_sha256(self):
        with patch.object(encrypt.urllib.request, "urlopen", return_value=io.BytesIO(b"wrong archive")):
            with self.assertRaisesRegex(pack.PackageError, "Official age archive SHA-256 mismatch"):
                encrypt.download_age("linux-x86_64", self.root)

    def test_wrong_key_and_corruption_fail_without_plaintext_output(self):
        folder = self.encrypted("macos-arm64")
        wrong_identity, _ = self.keypair("wrong")
        with self.assertRaisesRegex(pack.PackageError, "age decryption failed"):
            decrypt.decrypt_artifacts(self.downloads, self.decrypted, wrong_identity, Path(self.age))
        self.assertFalse(self.decrypted.exists())

        cipher = next(folder.glob("*.age"))
        content = bytearray(cipher.read_bytes())
        content[-1] ^= 1
        cipher.write_bytes(content)
        with self.assertRaisesRegex(pack.PackageError, "Encrypted artifact SHA-256 mismatch"):
            decrypt.decrypt_artifacts(self.downloads, self.decrypted, self.identity, Path(self.age))
        self.assertFalse(self.decrypted.exists())

        (folder / encrypt.ENCRYPTED_SUMS).write_text(
            f"{hashlib.sha256(content).hexdigest()}  {cipher.name}\n")
        with self.assertRaisesRegex(pack.PackageError, "age decryption failed"):
            decrypt.decrypt_artifacts(self.downloads, self.decrypted, self.identity, Path(self.age))
        self.assertFalse(self.decrypted.exists())

    def test_unsafe_bundle_path_and_existing_output_are_rejected(self):
        folder = self.encrypted("windows-x86_64")
        marker = self.decrypted / "marker"
        self.decrypted.mkdir()
        marker.write_text("keep")
        with self.assertRaisesRegex(pack.PackageError, "output already exists"):
            decrypt.decrypt_artifacts(self.downloads, self.decrypted, self.identity, Path(self.age))
        self.assertEqual(marker.read_text(), "keep")
        shutil.rmtree(self.decrypted)

        bundle = self.root / "unsafe.tar.gz"
        with tarfile.open(bundle, "w:gz") as archive:
            entry = tarfile.TarInfo("../escape")
            entry.size = 1
            archive.addfile(entry, io.BytesIO(b"x"))
        cipher = next(folder.glob("*.age"))
        cipher.unlink()
        subprocess.run([self.age, "-r", self.recipient, "-o", str(cipher), str(bundle)],
                       capture_output=True, check=True)
        (folder / encrypt.ENCRYPTED_SUMS).write_text(
            f"{encrypt.sha256_file(cipher)}  {cipher.name}\n")
        with self.assertRaisesRegex(pack.PackageError, "unexpected or unsafe paths"):
            decrypt.decrypt_artifacts(self.downloads, self.decrypted, self.identity, Path(self.age))
        self.assertFalse(self.decrypted.exists())
        self.assertFalse((self.root / "escape").exists())

    def test_workflow_has_no_plaintext_artifact_upload_path(self):
        workflow = (ROOT / ".github/workflows/build-nbis.yml").read_text()
        upload = workflow.split("- name: Upload encrypted release candidate", 1)[1].split(
            "- name: Summarize result", 1)[0]
        self.assertNotIn("release-candidates/", upload)
        self.assertIn("encrypted-artifacts/", upload)
        self.assertIn(".tar.gz.age", upload)
        self.assertIn("SHA256SUMS.age.txt", upload)
        self.assertIn("inputs.upload_artifacts", upload)
        self.assertIn("steps.encrypt_unix.outcome", upload)
        self.assertIn("steps.encrypt_windows.outcome", upload)


if __name__ == "__main__":
    unittest.main()
