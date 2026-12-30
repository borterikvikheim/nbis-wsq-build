# Encrypted NBIS WSQ release candidates

GitHub Actions builds and validates each platform package on its runner. Optional artifact upload is **off by default**. When selected after maintainer rights approval, the job encrypts the whole package-and-checksum bundle with the public recipient in the repository variable `NBIS_AGE_RECIPIENT`. The public Actions artifact contains only one `.tar.gz.age` file and `SHA256SUMS.age.txt`, which checks the encrypted file. The private identity never enters GitHub Actions. Workflow permissions remain `contents: read`; there is no automatic GitHub Release.

## Verified baseline and remaining gate

Run `52622284424`, attempt `1`, at commit `b19bf033617a5d7bafa60faef4b193794c18e79c` passed builds, binary inspection, smoke tests, and package validation for Linux x86-64, macOS arm64, macOS x86-64, and Windows x86-64. The ordinary Windows PowerShell test passed. The run used NBIS `5.0.0` and build kit `0.1.0`; all eight executables reported no MITRE `cropcoeff` symbols, and no external runtime libraries were bundled. Its upload step was disabled, so these exact packages cannot be downloaded from Actions.

On 2026-12-30, the four downloaded and decrypted candidates from run `52703264535` passed `validate_release_set.py` with their original build commit `fbc95e4955807f73a1a67a59f6aef916344e9e1b` and build kit `0.1.0`. Linux x86-64 and macOS x86-64 were from attempt `1`; macOS arm64 and Windows x86-64 were from attempt `2`. Windows notices differed from the reviewed templates only by CRLF line endings. The validator now normalizes CRLF to LF solely for textual notice comparison and accepts LF or CRLF checksum manifests. Binary and distribution archive SHA-256 checks remain byte exact. The four original candidate archives and expected archive checksums were not changed. Future generated checksum manifests use LF; targeted `.gitattributes` rules keep reviewed tracked text at LF on checkout.

NBIS source version is 5.0.0; the separate build kit version is in [BUILD-KIT-VERSION](BUILD-KIT-VERSION). Every package in a release set must have the same full Git commit and build kit version. A maintainer must review the archived notices, conditional MITRE question, binary reports, intended recipients, and package contents before enabling upload or distributing decrypted binaries. See [NBIS-NOTICE.md](NBIS-NOTICE.md). Encryption restricts access; it does not independently resolve licensing or distribution obligations.

## Key management

Generate a dedicated age identity on a trusted local machine with age 1.3.2 or newer. Store the identity and a protected backup **outside this repository and outside GitHub**. For a new post-quantum recipient supported by age 1.3.2, use:

```bash
age-keygen -pq -o /private/path/nbis-release.agekey
age-keygen -y /private/path/nbis-release.agekey
```

Copy only the printed public recipient (`age1...`) to the repository Actions variable `NBIS_AGE_RECIPIENT`. Keep the private identity out of Actions variables, secrets, logs, artifacts, commits, and shared folders. Restrict who can read the identity and who can start the upload-enabled workflow. Losing the identity makes the ciphertext unrecoverable; if it is exposed, rotate the recipient and re-encrypt retained candidates. The repository `.gitignore` adds a safeguard, but keep key files outside the checkout.

The CI installer downloads official [age v1.3.2 release archives](https://github.com/FiloSottile/age/releases/tag/v1.3.2) for Linux x86-64, macOS arm64, macOS x86-64, or Windows x86-64 and checks hardcoded SHA-256 digests from the [upstream asset listing](https://github.com/FiloSottile/age/releases/expanded_assets/v1.3.2) before executing age. A missing or invalid recipient, failed download or digest, encryption error, or failed build/package check stops that platform's upload. The workflow never falls back to plaintext upload. The ciphertext checksum detects accidental changes; it is not a publisher signature. Verify the Actions run provenance and the decrypted release set.

## Build, download, and decrypt

1. On an approved workflow commit, open **Actions → Build NBIS WSQ tools → Run workflow**. Choose `all` or one platform. Select **Upload age-encrypted candidates** only after maintainer rights approval and recipient setup. Check the source digest, notice verification, smoke test, binary inspection, and package validation in every job. Rerun cancelled or failed jobs as needed.
2. Each successful upload is named `nbis-wsq-encrypted-<target>-<full-commit>-<run-id>-<run-attempt>` and retains only the ciphertext and `SHA256SUMS.age.txt` for three days. A release set may use four separate successful runs if their commit and build kit version match. Verify each run and attempt in Actions before collection.
3. In a browser, sign in to GitHub, open the repository's **Actions** tab, select **Build NBIS WSQ tools**, and open the successful run. Under **Artifacts**, click the encrypted artifact to download its outer ZIP. Extract that ZIP into `encrypted-downloads/ARTIFACT_NAME/`; this directory must contain exactly `ARTIFACT_NAME.tar.gz.age` and `SHA256SUMS.age.txt`. Repeat for the four targets. [GitHub documents browser artifact downloads](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts). The GitHub CLI is optional.
4. On a trusted local machine with `age` in `PATH` and the private identity available, decrypt all downloaded artifacts into a new directory:

   ```bash
   python3 scripts/decrypt_release_artifacts.py \
     --input-root encrypted-downloads \
     --output-dir release-artifacts \
     --identity /private/path/nbis-release.agekey
   ```

   Use `--age /path/to/age` if age is not in `PATH`. The helper verifies each encrypted-file SHA-256 before invoking age, checks authenticated decryption, rejects unexpected or unsafe bundle members and existing output, verifies each decrypted archive checksum, and creates `release-artifacts/nbis-wsq-<target>-<commit>-<run-id>-<attempt>/`. It neither prints nor copies the identity.
5. Check out the same commit and validate the four decrypted candidates together, without recompilation:

   ```bash
   python3 scripts/validate_release_set.py \
     --artifacts-dir release-artifacts \
     --commit <full-40-character-commit-sha> \
     --kit-version "$(cat BUILD-KIT-VERSION)" \
     --manifest-out release-manifest.txt \
     --checksums-out release-SHA256SUMS.txt
   ```

   The validator checks archive hashes and contents, source hash, notices, binary formats and checksums, test and inspection reports, commit, build kit version, run ID, and run attempt. Review its manifest and test the executables on intended runtime versions.
6. Store decrypted archives, their checksums, reports, and approval record in private storage with access limited to authorized recipients. Do not attach plaintext archives to a public GitHub Release or public Actions artifact. No GitHub Release is created by this workflow. Do not overwrite an existing version.

## Local alternative

Local builds remain supported by `build-linux.sh` and `build-native.sh`. Build all four targets from one commit, run `verify-wsq-powershell.ps1` on Windows, append the full Git SHA to each `BUILD-INFO.txt`, and run `scripts/review_binary.py` for each output directory. With Python 3.9 or newer, run `scripts/package_release.py --target <target> --input-root dist --output-dir release-artifacts/local-<target> --kit-version "$(cat BUILD-KIT-VERSION)" --commit <full-sha>` for each target. Then run `validate_release_set.py` with `--allow-local`. Keep all local plaintext outputs in private storage. Approved encrypted CI artifacts do not require a new local build.
