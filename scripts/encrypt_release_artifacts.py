#!/usr/bin/env python3
"""Encrypt one validated CI package and its checksum for optional artifact upload."""

import argparse
import gzip
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
from typing import Optional
import urllib.request
import zipfile

from package_release import PackageError, TARGETS, manifest_text

AGE_VERSION = "1.3.2"
# SHA-256 digests shown on the official age v1.3.2 GitHub release assets page.
AGE_RELEASES = {
    "linux-x86_64": ("linux-amd64.tar.gz", "cbe24006683f8eb669266162894b9a522a1af52f2665fbc63a4bb032ed26ac10"),
    "macos-arm64": ("darwin-arm64.tar.gz", "e2020b073c44f692685a24d6abc378817eb81ffaaf49fd0531ef8565f767f2f5"),
    "macos-x86_64": ("darwin-amd64.tar.gz", "1d1e4bc66e1427edad7739ae7616157de0e79db8b6d2a1497d7d9925fb06a539"),
    "windows-x86_64": ("windows-amd64.zip", "f48d8f8f9ebe903ab5027ed067652f2cc1db94bc206976430133b905dcd8e8c7"),
}
MAX_DOWNLOAD = 64 * 1024 * 1024
MAX_PACKAGE = 256 * 1024 * 1024
ENCRYPTED_SUMS = "SHA256SUMS.age.txt"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def artifact_name(target: str, commit: str, run_id: str, attempt: str) -> str:
    if target not in TARGETS or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise PackageError("Invalid encrypted artifact target or commit")
    if not all(re.fullmatch(r"[1-9][0-9]*", value) for value in (run_id, attempt)):
        raise PackageError("Invalid encrypted artifact run identity")
    return f"nbis-wsq-encrypted-{target}-{commit}-{run_id}-{attempt}"


def validate_recipient(recipient: str) -> str:
    # Only native age recipients are accepted; age itself checks the Bech32 checksum.
    if not re.fullmatch(r"age1[a-z0-9]{50,2500}", recipient):
        raise PackageError("Missing or invalid NBIS_AGE_RECIPIENT")
    return recipient


def validated_inputs(folder: Path, target: str, kit_version: str) -> tuple[Path, Path]:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", kit_version):
        raise PackageError("Invalid build kit version")
    if not folder.is_dir() or folder.is_symlink():
        raise PackageError("Validated package directory is unavailable")
    extension = ".zip" if target.startswith("windows-") else ".tar.gz"
    archive = folder / f"nbis-wsq-kit-v{kit_version}-nbis-5.0.0-{target}{extension}"
    sums = folder / "SHA256SUMS.txt"
    if {entry.name for entry in folder.iterdir()} != {archive.name, sums.name}:
        raise PackageError("Validated package directory contains unexpected files")
    if (not archive.is_file() or archive.is_symlink() or archive.stat().st_size > MAX_PACKAGE or
            not sums.is_file() or sums.is_symlink()):
        raise PackageError("Validated package files are unavailable or too large")
    expected = f"{sha256_file(archive)}  {archive.name}\n"
    if manifest_text(sums.read_bytes(), "SHA256SUMS.txt") != expected:
        raise PackageError("Validated package SHA-256 mismatch")
    return archive, sums


