# CI-built NBIS WSQ release candidates

GitHub Actions is the primary producer of candidate binaries. The manual build workflow creates and validates one package on each selected runner. Binary Actions artifact upload is **disabled in the workflow** until a maintainer explicitly approves the rights review in [NBIS-NOTICE.md](NBIS-NOTICE.md). Public repository readers can download Actions artifacts once upload is enabled. No release publishing job or write-permission token is configured.

## Release identity and approval gate

NBIS source version is 5.0.0. The separate build kit version is in [BUILD-KIT-VERSION](BUILD-KIT-VERSION); `0.1.0` is a candidate value and must be reviewed before the first release. Select one full Git commit SHA containing the reviewed notice and packaging code. Every candidate in one release must be built from that SHA and have the same build kit version. Never overwrite a published version.

Before enabling artifact upload, a maintainer must review the exact archived NIST notices, the MITRE question recorded in `NBIS-NOTICE.md`, CI symbol and runtime reports for each platform, and the intended package contents. The package step verifies the archived notices against the pinned source ZIP before building and includes the complete original NIST and MITRE notice headers. A separate change to the workflow's explicitly disabled upload step is required after approval. No dispatch input can turn upload on today.

## CI build and candidate collection after approval

1. On the approved workflow commit, run **Build NBIS WSQ tools** individually for Linux x86-64, macOS arm64, macOS x86-64, and Windows x86-64. The `all` option is also available. Rerun a failed or cancelled platform job; runner allocation cancellation before compilation is not a compiler failure. Avoid rebuilding platforms that already passed at the same commit. Review each `SYMBOL-REVIEW.txt` result in the job log or Job Summary, its runtime imports, the MITRE status, and the package SHA-256.
2. Once the maintainer has approved rights and enabled upload in a later reviewed commit, each successful platform job can upload only its finished archive and `SHA256SUMS.txt`, with three-day retention. Artifact names have the form `nbis-wsq-<target>-<full-commit>-<run-id>-<run-attempt>`. Collect one successful artifact for each target. They may come from four different workflow runs and attempts, provided the commit is identical. Confirm the corresponding GitHub job status and run attempt in Actions before download.
3. Download each chosen artifact into its own directory. The GitHub CLI command is `gh run download RUN_ID -n ARTIFACT_NAME -D release-artifacts/ARTIFACT_NAME`. Repeat for all four. The local collection tree must contain exactly four artifact directories. The source ZIP, build logs, temporary files, and Docker images are never uploaded by this step.
4. Check out the same commit and validate the four downloaded archives together, without recompilation:

   ```bash
   python3 scripts/validate_release_set.py \
     --artifacts-dir release-artifacts \
     --commit <full-40-character-commit-sha> \
     --kit-version "$(cat BUILD-KIT-VERSION)" \
     --manifest-out release-manifest.txt \
     --checksums-out release-SHA256SUMS.txt
   ```

   The validator checks archive hashes and contents, source hash, notices, binary formats and checksums, test and inspection reports, Git commit, build kit version, run ID, and run attempt. It rejects missing or duplicate platforms and mixed versions or commits. Review `release-manifest.txt` and test the downloaded executables on the intended target systems.
5. Only after all technical checks and rights approval, a maintainer with repository release permission may create a new **draft** GitHub Release, attach the four verified archives and `release-SHA256SUMS.txt`, verify the assets, and publish manually. Record the commit, per-platform run IDs and attempts, build kit and NBIS versions, archive hashes, and approval. The build workflow keeps `contents: read`; no PAT or release token is needed for CI.

## Local alternative

Local builds remain supported by `build-linux.sh` and `build-native.sh`. Build all four targets from one commit, run `verify-wsq-powershell.ps1` on Windows, append the full Git SHA to each `BUILD-INFO.txt`, and run `scripts/review_binary.py` for each output directory. With Python 3.9 or newer, run `scripts/package_release.py --target <target> --input-root dist --output-dir release-artifacts/local-<target> --kit-version "$(cat BUILD-KIT-VERSION)" --commit <full-sha>` for each target. Then run `validate_release_set.py` with `--allow-local`. This path does not require a new local build when approved CI artifacts already exist.
