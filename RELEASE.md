# CI-built NBIS WSQ release candidates

GitHub Actions is the primary producer of candidate binaries. The manual build workflow creates and validates one package on each selected runner. Artifact upload is a manual dispatch option with a **false default**; the maintainer must approve the rights review in [NBIS-NOTICE.md](NBIS-NOTICE.md) before selecting it. Signed-in readers of the public repository can download uploaded Actions artifacts. No release publishing job or write-permission token is configured.

## Verified CI baseline

Run `52622284424`, attempt `1`, at commit `b19bf033617a5d7bafa60faef4b193794c18e79c` passed builds, binary inspection, smoke tests, and package validation for Linux x86-64, macOS arm64, macOS x86-64, and Windows x86-64. The Windows ordinary PowerShell test also passed. The run used NBIS `5.0.0` and build kit `0.1.0`. All eight binaries reported no MITRE `cropcoeff` symbols, and no external runtime libraries were bundled. Artifact upload was disabled for this run, so its candidate archives cannot be downloaded from Actions. A later run with upload selected will produce candidates from its own Git commit and run identity.

## Release identity and approval gate

NBIS source version is 5.0.0. The separate build kit version is in [BUILD-KIT-VERSION](BUILD-KIT-VERSION); the verified baseline used `0.1.0`. Select one full Git commit SHA containing the reviewed notice, workflow, and packaging code. Every candidate in one release must be built from that SHA and have the same build kit version. Never overwrite a published version.

Before requesting artifact upload, a maintainer must review the exact archived NIST notices, the conditional MITRE authorship question recorded in `NBIS-NOTICE.md`, CI symbol and runtime reports for each platform, and the intended package contents. The notice step verifies the archived notices against the pinned source ZIP before building; the package includes the complete relevant original NIST and MITRE notice headers. The `upload_artifacts` dispatch input is off by default and is the explicit upload switch after approval. Uploading an artifact makes the candidate accessible to other signed-in readers; it does not publish a GitHub Release or constitute release approval.

## CI build and candidate collection after approval

1. On the approved workflow commit, open **Actions → Build NBIS WSQ tools → Run workflow**. Choose `all` or a single platform. After maintainer rights approval, explicitly select **Upload validated packages**; leave it off for checks without uploads. Rerun a failed or cancelled platform job; runner allocation cancellation before compilation is not a compiler failure. Review each `SYMBOL-REVIEW.txt` result in the job log or Job Summary, its runtime imports, the MITRE status, and the package SHA-256.
2. Only a successful job whose package step passed uploads its finished `.tar.gz` or `.zip` archive and `SHA256SUMS.txt`, with three-day retention. The workflow still has only `contents: read`. Artifact names have the form `nbis-wsq-<target>-<full-commit>-<run-id>-<run-attempt>`. Collect one successful artifact for each target. They may come from four different workflow runs and attempts, provided the commit is identical. Check the displayed commit, job status, and run attempt in Actions before download.
3. In a web browser, sign in to GitHub, open the repository's **Actions** tab, choose **Build NBIS WSQ tools**, and open the successful run. Under **Artifacts**, click the named platform artifact to download its outer ZIP. Extract that ZIP into `release-artifacts/ARTIFACT_NAME/` so the directory contains exactly the distribution archive and `SHA256SUMS.txt`. Repeat for all four targets. The inner Windows distribution archive is also a ZIP; keep it intact for validation. [GitHub's browser download instructions](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts) show these steps. The GitHub CLI is optional: `gh run download RUN_ID -n ARTIFACT_NAME -D release-artifacts/ARTIFACT_NAME`. The local collection tree must contain exactly four artifact directories. The source ZIP, build logs, temporary files, and Docker images are not uploaded by this step.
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
