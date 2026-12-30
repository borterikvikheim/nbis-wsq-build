"""Package checks that do not need NBIS binaries or a compiler."""

from pathlib import Path
import hashlib
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import package_release as pack
import review_binary
import validate_release_set

COMMIT = "a" * 40


def fake_binary(target):
    if target.startswith("linux-"):
        data = bytearray(64)
        data[:6] = b"\x7fELF\x02\x01"
        data[18:20] = (62).to_bytes(2, "little")
    elif target.startswith("macos-"):
        data = bytearray(64)
        data[:4] = b"\xcf\xfa\xed\xfe"
        cpu = 0x0100000C if target == "macos-arm64" else 0x01000007
        data[4:8] = cpu.to_bytes(4, "little")
    else:
        data = bytearray(128)
        data[:2] = b"MZ"
        data[0x3C:0x40] = (64).to_bytes(4, "little")
        data[64:68] = b"PE\0\0"
        data[68:70] = (0x8664).to_bytes(2, "little")
        data[88:90] = (0x20B).to_bytes(2, "little")
    return bytes(data)


def make_target(root, target):
    folder = root / target
    folder.mkdir()
    suffix = ".exe" if target.startswith("windows-") else ""
    lines = []
    for tool in ("cwsq", "dwsq"):
        name = f"{tool}{suffix}"
        data = fake_binary(target)
        (folder / name).write_bytes(data)
        lines.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
    (folder / "SHA256SUMS").write_text("".join(lines))
    compiler_target = {
        "linux-x86_64": "x86_64-linux-gnu",
        "macos-arm64": "arm64-apple-darwin24.0.0",
        "macos-x86_64": "x86_64-apple-darwin24.0.0",
        "windows-x86_64": "x86_64-w64-mingw32",
    }[target]
    compiler_version = ("Apple clang version 16.0.0 (clang-1600.0.26.4)" if target.startswith("macos-")
                        else "gcc (Test compiler) 14.2.0")
    (folder / "BUILD-INFO.txt").write_text(
        f"NBIS version: 5.0.0\nSource SHA-256: {pack.SOURCE_SHA256}\n"
        f"Build platform: {target}\nCompiler target: {compiler_target}\n"
        f"UTC: 2026-12-29T12:00:00Z\n"
        f"{compiler_version}\nGNU Make 4.3\nGit commit: {COMMIT}\n"
    )
    if target.startswith("linux-"):
        desc = ("ELF 64-bit LSB pie executable, x86-64, version 1 (SYSV), "
                "dynamically linked, interpreter /lib64/ld-linux-x86-64.so.2, "
                "for GNU/Linux 3.2.0, not stripped")
        dep = ("libm.so.6 => /lib/x86_64-linux-gnu/libm.so.6 (0x123)\n"
               "libc.so.6 => /lib/x86_64-linux-gnu/libc.so.6 (0x456)\n"
               "/lib64/ld-linux-x86-64.so.2 (0x789)\nGLIBC_2.17\n")
    elif target.startswith("macos-"):
        desc = ("Mach-O 64-bit arm64 executable" if target == "macos-arm64" else
                "Mach-O 64-bit x86_64 executable")
        dep = ("/usr/lib/libSystem.B.dylib (compatibility version 1.0.0, current version 1353.0.0)\n"
               "/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation "
               "(compatibility version 150.0.0, current version 2048.0.0)\n"
               "minos 11.0\n")
    else:
        desc = "PE32+ executable (console) x86-64, for MS Windows, 16 sections"
        dep = "DLL Name: KERNEL32.dll\nDLL Name: ucrtbase.dll\n"
    (folder / "DEPENDENCIES.txt").write_text(
        f"cwsq: {desc}\n{dep}dwsq: {desc}\n{dep}"
    )
    (folder / "TEST-RESULT.txt").write_text("PASS: RAW -> WSQ -> RAW; dimensions verified.\n")
    (folder / "SYMBOL-REVIEW.txt").write_text(
        f"Target: {target}\n"
        "cwsq: MITRE cropcoeff symbols: not present\n"
        "cwsq: runtime imports: system library\n"
        "dwsq: MITRE cropcoeff symbols: not present\n"
        "dwsq: runtime imports: system library\n"
        "PASS: static symbols, MITRE status, and runtime dependencies reviewed\n"
    )
    (folder / "build-rules.diff").write_text(
        "--- rules.mak.bak\n+++ rules.mak\n-CFLAGS := -O2\n+CFLAGS := -O2 -fcommon\n"
    )
    if suffix:
        (folder / pack.WINDOWS_REPORT).write_text(
            "PASS: PowerShell RAW -> WSQ -> RAW and NISTCOM checks.\n"
        )
    return folder


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "inputs"
        self.root.mkdir()
        for target in pack.TARGETS:
            make_target(self.root, target)
        self.output = Path(self.temp.name) / "candidates"

    def invoke(self, *extra):
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts/package_release.py"),
             "--input-root", str(self.root), "--output-dir", str(self.output),
             "--kit-version", "0.1.0", "--commit", COMMIT, *extra],
            text=True, capture_output=True,
        )

    def windows_candidate(self):
        self.output = Path(self.temp.name) / f"nbis-wsq-windows-x86_64-{COMMIT}-12345-1"
        result = self.invoke("--target", "windows-x86_64", "--run-id", "12345",
                             "--run-attempt", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = next(self.output.glob("*.zip"))
        return archive, self.output / "SHA256SUMS.txt"

    def rewrite_synthetic_zip(self, archive, changes):
        replacement = archive.with_name(archive.name + ".tmp")
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(replacement, "w") as output:
            for member in source.infolist():
                data = source.read(member)
                for suffix, transform in changes.items():
                    if member.filename.endswith(suffix):
                        data = transform(data)
                output.writestr(member, data)
        archive.write_bytes(replacement.read_bytes())
        replacement.unlink()

    def verify_windows_candidate(self):
        return validate_release_set.verify_artifact(
            self.output, "windows-x86_64", COMMIT, "0.1.0", ROOT / "notices", False)

    def test_four_archives_are_allowlisted_and_executable_modes_survive(self):
        (self.root / "source.zip").write_bytes(b"must not be packaged")
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        archives = sorted(p for p in self.output.iterdir() if p.suffix in (".gz", ".zip"))
        self.assertEqual(len(archives), 4)
        checksum_text = (self.output / "SHA256SUMS.txt").read_text()
        self.assertNotIn(b"\r", (self.output / "SHA256SUMS.txt").read_bytes())
        for archive in archives:
            self.assertIn(hashlib.sha256(archive.read_bytes()).hexdigest(), checksum_text)
            if archive.suffix == ".gz":
                with tarfile.open(archive, "r:gz") as tar:
                    members = tar.getmembers()
                    self.assertEqual(len(members), 11)
                    self.assertFalse(any("source.zip" in member.name for member in members))
                    self.assertEqual({m.mode for m in members if m.name.endswith(("/cwsq", "/dwsq"))}, {0o755})
            else:
                with zipfile.ZipFile(archive) as z:
                    self.assertEqual(len(z.namelist()), 12)
                    self.assertTrue(any(n.endswith("TEST-RESULT-POWERSHELL.txt") for n in z.namelist()))
        self.assertIn("0.1.0", archives[0].name)
        self.assertIn("5.0.0", archives[0].name)

    def test_realistic_platform_reports_keep_system_dependency_details(self):
        for target in pack.TARGETS:
            with self.subTest(target=target):
                raw = (self.root / target / "DEPENDENCIES.txt").read_text()
                normalized = pack.dependencies(raw, target)
                self.assertIn("cwsq:", normalized)
                self.assertIn("dwsq:", normalized)
                if target.startswith("linux-"):
                    self.assertIn("interpreter ld-linux-x86-64.so.2 (system dir lib64)", normalized)
                    self.assertIn("libc.so.6", normalized)
                    self.assertIn("libm.so.6", normalized)
                    self.assertIn("libc.so.6 => system:lib/x86_64-linux-gnu/libc.so.6", normalized)
                    self.assertIn("system:lib64/ld-linux-x86-64.so.2", normalized)
                    self.assertIn("GLIBC_2.17", normalized)
                    self.assertNotIn("/lib64/", normalized)
                elif target.startswith("macos-"):
                    self.assertIn("system:usr/lib/libSystem.B.dylib", normalized)
                    self.assertIn("system:System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation", normalized)
                    self.assertIn("current version 1353.0.0", normalized)
                    self.assertIn("11.0", normalized)
                    self.assertNotIn("/System/Library/", normalized)
                else:
                    self.assertIn("KERNEL32.dll", normalized)
                    self.assertIn("ucrtbase.dll", normalized)

    def test_alternate_system_elf_interpreter_is_accepted(self):
        raw = (self.root / "linux-x86_64" / "DEPENDENCIES.txt").read_text()
        raw = raw.replace("interpreter /lib64/ld-linux-x86-64.so.2",
                          "interpreter /lib/x86_64-linux-gnu/ld-linux-x86-64.so.2")
        normalized = pack.dependencies(raw, "linux-x86_64")
        self.assertIn("system dir lib/x86_64-linux-gnu", normalized)
        self.assertNotIn("/lib/x86_64-linux-gnu/ld-linux", normalized)

    def test_sensitive_binary_and_library_paths_fail_with_safe_specific_errors(self):
        cases = (
            ("linux-x86_64", "interpreter /lib64/ld-linux-x86-64.so.2",
             "interpreter /tmp/build/ld-linux-x86-64.so.2", "ELF interpreter allowlist check failed"),
            ("linux-x86_64", "libm.so.6 => /lib/x86_64-linux-gnu/libm.so.6",
             "libm.so.6 => /home/runner/work/libm.so.6", "System library path check failed"),
            ("linux-x86_64", "for GNU/Linux 3.2.0",
             "for GNU/Linux 3.2.0 /Users/alice/build", "Sensitive path check failed"),
            ("macos-arm64", "/usr/lib/libSystem.B.dylib",
             "/opt/homebrew/lib/libSystem.B.dylib", "System library path check failed"),
            ("macos-x86_64", "/usr/lib/libSystem.B.dylib",
             "@rpath/libSystem.B.dylib", "System library path check failed"),
            ("windows-x86_64", "for MS Windows",
             "for MS Windows C:\\Users\\alice\\build", "Sensitive path check failed"),
        )
        for target, old, new, message in cases:
            with self.subTest(target=target, replacement=new):
                raw = (self.root / target / "DEPENDENCIES.txt").read_text().replace(old, new, 1)
                with self.assertRaises(pack.PackageError) as context:
                    pack.dependencies(raw, target)
                self.assertIn(message, str(context.exception))
                self.assertNotIn(new, str(context.exception))

    def test_packaging_error_reports_check_without_sensitive_value(self):
        report = self.root / "linux-x86_64" / "DEPENDENCIES.txt"
        report.write_text(report.read_text().replace(
            "libm.so.6 => /lib/x86_64-linux-gnu/libm.so.6",
            "libm.so.6 => /home/runner/work/libm.so.6", 1))
        result = self.invoke("--target", "linux-x86_64")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("System library path check failed for cwsq", result.stderr)
        self.assertNotIn("/home/runner/work", result.stderr)
        self.assertFalse(self.output.exists())

    def test_rejects_commit_mismatch_without_partial_output(self):
        path = self.root / "macos-arm64" / "BUILD-INFO.txt"
        path.write_text(path.read_text().replace(COMMIT, "b" * 40))
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Git commit", result.stderr)
        self.assertFalse(self.output.exists())

    def test_rejects_sensitive_paths_and_wrong_binary_format(self):
        report = self.root / "linux-x86_64" / "TEST-RESULT.txt"
        report.write_text(report.read_text() + "/Users/example/private/build\n")
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertFalse(self.output.exists())
        report.write_text("PASS: RAW -> WSQ -> RAW\n")
        (self.root / "linux-x86_64" / "cwsq").write_bytes(fake_binary("macos-arm64"))
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertFalse(self.output.exists())

    def test_never_overwrites_existing_candidate_directory(self):
        self.output.mkdir()
        marker = self.output / "keep.txt"
        marker.write_text("keep")
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertEqual(marker.read_text(), "keep")

    def test_one_target_package_has_ci_provenance(self):
        result = self.invoke("--target", "macos-arm64", "--run-id", "12345", "--run-attempt", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        archives = list(self.output.glob("*.tar.gz"))
        self.assertEqual(len(archives), 1)
        with tarfile.open(archives[0], "r:gz") as tar:
            info = next(member for member in tar.getmembers() if member.name.endswith("/BUILD-INFO.txt"))
            text = tar.extractfile(info).read().decode()
            self.assertIn("Workflow run: 12345", text)
            self.assertIn("Run attempt: 2", text)

    def test_lf_and_crlf_archive_manifests_preserve_exact_archive_hash(self):
        archive, manifest = self.windows_candidate()
        self.assertNotIn(b"\r", manifest.read_bytes())
        self.verify_windows_candidate()
        manifest.write_bytes(manifest.read_bytes().replace(b"\n", b"\r\n"))
        self.verify_windows_candidate()
        manifest.write_bytes(("0" * 64 + f"  {archive.name}\r\n").encode("ascii"))
        with self.assertRaisesRegex(pack.PackageError, "Archive SHA-256 mismatch"):
            self.verify_windows_candidate()
        manifest.write_bytes(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\r".encode())
        with self.assertRaisesRegex(pack.PackageError, "Unsupported line endings"):
            self.verify_windows_candidate()

    def test_crlf_notices_match_only_when_other_bytes_are_identical(self):
        archive, manifest = self.windows_candidate()
        to_crlf = lambda data: data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        self.rewrite_synthetic_zip(archive, {
            "/NIST-NOTICE.txt": to_crlf,
            "/THIRD-PARTY-NOTICES.txt": to_crlf,
        })
        manifest.write_bytes(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\r\n".encode())
        self.verify_windows_candidate()
        self.rewrite_synthetic_zip(archive, {
            "/NIST-NOTICE.txt": lambda data: data.replace(b"NIST NBIS 5.0.0", b"NIST NBIS 5.0.1", 1),
        })
        manifest.write_bytes(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\r\n".encode())
        with self.assertRaisesRegex(pack.PackageError, "Notice differs from reviewed original"):
            self.verify_windows_candidate()

    def test_crlf_inner_manifest_and_wrong_binary_checksum(self):
        archive, manifest = self.windows_candidate()
        self.rewrite_synthetic_zip(archive, {
            "/SHA256SUMS": lambda data: data.replace(b"\n", b"\r\n"),
        })
        manifest.write_bytes(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n".encode())
        self.verify_windows_candidate()
        self.rewrite_synthetic_zip(archive, {
            "/SHA256SUMS": lambda data: b"0" * 64 + data[64:],
        })
        manifest.write_bytes(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n".encode())
        with self.assertRaisesRegex(pack.PackageError, "Binary SHA256SUMS mismatch"):
            self.verify_windows_candidate()

    def test_all_platforms_keep_distinct_build_and_compiler_targets(self):
        compiler_targets = {
            "linux-x86_64": "x86_64-linux-gnu",
            "macos-arm64": "arm64-apple-darwin24.0.0",
            "macos-x86_64": "x86_64-apple-darwin24.0.0",
            "windows-x86_64": "x86_64-w64-mingw32",
        }
        for target in pack.TARGETS:
            with self.subTest(target=target):
                raw = (self.root / target / "BUILD-INFO.txt").read_text()
                packaged = pack.build_info(raw, target, COMMIT, "0.1.0")
                self.assertIn(f"Build platform: {target}\n", packaged)
                self.assertIn(f"Compiler target: {compiler_targets[target]}\n", packaged)
                self.assertNotIn("\nTarget: ", packaged)

    def test_duplicate_and_ambiguous_build_metadata_are_rejected(self):
        target = "macos-x86_64"
        raw = (self.root / target / "BUILD-INFO.txt").read_text()
        for repeated in (f"Build platform: {target}", "Compiler target: x86_64-apple-darwin24.0.0"):
            with self.subTest(repeated=repeated):
                with self.assertRaisesRegex(pack.PackageError, "Duplicate BUILD-INFO field"):
                    pack.build_info(raw + repeated + "\n", target, COMMIT, "0.1.0")
        with self.assertRaisesRegex(pack.PackageError, "Ambiguous BUILD-INFO field: Target"):
            pack.build_info(raw + "Target: x86_64-apple-darwin24.0.0\n", target, COMMIT, "0.1.0")
        with self.assertRaisesRegex(pack.PackageError, "Compiler target architecture does not match"):
            pack.build_info(raw.replace("x86_64-apple-darwin24.0.0", "arm64-apple-darwin24.0.0"),
                            target, COMMIT, "0.1.0")
        packaged = pack.build_info(raw, target, COMMIT, "0.1.0")
        with self.assertRaisesRegex(pack.PackageError, "Duplicate BUILD-INFO key: Build platform"):
            validate_release_set.fields((packaged + f"Build platform: {target}\n").encode())

    def test_combines_four_separate_ci_runs_without_rebuilding(self):
        artifact_root = Path(self.temp.name) / "artifacts"
        artifact_root.mkdir()
        for index, target in enumerate(pack.TARGETS, 1):
            name = f"nbis-wsq-{target}-{COMMIT}-{100 + index}-1"
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts/package_release.py"),
                 "--input-root", str(self.root), "--output-dir", str(artifact_root / name),
                 "--kit-version", "0.1.0", "--commit", COMMIT, "--target", target,
                 "--run-id", str(100 + index), "--run-attempt", "1"],
                text=True, capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        command = [sys.executable, str(ROOT / "scripts/validate_release_set.py"),
                   "--artifacts-dir", str(artifact_root), "--kit-version", "0.1.0",
                   "--commit", COMMIT]
        sums_out = Path(self.temp.name) / "release-SHA256SUMS.txt"
        check = subprocess.run([*command, "--checksums-out", str(sums_out)], text=True, capture_output=True)
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertEqual(check.stdout.count("run 10"), 4)
        self.assertNotIn(b"\r", sums_out.read_bytes())
        first = next(artifact_root.glob("*linux-x86_64*/*.tar.gz"))
        first.write_bytes(first.read_bytes() + b"tampered")
        check = subprocess.run(command, text=True, capture_output=True)
        self.assertNotEqual(check.returncode, 0)
        self.assertIn("Archive SHA-256 mismatch", check.stderr)

    def test_combined_check_rejects_mixed_build_kit_versions(self):
        artifact_root = Path(self.temp.name) / "mixed"
        artifact_root.mkdir()
        for index, target in enumerate(pack.TARGETS, 1):
            version = "0.1.1" if target == "macos-arm64" else "0.1.0"
            name = f"nbis-wsq-{target}-{COMMIT}-{200 + index}-1"
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts/package_release.py"),
                 "--input-root", str(self.root), "--output-dir", str(artifact_root / name),
                 "--kit-version", version, "--commit", COMMIT, "--target", target,
                 "--run-id", str(200 + index), "--run-attempt", "1"],
                text=True, capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/validate_release_set.py"),
             "--artifacts-dir", str(artifact_root), "--kit-version", "0.1.0",
             "--commit", COMMIT], text=True, capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)

    def test_local_alternative_combines_without_ci_run_ids(self):
        artifact_root = Path(self.temp.name) / "local-artifacts"
        artifact_root.mkdir()
        for target in pack.TARGETS:
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts/package_release.py"),
                 "--input-root", str(self.root), "--output-dir", str(artifact_root / f"local-{target}"),
                 "--kit-version", "0.1.0", "--commit", COMMIT, "--target", target],
                text=True, capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        command = [sys.executable, str(ROOT / "scripts/validate_release_set.py"),
                   "--artifacts-dir", str(artifact_root), "--kit-version", "0.1.0",
                   "--commit", COMMIT]
        self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
        self.assertEqual(subprocess.run([*command, "--allow-local"], capture_output=True).returncode, 0)

    def test_binary_review_records_mitre_and_rejects_non_system_runtime(self):
        folder = self.root / "linux-x86_64"

        def inspected(*args):
            if "-t" in args:
                return "0000 g F .text wsq_encode_mem\n0001 g F .text wsq_cropcoeff_mem\n"
            return "NEEDED libc.so.6\nNEEDED libm.so.6\n"

        with patch.object(review_binary, "command", side_effect=inspected):
            report = review_binary.review(folder, "linux-x86_64")
        self.assertIn("MITRE cropcoeff symbols: wsq_cropcoeff_mem", report)
        self.assertIn("PASS: static symbols", report)

        def unsafe(*args):
            if "-t" in args:
                return "0000 g F .text wsq_encode_mem\n"
            return "NEEDED libvendor.so\n"

        with patch.object(review_binary, "command", side_effect=unsafe):
            with self.assertRaises(pack.PackageError):
                review_binary.review(folder, "linux-x86_64")


if __name__ == "__main__":
    unittest.main()
