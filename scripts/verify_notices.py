#!/usr/bin/env python3
"""Verify package notice templates against the pinned NIST source archive."""

import argparse
import hashlib
from pathlib import Path
import zipfile

from package_release import PackageError, SOURCE_SHA256

SOURCES = {
    "NIST-NOTICE.txt": "Rel_5.0.0/imgtools/src/bin/cwsq/cwsq.c",
    "THIRD-PARTY-NOTICES.txt": "Rel_5.0.0/imgtools/src/lib/wsq/cropcoeff.c",
}


def verify(archive: Path, notices: Path) -> None:
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise PackageError("NBIS archive SHA-256 mismatch before notice review")
    with zipfile.ZipFile(archive) as source:
        for output, original in SOURCES.items():
            body = source.read(original).decode("latin1")
            header = body[:body.index("*/") + 2].rstrip()
            packaged = (notices / output).read_text(encoding="utf-8")
            if packaged.count(header) != 1:
                raise PackageError(f"Incomplete or duplicated original notice: {output}")
            print(f"Verified complete archived notice: {output}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--notices", default=Path(__file__).resolve().parent.parent / "notices", type=Path)
    args = parser.parse_args()
    try:
        verify(args.archive, args.notices)
    except (PackageError, OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Notice verification failed: {exc}\n")


if __name__ == "__main__":
    main()
