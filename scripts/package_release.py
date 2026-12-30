#!/usr/bin/env python3
"""Create unpublished NBIS WSQ release candidates from verified build outputs."""

import argparse
import gzip
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import struct
import tarfile
import tempfile
import zipfile

SOURCE_SHA256 = "0adf8ab0f6b0e4208de50ca00ba21d3d77112ecd66288757ddfed21f6bee92c3"
TARGETS = ("linux-x86_64", "macos-arm64", "macos-x86_64", "windows-x86_64")
COMMON = ("SHA256SUMS", "BUILD-INFO.txt", "DEPENDENCIES.txt", "TEST-RESULT.txt",
          "SYMBOL-REVIEW.txt", "build-rules.diff")
WINDOWS_REPORT = "TEST-RESULT-POWERSHELL.txt"
SENSITIVE_PATH = re.compile(
    r"(?i)(?:(?<![a-z])[a-z]:[\\/]|(?<![:/\w])/(?:[a-z0-9._~-]+/)+[a-z0-9._~-]+|"
    r"/(?:Users|home|tmp|private|var|opt|srv|runner|workspace|github|msys64)/|"
    r"[\\/]Users[\\/])"
)
SENSITIVE_CREDENTIAL = re.compile(r"(?i)(?:password|secret|token|api[_-]?key)\s*[:=]")
LINUX_LIBRARY_ROOTS = ("/lib/", "/lib64/", "/usr/lib/", "/usr/lib64/")
MACOS_LIBRARY_ROOTS = ("/usr/lib/", "/System/Library/")


class PackageError(ValueError):
    pass


def read_file(path: Path) -> bytes:
    if not path.is_file() or path.is_symlink():
        raise PackageError(f"Missing regular file or symlink: {path}")
    return path.read_bytes()


def read_text(path: Path) -> str:
    return read_file(path).decode("utf-8")


def manifest_text(data: bytes, label: str) -> str:
    """Accept LF or CRLF manifests without changing any hashed payload bytes."""
    text = data.decode("ascii").replace("\r\n", "\n")
    if "\r" in text:
        raise PackageError(f"Unsupported line endings in {label}")
    return text


def clean_text(text: str, label: str) -> str:
    if "\x00" in text:
        raise PackageError(f"NUL-byte check failed in {label}")
    if SENSITIVE_PATH.search(text):
        raise PackageError(f"Sensitive path check failed in {label}")
    if SENSITIVE_CREDENTIAL.search(text):
        raise PackageError(f"Credential marker check failed in {label}")
    if len(text.encode("utf-8")) > 128_000:
        raise PackageError(f"Unexpectedly large text file: {label}")
    return text


def normalize_description(desc: str, target: str, tool: str) -> str:
    if target.startswith("linux-"):
        match = re.search(r"\binterpreter\s+(\S+)", desc)
        if match:
            interpreter = match.group(1).rstrip(",")
            try:
                location = system_library_path(interpreter, LINUX_LIBRARY_ROOTS, tool)
            except PackageError:
                raise PackageError(f"ELF interpreter allowlist check failed for {tool}")
            if location.rsplit("/", 1)[-1] != "ld-linux-x86-64.so.2":
                raise PackageError(f"ELF interpreter allowlist check failed for {tool}")
            directory = location.rsplit("/", 1)[0]
            desc = desc.replace(f"interpreter {interpreter}",
                                f"interpreter ld-linux-x86-64.so.2 (system dir {directory})", 1)
    return clean_text(desc, f"{tool} binary description")


def system_library_path(path: str, roots: tuple[str, ...], label: str) -> str:
    if (not path.startswith(roots) or
            any(part in ("", ".", "..") for part in path[1:].split("/")) or
            re.search(r"[^A-Za-z0-9_./+\-]", path)):
        raise PackageError(f"System library path check failed for {label}")
    name = path.rsplit("/", 1)[-1]
    if not re.fullmatch(r"[A-Za-z0-9_.+\-]+", name):
        raise PackageError(f"System library name check failed for {label}")
    return path.lstrip("/")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_binary(data: bytes, target: str, name: str) -> None:
    embedded_path = re.search(
        rb"(?i)(?:/Users/|/home/|/tmp/|/private/var/|[A-Z]:[\\/](?:Users|a)[\\/])",
        data,
    )
    if embedded_path:
        raise PackageError(f"Embedded local build path in {target}/{name}")
    if target.startswith("linux-"):
        valid = (len(data) >= 20 and data[:6] == b"\x7fELF\x02\x01"
                 and struct.unpack_from("<H", data, 18)[0] == 62)
    elif target.startswith("macos-"):
        cpu = 0x0100000C if target == "macos-arm64" else 0x01000007
        valid = (len(data) >= 8 and data[:4] == b"\xcf\xfa\xed\xfe"
                 and struct.unpack_from("<I", data, 4)[0] == cpu)
    else:
        valid = False
        if len(data) >= 64 and data[:2] == b"MZ":
            pe_at = struct.unpack_from("<I", data, 0x3C)[0]
            valid = (pe_at + 26 <= len(data) and data[pe_at:pe_at + 4] == b"PE\0\0"
                     and struct.unpack_from("<H", data, pe_at + 4)[0] == 0x8664
                     and struct.unpack_from("<H", data, pe_at + 24)[0] == 0x20B)
    if not valid:
        raise PackageError(f"Wrong binary format or architecture: {target}/{name}")