def download_age(target: str, destination: Path) -> Path:
    suffix, expected = AGE_RELEASES[target]
    filename = f"age-v{AGE_VERSION}-{suffix}"
    url = f"https://github.com/FiloSottile/age/releases/download/v{AGE_VERSION}/{filename}"
    downloaded = destination / filename
    digest = hashlib.sha256()
    total = 0
    with urllib.request.urlopen(url, timeout=90) as response, downloaded.open("xb") as output:
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > MAX_DOWNLOAD:
                raise PackageError("Official age archive exceeds the size limit")
            digest.update(chunk)
            output.write(chunk)
    if digest.hexdigest() != expected:
        raise PackageError("Official age archive SHA-256 mismatch")
    executable = "age.exe" if target.startswith("windows-") else "age"
    binary = destination / executable
    if filename.endswith(".zip"):
        with zipfile.ZipFile(downloaded) as archive:
            members = [info for info in archive.infolist()
                       if Path(info.filename).name == executable and not info.is_dir()]
            if len(members) != 1 or members[0].file_size > 32 * 1024 * 1024:
                raise PackageError("Official age archive lacks one executable")
            with archive.open(members[0]) as source, binary.open("xb") as output:
                shutil.copyfileobj(source, output)
    else:
        with tarfile.open(downloaded, "r:gz") as archive:
            members = [member for member in archive.getmembers()
                       if Path(member.name).name == executable and member.isfile()]
            if len(members) != 1 or members[0].size > 32 * 1024 * 1024:
                raise PackageError("Official age archive lacks one executable")
            with archive.extractfile(members[0]) as source, binary.open("xb") as output:
                shutil.copyfileobj(source, output)
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    version = subprocess.run([str(binary), "--version"], text=True, capture_output=True, check=False)
    if version.returncode != 0 or version.stdout.strip() != f"v{AGE_VERSION}":
        raise PackageError("Official age executable version check failed")
    return binary


def write_bundle(path: Path, files: tuple[Path, Path]) -> None:
    with path.open("xb") as output, gzip.GzipFile(fileobj=output, mode="wb", filename="", mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w") as archive:
            for source in files:
                member = tarfile.TarInfo(source.name)
                member.size = source.stat().st_size
                member.mode = 0o644
                member.mtime = 0
                with source.open("rb") as data:
                    archive.addfile(member, data)


def encrypt_candidate(input_dir: Path, output_dir: Path, target: str, kit_version: str,
                      commit: str, run_id: str, attempt: str, recipient: str,
                      age_binary: Optional[Path] = None) -> Path:
    recipient = validate_recipient(recipient)
    name = artifact_name(target, commit, run_id, attempt)
    archive, sums = validated_inputs(input_dir, target, kit_version)
    if output_dir.exists() or output_dir.is_symlink():
        raise PackageError("Encrypted artifact output already exists")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="nbis-encrypted-", dir=output_dir.parent))
    try:
        with tempfile.TemporaryDirectory(prefix="nbis-age-") as temporary:
            work = Path(temporary)
            age = age_binary if age_binary is not None else download_age(target, work)
            bundle = work / "release-bundle.tar.gz"
            write_bundle(bundle, (archive, sums))
            cipher = staging / f"{name}.tar.gz.age"
            result = subprocess.run([str(age), "-r", recipient, "-o", str(cipher), str(bundle)],
                                    capture_output=True, check=False)
            if result.returncode != 0 or not cipher.is_file():
                raise PackageError("age encryption failed; no artifact was prepared")
            with cipher.open("rb") as encrypted:
                header = encrypted.read(24)
            if not header.startswith(b"age-encryption.org/v1\n"):
                raise PackageError("age output format check failed")
            with (staging / ENCRYPTED_SUMS).open("w", encoding="ascii", newline="\n") as manifest:
                manifest.write(f"{sha256_file(cipher)}  {cipher.name}\n")
        os.rename(staging, output_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return output_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--target", choices=TARGETS, required=True)
    parser.add_argument("--kit-version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True)
    args = parser.parse_args()
    try:
        output = encrypt_candidate(args.input_dir, args.output_dir, args.target, args.kit_version,
                                   args.commit, args.run_id, args.run_attempt,
                                   os.environ.get("NBIS_AGE_RECIPIENT", ""))
    except (PackageError, OSError, ValueError, zipfile.BadZipFile, tarfile.TarError) as exc:
        parser.exit(1, f"Encrypted artifact preparation failed: {exc}\n")
    print(f"Encrypted artifact ready: {output.name}")


if __name__ == "__main__":
    main()
