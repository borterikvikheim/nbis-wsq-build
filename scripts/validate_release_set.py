#!/usr/bin/env python3
"""Validate four independently produced CI packages without recompilation."""

import argparse
from pathlib import Path
import re
import tarfile
import zipfile

from package_release import (COMMON, PackageError, SOURCE_SHA256, TARGETS,
                             WINDOWS_REPORT, clean_text, manifest_text, read_file, sha256,
                             validate_binary, validate_compiler_target)

PACKAGE_FILES = {"README.txt", "NIST-NOTICE.txt", "THIRD-PARTY-NOTICES.txt", *COMMON}
MAX_MEMBER_SIZE = 20_000_000


def read_members(path: Path, target: str) -> dict[str, bytes]:
    prefix = path.name.removesuffix(".zip") if target.startswith("windows-") else path.name.removesuffix(".tar.gz")
    expected = PACKAGE_FILES | ({WINDOWS_REPORT} if target.startswith("windows-") else set())
    expected |= {"cwsq.exe", "dwsq.exe"} if target.startswith("windows-") else {"cwsq", "dwsq"}
    paths = {f"{prefix}/{name}" for name in expected}
    result = {}
    if target.startswith("windows-"):
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) != len(paths) or {info.filename for info in infos} != paths:
                raise PackageError(f"Wrong ZIP members: {path.name}")
            for info in infos:
                if info.is_dir() or info.file_size > MAX_MEMBER_SIZE:
                    raise PackageError(f"Unexpected ZIP member type or size: {info.filename}")
                result[info.filename.removeprefix(f"{prefix}/")] = archive.read(info)
    else:
        with tarfile.open(path, "r:gz") as archive:
            infos = archive.getmembers()
            if len(infos) != len(paths) or {info.name for info in infos} != paths:
                raise PackageError(f"Wrong tar members: {path.name}")
            for info in infos:
                name = info.name.removeprefix(f"{prefix}/")
                mode = 0o755 if name in ("cwsq", "dwsq") else 0o644
                if not info.isfile() or info.mode != mode or info.size > MAX_MEMBER_SIZE:
                    raise PackageError(f"Unexpected tar member type, mode, or size: {info.name}")
                result[name] = archive.extractfile(info).read()
    return result


def fields(data: bytes) -> dict[str, str]:
    text = clean_text(data.decode("utf-8"), "BUILD-INFO.txt")
    output = {}
    for line in text.splitlines():
        if ": " in line:
            key, value = line.split(": ", 1)
            if key in output:
                raise PackageError(f"Duplicate BUILD-INFO key: {key}")
            output[key] = value
    return output