def validate_compiler_target(value: str, target: str) -> str:
    value = clean_text(value, "Compiler target")
    expected_arch = ("arm64", "aarch64") if target == "macos-arm64" else ("x86_64",)
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+\-]*", value) or
            not any(value.startswith(f"{arch}-") for arch in expected_arch)):
        raise PackageError(f"Compiler target architecture does not match {target}")
    if target.startswith("macos-") and "-apple-" not in value:
        raise PackageError(f"Compiler target platform does not match {target}")
    if target.startswith("linux-") and "linux" not in value:
        raise PackageError(f"Compiler target platform does not match {target}")
    if target.startswith("windows-") and value != "x86_64-w64-mingw32":
        raise PackageError(f"Compiler target platform does not match {target}")
    return value


def build_info(raw: str, target: str, commit: str, kit_version: str,
               run_id: str = "local", run_attempt: str = "local") -> str:
    fields = {}
    for line in raw.splitlines():
        if ": " in line:
            key, value = line.split(": ", 1)
            if key == "Target":
                raise PackageError("Ambiguous BUILD-INFO field: Target")
            if key in ("NBIS version", "Source SHA-256", "Build platform",
                       "Compiler target", "UTC", "Git commit"):
                if key in fields:
                    raise PackageError(f"Duplicate BUILD-INFO field: {key}")
                fields[key] = value.strip()
    expected = {"NBIS version": "5.0.0", "Source SHA-256": SOURCE_SHA256,
                "Build platform": target, "Git commit": commit}
    for key, value in expected.items():
        if fields.get(key) != value:
            raise PackageError(f"BUILD-INFO {key} must equal {value}")
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", fields.get("UTC", "")):
        raise PackageError("BUILD-INFO lacks a UTC build timestamp")
    compiler_target = validate_compiler_target(fields.get("Compiler target", ""), target)
    compiler = next((line.strip() for line in raw.splitlines()
                     if re.search(r"(?:gcc(?:\.exe)?|clang)\s*(?:\(|version)", line, re.I)), None)
    if not compiler:
        raise PackageError("BUILD-INFO lacks a compiler version")
    compiler = clean_text(compiler, "compiler version")
    make = next((line.strip() for line in raw.splitlines() if line.startswith("GNU Make ")), None)
    if not make:
        raise PackageError("BUILD-INFO lacks a Make version")
    make = clean_text(make, "Make version")
    return (f"NBIS version: 5.0.0\nBuild kit version: {kit_version}\n"
            f"Source SHA-256: {SOURCE_SHA256}\nGit commit: {commit}\n"
            f"Workflow run: {run_id}\nRun attempt: {run_attempt}\n"
            f"Build platform: {target}\nArchitecture: {target.rsplit('-', 1)[-1]}\n"
            f"Compiler target: {compiler_target}\n"
            f"Build UTC: {fields['UTC']}\nCompiler: {compiler}\nMake: {make}\n")


