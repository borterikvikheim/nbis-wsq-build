#!/usr/bin/env python3
"""Inspect built WSQ executables before creating a CI release candidate."""

import argparse
from pathlib import Path
import re
import subprocess
import sys

from package_release import PackageError, TARGETS, validate_binary

MITRE_SYMBOLS = ("wsq_cropcoeff_mem", "wsq_crop_qdata", "wsq_huffcode_mem",
                 "wsq_dehuff_mem", "quant_block_size2")
WINDOWS_SYSTEM_DLLS = {
    "kernel32.dll", "user32.dll", "advapi32.dll", "shell32.dll", "ole32.dll",
    "ntdll.dll", "msvcrt.dll", "ucrtbase.dll", "gdi32.dll", "ws2_32.dll",
    "bcrypt.dll", "sechost.dll", "rpcrt4.dll",
}


def command(*args: str) -> str:
    result = subprocess.run(args, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        raise PackageError(f"Inspection command failed: {args[0]} (exit {result.returncode})")
    return result.stdout


def symbols_and_dependencies(binary: Path, target: str) -> tuple[str, list[str]]:
    if target.startswith("macos-"):
        symbols = command("nm", "-a", str(binary))
        lines = command("otool", "-L", str(binary)).splitlines()[1:]
        dependencies = []
        for line in lines:
            library = line.strip().split(" (", 1)[0]
            if not library.startswith(("/usr/lib/", "/System/Library/")):
                raise PackageError(f"Non-system macOS runtime dependency in {binary.name}")
            dependencies.append(library.rsplit("/", 1)[-1])
    else:
        symbols = command("objdump", "-t", str(binary))
        dynamic = command("objdump", "-p", str(binary))
        if target.startswith("linux-"):
            if re.search(r"(?m)^\s*(?:RPATH|RUNPATH)\s+", dynamic):
                raise PackageError(f"Embedded ELF runtime search path in {binary.name}")
            dependencies = re.findall(r"(?m)^\s*NEEDED\s+(\S+)", dynamic)
            if any(name not in {"libc.so.6", "libm.so.6"} for name in dependencies):
                raise PackageError(f"Unexpected Linux runtime dependency in {binary.name}: {dependencies}")
        else:
            dependencies = re.findall(r"(?im)^\s*DLL Name:\s*([^\s]+)", dynamic)
            if any(name.lower() not in WINDOWS_SYSTEM_DLLS
                   and not name.lower().startswith(("api-ms-win-", "ext-ms-win-"))
                   for name in dependencies):
                raise PackageError(f"Non-system Windows runtime dependency in {binary.name}: {dependencies}")
    if not dependencies:
        raise PackageError(f"No runtime dependencies found for {binary.name}")
    return symbols, sorted(set(dependencies), key=str.lower)


def review(folder: Path, target: str) -> str:
    suffix = ".exe" if target.startswith("windows-") else ""
    lines = [f"Target: {target}", "Inspection method: static symbol table and runtime import table"]
    for tool in ("cwsq", "dwsq"):
        binary = folder / f"{tool}{suffix}"
        if not binary.is_file() or binary.is_symlink():
            raise PackageError(f"Missing regular executable: {binary}")
        validate_binary(binary.read_bytes(), target, binary.name)
        symbols, dependencies = symbols_and_dependencies(binary, target)
        if not re.search(r"\b_?wsq_(?:encode|decode)[A-Za-z0-9_]*\b", symbols):
            raise PackageError(f"WSQ static symbols unavailable in {binary.name}; an unstripped binary is required")
        found = [name for name in MITRE_SYMBOLS if re.search(rf"\b_?{name}\b", symbols)]
        lines.append(f"{tool}: static WSQ symbols present")
        lines.append(f"{tool}: MITRE cropcoeff symbols: {', '.join(found) if found else 'not present'}")
        lines.append(f"{tool}: runtime imports: {', '.join(dependencies)}")
    lines.append("MITRE notice: included in candidate package whether or not cropcoeff symbols are present")
    lines.append("Runtime libraries: referenced from the target OS; no runtime libraries are bundled")
    lines.append("PASS: static symbols, MITRE status, and runtime dependencies reviewed")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, choices=TARGETS)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("review output already exists")
    report = review(args.input_dir, args.target)
    args.output.write_text(report, encoding="utf-8")
    print(report, end="")


if __name__ == "__main__":
    try:
        main()
    except (PackageError, OSError) as exc:
        raise SystemExit(f"Binary review failed: {exc}") from exc