def verify_artifact(folder: Path, target: str, commit: str, kit_version: str,
                    notices: Path, allow_local: bool) -> str:
    if not folder.is_dir() or folder.is_symlink():
        raise PackageError(f"Invalid artifact directory: {folder}")
    if folder.name == f"local-{target}" and allow_local:
        run_id = run_attempt = "local"
    else:
        match = re.fullmatch(rf"nbis-wsq-{re.escape(target)}-{commit}-([1-9][0-9]*)-([1-9][0-9]*)", folder.name)
        if not match:
            raise PackageError(f"Artifact identity does not match target and commit: {folder.name}")
        run_id, run_attempt = match.groups()
    extension = ".zip" if target.startswith("windows-") else ".tar.gz"
    archive_name = f"nbis-wsq-kit-v{kit_version}-nbis-5.0.0-{target}{extension}"
    archive = folder / archive_name
    if {p.name for p in folder.iterdir()} != {archive_name, "SHA256SUMS.txt"}:
        raise PackageError(f"Artifact must contain only the package and SHA256SUMS.txt: {folder}")
    payload = read_file(archive)
    checksum = manifest_text(read_file(folder / "SHA256SUMS.txt"), "SHA256SUMS.txt")
    if checksum != f"{sha256(payload)}  {archive_name}\n":
        raise PackageError(f"Archive SHA-256 mismatch: {archive_name}")
    package = read_members(archive, target)
    info = fields(package["BUILD-INFO.txt"])
    expected_info = {"NBIS version": "5.0.0", "Build kit version": kit_version,
                     "Source SHA-256": SOURCE_SHA256, "Git commit": commit,
                     "Workflow run": run_id, "Run attempt": run_attempt,
                     "Build platform": target}
    for key, value in expected_info.items():
        if info.get(key) != value:
            raise PackageError(f"Incorrect {key} in {archive_name}")
    for key in ("Architecture", "Build UTC", "Compiler", "Make", "Compiler target"):
        if not info.get(key):
            raise PackageError(f"Missing {key} in {archive_name}")
    validate_compiler_target(info["Compiler target"], target)
    suffix = ".exe" if target.startswith("windows-") else ""
    binaries = (f"cwsq{suffix}", f"dwsq{suffix}")
    sums = manifest_text(package["SHA256SUMS"], "SHA256SUMS").splitlines()
    expected_sums = [f"{sha256(package[name])}  {name}" for name in binaries]
    if sums != expected_sums:
        raise PackageError(f"Binary SHA256SUMS mismatch: {archive_name}")
    for name in binaries:
        validate_binary(package[name], target, name)
    for name in ("NIST-NOTICE.txt", "THIRD-PARTY-NOTICES.txt"):
        if package[name].replace(b"\r\n", b"\n") != read_file(notices / name).replace(b"\r\n", b"\n"):
            raise PackageError(f"Notice differs from reviewed original: {archive_name}/{name}")
    if "PASS: RAW -> WSQ -> RAW" not in package["TEST-RESULT.txt"].decode("utf-8"):
        raise PackageError(f"Missing WSQ smoke test: {archive_name}")
    if target.startswith("windows-") and "PASS: PowerShell RAW -> WSQ -> RAW" not in package[WINDOWS_REPORT].decode("utf-8"):
        raise PackageError(f"Missing PowerShell test: {archive_name}")
    review = clean_text(package["SYMBOL-REVIEW.txt"].decode("utf-8"), "SYMBOL-REVIEW.txt")
    if (f"Target: {target}" not in review or
            "PASS: static symbols, MITRE status, and runtime dependencies reviewed" not in review):
        raise PackageError(f"Missing binary inspection pass: {archive_name}")
    for tool in ("cwsq", "dwsq"):
        if f"{tool}: MITRE cropcoeff symbols:" not in review or f"{tool}: runtime imports:" not in review:
            raise PackageError(f"Incomplete binary inspection: {archive_name}")
    if ("-fcommon" not in package["build-rules.diff"].decode("utf-8") or
            f"Target: {target}" not in package["README.txt"].decode("utf-8")):
        raise PackageError(f"Incomplete build documentation: {archive_name}")
    for name in ("TEST-RESULT.txt", "SYMBOL-REVIEW.txt", "DEPENDENCIES.txt", "build-rules.diff", "README.txt"):
        clean_text(package[name].decode("utf-8"), name)
    return f"{target}: {sha256(payload)}  run {run_id} attempt {run_attempt}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts-dir", required=True, type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--kit-version", required=True)
    parser.add_argument("--allow-local", action="store_true", help="Accept local-<target> directories for the local alternative")
    parser.add_argument("--manifest-out", type=Path, help="New path for the validated release manifest")
    parser.add_argument("--checksums-out", type=Path, help="New path for combined archive SHA256SUMS")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", args.commit):
        parser.error("--commit must be a full lowercase Git SHA")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.kit_version):
        parser.error("--kit-version must be MAJOR.MINOR.PATCH")
    if args.manifest_out and args.manifest_out.exists():
        parser.error("--manifest-out must not already exist")
    if args.checksums_out and args.checksums_out.exists():
        parser.error("--checksums-out must not already exist")
    root = args.artifacts_dir
    if not root.is_dir():
        parser.error("--artifacts-dir must be a directory")
    directories = [p for p in root.iterdir() if p.is_dir()]
    if len(directories) != 4 or len(list(root.iterdir())) != 4:
        parser.error("Exactly four platform artifact directories are required")
    notices = Path(__file__).resolve().parent.parent / "notices"
    report = [f"NBIS version: 5.0.0", f"Build kit version: {args.kit_version}",
              f"Git commit: {args.commit}"]
    combined_sums = []
    for target in TARGETS:
        matches = [p for p in directories if p.name == f"local-{target}" or
                   p.name.startswith(f"nbis-wsq-{target}-")]
        if len(matches) != 1:
            parser.error(f"Expected one artifact for {target}")
        report.append(verify_artifact(matches[0], target, args.commit, args.kit_version,
                                      notices, args.allow_local))
        extension = ".zip" if target.startswith("windows-") else ".tar.gz"
        filename = f"nbis-wsq-kit-v{args.kit_version}-nbis-5.0.0-{target}{extension}"
        combined_sums.append(f"{sha256(read_file(matches[0] / filename))}  {filename}\n")
    result = "\n".join(report) + "\n"
    if args.manifest_out:
        with args.manifest_out.open("w", encoding="utf-8", errors="strict", newline="\n") as report_file:
            report_file.write(result)
    if args.checksums_out:
        with args.checksums_out.open("w", encoding="ascii", newline="\n") as checksums_file:
            checksums_file.write("".join(combined_sums))
    print(result, end="")


if __name__ == "__main__":
    try:
        main()
    except (PackageError, OSError, UnicodeError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
        raise SystemExit(f"Release set validation failed: {exc}") from exc