def dependencies(raw: str, target: str) -> str:
    description = {}
    names = set()
    system_locations = set()
    versions = set()
    minimums = set()
    current_tool = "dependency report"
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith(("cwsq: ", "dwsq: ")):
            tool, desc = stripped.split(": ", 1)
            current_tool = tool
            description[tool] = normalize_description(desc, target, tool)
        elif target.startswith("linux-"):
            if "not found" in stripped:
                raise PackageError("Unresolved Linux dependency")
            match = re.match(r"([A-Za-z0-9_.+\-]+)\s+=>\s+(\S+)", stripped)
            if match:
                location = system_library_path(match.group(2), LINUX_LIBRARY_ROOTS, current_tool)
                names.add(match.group(1))
                system_locations.add(f"{match.group(1)} => system:{location}")
                remainder = stripped[match.end():]
                if SENSITIVE_PATH.search(remainder):
                    raise PackageError(f"Linux dependency path check failed for {current_tool}")
            elif stripped.startswith("/") and "(" in stripped:
                location = system_library_path(stripped.split()[0], LINUX_LIBRARY_ROOTS, current_tool)
                names.add(location.rsplit("/", 1)[-1])
                system_locations.add(f"system:{location}")
                if SENSITIVE_PATH.search(stripped[len(stripped.split()[0]):]):
                    raise PackageError(f"Linux dependency path check failed for {current_tool}")
            elif stripped.startswith("linux-vdso"):
                names.add(stripped.split()[0])
            elif SENSITIVE_PATH.search(stripped):
                raise PackageError(f"Linux dependency path check failed for {current_tool}")
            versions.update(re.findall(r"\bGLIBC_[0-9.]+\b", stripped))
        elif target.startswith("macos-"):
            if stripped.endswith(":"):
                continue  # otool's executable heading can contain a local build path.
            if stripped.startswith(("/", "@")):
                if "(" not in stripped or not stripped.endswith(")"):
                    raise PackageError(f"macOS library record check failed for {current_tool}")
                path, metadata = stripped.split("(", 1)
                name = system_library_path(path.strip(), MACOS_LIBRARY_ROOTS, current_tool)
                metadata = clean_text(metadata[:-1], f"{current_tool} macOS library metadata")
                names.add(f"system:{name} ({metadata})")
                continue
            match = re.match(r"(?:minos|version)\s+([0-9.]+)$", stripped)
            if match:
                minimums.add(match.group(1))
            elif SENSITIVE_PATH.search(stripped):
                raise PackageError(f"macOS dependency path check failed for {current_tool}")
        else:
            match = re.search(r"DLL Name:\s*([A-Za-z0-9_.+\-]+)", stripped, re.I)
            if match:
                names.add(match.group(1))
    if set(description) != {"cwsq", "dwsq"} or not names:
        raise PackageError(f"Incomplete DEPENDENCIES.txt for {target}")
    for desc in description.values():
        fmt = ("ELF 64-bit", "x86-64") if target.startswith("linux-") else (
            ("Mach-O", "arm64" if target == "macos-arm64" else "x86_64")
            if target.startswith("macos-") else ("PE32+", "x86-64"))
        if not all(token in desc for token in fmt):
            raise PackageError(f"Wrong binary format in DEPENDENCIES.txt for {target}")
    if target == "windows-x86_64" and any(
        n.lower() in ("msys-2.0.dll", "cygwin1.dll") for n in names
    ):
        raise PackageError("MSYS/Cygwin runtime dependency")
    lines = [f"Target: {target}", "Binary formats:"]
    lines += [f"  {tool}: {description[tool]}" for tool in ("cwsq", "dwsq")]
    lines += ["Runtime dependencies (system libraries; not bundled):"]
    lines += [f"  {name}" for name in sorted(names)]
    if system_locations:
        lines += ["Resolved Linux system library locations:"]
        lines += [f"  {location}" for location in sorted(system_locations)]
    if versions:
        lines += ["Required GLIBC symbol versions:"] + [f"  {v}" for v in sorted(versions)]
    if minimums:
        lines += ["Reported macOS minimum versions:"] + [f"  {v}" for v in sorted(minimums)]
    return clean_text("\n".join(lines) + "\n", "normalized dependencies")


def package_readme(target: str, kit_version: str, commit: str) -> str:
    platform = {
        "linux-x86_64": "Linux x86-64 with compatible glibc; inspect DEPENDENCIES.txt for required GLIBC versions.",
        "macos-arm64": "macOS on Apple Silicon; inspect DEPENDENCIES.txt for minimum macOS version and linked libraries.",
        "macos-x86_64": "macOS on Intel x86-64; inspect DEPENDENCIES.txt for minimum macOS version and linked libraries.",
        "windows-x86_64": "Windows x86-64; inspect DEPENDENCIES.txt for required DLLs. Test without MSYS2 in PATH.",
    }[target]
    ext = ".exe" if target.startswith("windows-") else ""
    return (f"NBIS WSQ tools: cwsq and dwsq\nNBIS version: 5.0.0\nBuild kit version: {kit_version}\n"
            f"Build commit: {commit}\nTarget: {target}\n\nRequirements: {platform}\n\n"
            f"Encode 8-bit grayscale RAW: cwsq{ext} 0.75 wsq image.raw -raw_in WIDTH,HEIGHT,8,PPI\n"
            f"Decode WSQ: dwsq{ext} decoded image.wsq -raw_out\n"
            "Consult the upstream NBIS documentation for all options and data requirements.\n"
            "Verify cwsq and dwsq against SHA256SUMS before use.\n"
            "Read NIST-NOTICE.txt and THIRD-PARTY-NOTICES.txt.\n"
            "The MIT license for the build kit does not apply to these NBIS binaries.\n")


