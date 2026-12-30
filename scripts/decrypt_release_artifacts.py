#!/usr/bin/env python3
"""Verify and decrypt downloaded age artifacts into the release-artifacts layout."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

from encrypt_release_artifacts import ENCRYPTED_SUMS, MAX_PACKAGE, sha256_file
from package_release import PackageError, TARGETS, manifest_text

MAX_ENCRYPTED = 300 * 1024 * 1024
ARTIFACT = re.compile(
    r"nbis-wsq-encrypted-(linux-x86_64|macos-arm64|macos-x86_64|windows-x86_64)-"
    r"([0-9a-f]{40})-([1-9][0-9]*)-([1-9][0-9]*)"
)


def encrypted_input(folder: Path) -> tuple[str, str, Path]:
    match = ARTIFACT.fullmatch(folder.name)
    if not match or not folder.is_dir() or folder.is_symlink():
        raise PackageError("Invalid encrypted artifact directory")
    target, commit, run_id, attempt = match.groups()
    cipher = folder / f"{folder.name}.tar.gz.age"
    sums = folder / ENCRYPTED_SUMS
    if {entry.name for entry in folder.iterdir()} != {cipher.name, sums.name}:
        raise PackageError("Encrypted artifact must contain only ciphertext and checksum")
    if (not cipher.is_file() or cipher.is_symlink() or cipher.stat().st_size > MAX_ENCRYPTED or
            not sums.is_file() or sums.is_symlink() or sums.stat().st_size > 256):
        raise PackageError("Encrypted artifact files are unavailable or too large")
    if manifest_text(sums.read_bytes(), ENCRYPTED_SUMS) != f"{sha256_file(cipher)}  {cipher.name}\n":
        raise PackageError("Encrypted artifact SHA-256 mismatch")
    return target, f"nbis-wsq-{target}-{commit}-{run_id}-{attempt}", cipher


def safe_extract_bundle(bundle: Path, destination: Path, target: str) -> None:
    if target not in TARGETS:
        raise PackageError("Unsupported target in encrypted bundle")
    with tarfile.open(bundle, "r:gz") as archive:
        members = archive.getmembers()
        package = [m for m in members if re.fullmatch(
            rf"nbis-wsq-kit-v[0-9]+\.[0-9]+\.[0-9]+-nbis-5\.0\.0-{re.escape(target)}"
            rf"(?:\.zip|\.tar\.gz)", m.name)]
        expected_suffix = ".zip" if target.startswith("windows-") else ".tar.gz"
        if (len(members) != 2 or len(package) != 1 or
                not package[0].name.endswith(expected_suffix) or
                {member.name for member in members} != {package[0].name, "SHA256SUMS.txt"}):
            raise PackageError("Encrypted bundle has unexpected or unsafe paths")
        if any(not member.isfile() or member.size > MAX_PACKAGE for member in members):
            raise PackageError("Encrypted bundle has unsafe member type or size")
        destination.mkdir(exist_ok=False)
        for member in members:
            # Exact basenames above exclude traversal, absolute paths, links, and subdirectories.
            with archive.extractfile(member) as source, (destination / member.name).open("xb") as output:
                shutil.copyfileobj(source, output)
    archive_file = destination / package[0].name
    expected = f"{sha256_file(archive_file)}  {archive_file.name}\n"
    if manifest_text((destination / "SHA256SUMS.txt").read_bytes(), "SHA256SUMS.txt") != expected:
        raise PackageError("Decrypted distribution archive SHA-256 mismatch")


def decrypt_artifacts(input_root: Path, output_root: Path, identity: Path,
                      age_binary: Path = Path("age")) -> Path:
    if not identity.is_file():
        raise PackageError("age identity file is unavailable")
    if not input_root.is_dir() or input_root.is_symlink():
        raise PackageError("Encrypted artifact input directory is unavailable")
    if output_root.exists() or output_root.is_symlink():
        raise PackageError("Release artifact output already exists")
    folders = list(input_root.iterdir())
    if not folders or len(folders) > len(TARGETS):
        raise PackageError("Expected one to four encrypted artifact directories")
    output_root.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="nbis-decrypted-", dir=output_root.parent))
    targets = set()
    try:
        with tempfile.TemporaryDirectory(prefix="nbis-age-decrypt-") as temporary:
            for index, folder in enumerate(folders):
                target, name, cipher = encrypted_input(folder)
                if target in targets:
                    raise PackageError("Duplicate encrypted platform target")
                targets.add(target)
                bundle = Path(temporary) / f"bundle-{index}.tar.gz"
                result = subprocess.run([str(age_binary), "-d", "-i", str(identity),
                                         "-o", str(bundle), str(cipher)],
                                        capture_output=True, check=False)
                if result.returncode != 0 or not bundle.is_file():
                    raise PackageError("age decryption failed; check the identity or artifact")
                if bundle.stat().st_size > MAX_ENCRYPTED:
                    raise PackageError("Decrypted bundle exceeds the size limit")
                safe_extract_bundle(bundle, staging / name, target)
        os.rename(staging, output_root)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return output_root


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root", type=Path, required=True,
                        help="Directory containing extracted GitHub encrypted artifact directories")
    parser.add_argument("--output-dir", type=Path, required=True,
                        help="New release-artifacts directory for validate_release_set.py")
    parser.add_argument("--identity", type=Path, required=True,
                        help="Local age identity file; never copied or printed")
    parser.add_argument("--age", type=Path, default=Path("age"), help="Local age executable")
    args = parser.parse_args()
    try:
        output = decrypt_artifacts(args.input_root, args.output_dir, args.identity, args.age)
    except (PackageError, OSError, UnicodeError, ValueError, tarfile.TarError) as exc:
        parser.exit(1, f"Artifact decryption failed: {exc}\n")
    print(f"Decrypted {len(list(output.iterdir()))} artifact(s) into {output}")


if __name__ == "__main__":
    main()