def assemble(root: Path, target: str, commit: str, kit_version: str, notices: Path,
             run_id: str = "local", run_attempt: str = "local") -> dict:
    folder = root / target
    if not folder.is_dir() or folder.is_symlink():
        raise PackageError(f"Missing target directory: {folder}")
    suffix = ".exe" if target.startswith("windows-") else ""
    binaries = (f"cwsq{suffix}", f"dwsq{suffix}")
    required = (*binaries, *COMMON) + ((WINDOWS_REPORT,) if suffix else ())
    data = {name: read_file(folder / name) for name in required}
    for name in binaries:
        validate_binary(data[name], target, name)
    sums = manifest_text(read_file(folder / "SHA256SUMS"), "SHA256SUMS")
    listed = {}
    for line in sums.splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?([^\s/\\]+)", line)
        if not match or match.group(2) in listed:
            raise PackageError(f"Invalid SHA256SUMS line for {target}")
        listed[match.group(2)] = match.group(1).lower()
    if set(listed) != set(binaries):
        raise PackageError(f"SHA256SUMS must list exactly both binaries for {target}")
    for name in binaries:
        if sha256(data[name]) != listed[name]:
            raise PackageError(f"Binary SHA-256 mismatch: {target}/{name}")
    info = build_info(data["BUILD-INFO.txt"].decode("utf-8"), target, commit, kit_version,
                      run_id, run_attempt)
    deps = dependencies(data["DEPENDENCIES.txt"].decode("utf-8"), target)
    test = clean_text(data["TEST-RESULT.txt"].decode("utf-8"), "TEST-RESULT.txt")
    if "PASS: RAW -> WSQ -> RAW" not in test:
        raise PackageError(f"Missing WSQ smoke-test pass marker: {target}")
    symbols = clean_text(data["SYMBOL-REVIEW.txt"].decode("utf-8"), "SYMBOL-REVIEW.txt")
    if (f"Target: {target}" not in symbols or
            "PASS: static symbols, MITRE status, and runtime dependencies reviewed" not in symbols):
        raise PackageError(f"Missing binary review pass marker: {target}")
    rules = clean_text(data["build-rules.diff"].decode("utf-8"), "build-rules.diff")
    if "-fcommon" not in rules or "-O2" not in rules:
        raise PackageError(f"Missing expected generated-rules change: {target}")
    if suffix:
        ps = clean_text(data[WINDOWS_REPORT].decode("utf-8"), WINDOWS_REPORT)
        if "PASS: PowerShell RAW -> WSQ -> RAW" not in ps:
            raise PackageError("Missing ordinary PowerShell test pass marker")
    else:
        ps = None
    result = {name: data[name] for name in binaries}
    result["SHA256SUMS"] = "".join(f"{listed[name]}  {name}\n" for name in binaries).encode()
    result["BUILD-INFO.txt"] = info.encode()
    result["DEPENDENCIES.txt"] = deps.encode()
    result["TEST-RESULT.txt"] = test.encode()
    result["SYMBOL-REVIEW.txt"] = symbols.encode()
    result["build-rules.diff"] = rules.encode()
    if ps is not None:
        result[WINDOWS_REPORT] = ps.encode()
    for name in ("NIST-NOTICE.txt", "THIRD-PARTY-NOTICES.txt"):
        notice = clean_text(read_text(notices / name), name)
        result[name] = notice.encode()
    result["README.txt"] = package_readme(target, kit_version, commit).encode()
    return result


def write_archive(path: Path, target: str, files: dict) -> None:
    prefix = path.name.removesuffix(".zip") if target.startswith("windows-") else path.name.removesuffix(".tar.gz")
    if target.startswith("windows-"):
        with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name, data in sorted(files.items()):
                entry = zipfile.ZipInfo(f"{prefix}/{name}", date_time=(2026, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_DEFLATED
                entry.external_attr = (0o100644 << 16)
                archive.writestr(entry, data)
    else:
        with path.open("xb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w") as archive:
                for name, data in sorted(files.items()):
                    entry = tarfile.TarInfo(f"{prefix}/{name}")
                    entry.size = len(data)
                    entry.mode = 0o755 if name in ("cwsq", "dwsq") else 0o644
                    entry.mtime = 0
                    archive.addfile(entry, io.BytesIO(data))


def verify_archive(path: Path, target: str, files: dict) -> None:
    prefix = path.name.removesuffix(".zip") if target.startswith("windows-") else path.name.removesuffix(".tar.gz")
    expected = {f"{prefix}/{name}" for name in files}
    if target.startswith("windows-"):
        with zipfile.ZipFile(path) as archive:
            if set(archive.namelist()) != expected or len(archive.namelist()) != len(expected):
                raise PackageError(f"Unexpected ZIP members: {path}")
            for name, data in files.items():
                if archive.read(f"{prefix}/{name}") != data:
                    raise PackageError(f"ZIP content mismatch: {name}")
    else:
        with tarfile.open(path, "r:gz") as archive:
            members = archive.getmembers()
            if {member.name for member in members} != expected or len(members) != len(expected):
                raise PackageError(f"Unexpected tar members: {path}")
            for member in members:
                name = member.name.removeprefix(f"{prefix}/")
                if not member.isfile() or member.mode != (0o755 if name in ("cwsq", "dwsq") else 0o644):
                    raise PackageError(f"Incorrect tar type or mode: {member.name}")
                if archive.extractfile(member).read() != files[name]:
                    raise PackageError(f"Tar content mismatch: {member.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root", required=True, type=Path, help="Directory with one subdirectory per target")
    parser.add_argument("--output-dir", required=True, type=Path, help="New directory for candidate archives")
    parser.add_argument("--kit-version", required=True, help="Build kit version, separate from NBIS 5.0.0")
    parser.add_argument("--commit", required=True, help="Full Git commit used by every build")
    parser.add_argument("--target", choices=(*TARGETS, "all"), default="all",
                        help="Package one CI target, or all targets from local inputs")
    parser.add_argument("--run-id", help="GitHub workflow run ID; omit for local builds")
    parser.add_argument("--run-attempt", help="GitHub workflow run attempt; omit for local builds")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.kit_version):
        parser.error("--kit-version must be MAJOR.MINOR.PATCH")
    if not re.fullmatch(r"[0-9a-f]{40}", args.commit):
        parser.error("--commit must be a lowercase 40-character Git SHA")
    if (args.run_id is None) != (args.run_attempt is None):
        parser.error("--run-id and --run-attempt must be supplied together")
    if args.run_id is not None and (not re.fullmatch(r"[1-9][0-9]*", args.run_id)
                                    or not re.fullmatch(r"[1-9][0-9]*", args.run_attempt)):
        parser.error("CI run ID and attempt must be positive integers")
    run_id = args.run_id or "local"
    run_attempt = args.run_attempt or "local"
    if args.output_dir.exists():
        parser.error("--output-dir must not already exist; published versions must never be overwritten")
    notices = Path(__file__).resolve().parent.parent / "notices"
    if args.input_root.resolve() == args.output_dir.resolve():
        parser.error("input and output directories must differ")
    selected = TARGETS if args.target == "all" else (args.target,)
    prepared = {target: assemble(args.input_root, target, args.commit, args.kit_version,
                                notices, run_id, run_attempt) for target in selected}
    output = args.output_dir.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="nbis-wsq-packages-", dir=output.parent))
    try:
        checksums = []
        for target, files in prepared.items():
            extension = ".zip" if target.startswith("windows-") else ".tar.gz"
            filename = f"nbis-wsq-kit-v{args.kit_version}-nbis-5.0.0-{target}{extension}"
            archive = staging / filename
            write_archive(archive, target, files)
            verify_archive(archive, target, files)
            checksums.append(f"{sha256(archive.read_bytes())}  {filename}\n")
        with (staging / "SHA256SUMS.txt").open("w", encoding="ascii", newline="\n") as manifest:
            manifest.write("".join(checksums))
        os.rename(staging, output)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    print(f"Created {len(selected)} release candidate(s) and SHA256SUMS.txt in {output}")


if __name__ == "__main__":
    try:
        main()
    except (PackageError, UnicodeError, OSError) as exc:
        raise SystemExit(f"Packaging failed: {exc}") from exc
