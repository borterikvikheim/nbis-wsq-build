# NBIS WSQ build kit

Build NIST NBIS 5.0.0 command-line tools `cwsq` and `dwsq` from the original source archive. This repository contains build scripts and documentation. It does not contain NBIS source code or binaries.

## Supported build targets

| Target | Environment | Status |
| --- | --- | --- |
| Linux x86-64 | Docker with Debian 12, or native Linux | A manual Debian 12 build was verified on 2026-12-27. The GitHub workflow has not been run. |
| macOS arm64 and x86-64 | Mac with Apple Command Line Tools | Workflow implemented but not run; each architecture needs a native build and test. |
| Windows x86-64 | MSYS2 UCRT64 with MinGW-w64 | Workflow implemented but not run; native and ordinary PowerShell tests are pending. |

The scripts validate the archive, build the tools, check their format and dependencies, and run a synthetic RAW-to-WSQ-to-RAW smoke test. A successful smoke test does not establish full WSQ conformance or suitability for real biometric images. The build procedure is repeatable, but generated binaries are not guaranteed to be byte-for-byte identical: Debian packages and native toolchains can change.

## Manual GitHub Actions builds

The [Build NBIS WSQ tools](.github/workflows/build-nbis.yml) workflow is implemented for manual use only. After the workflow is committed to the repository's default branch, open **Actions → Build NBIS WSQ tools → Run workflow**, choose `all` or one of `linux-x86_64`, `macos-arm64`, `macos-x86_64`, and `windows-x86_64`, then start the run. `all` is the default. The four builds are independent: one failure does not cancel the others. Concurrency allows one running and one pending workflow run per branch; a newer pending run may replace an older pending run.

Each job downloads the original archive from the documented NIST address and verifies the pinned SHA-256 before building. Linux reuses `build-linux.sh` and the pinned Debian 12 Dockerfile. macOS and Windows reuse `build-native.sh`; the Windows job additionally runs the tools from ordinary PowerShell with MSYS2 and MinGW paths removed. The scripts produce binaries, checksums, build metadata, dependency reports, test results, a generated-rules diff, and logs in `dist/` on the runner. CI appends the Git commit to `BUILD-INFO.txt`. The workflow uploads no artifacts and publishes no binaries, source archive, or Docker image. Runner files are temporary; inspect the job logs and the **Job Summary** for the result of each platform.

For a failed job, identify the first failed step and read its log. A download or digest failure means no build was attempted. A compilation failure may leave a temporary directory on that runner, but it is lost when the job ends; reproduce locally using the commands below to inspect retained files. A format, dependency, or smoke-test failure needs investigation before using that platform's binaries. A green job shows only that the scripted checks passed on that runner; it is not a release approval. This workflow has not yet been verified by a GitHub Actions run. For the first runs, select Linux, then macOS arm64, macOS x86-64, Windows x86-64, and finally `all` after platform-specific issues are addressed.

## Obtain the source archive

Place the original `nbis_v5_0_0.zip` in `source/` without extracting or renaming it. Download it from the [NIST NBIS page](https://www.nist.gov/services-resources/software/nist-biometric-image-software-nbis) or, if the URL remains available:

```bash
curl -fL https://nigos.nist.gov/nist/nbis/nbis_v5_0_0.zip -o source/nbis_v5_0_0.zip
```

The scripts require this SHA-256 digest before extraction:

```text
0adf8ab0f6b0e4208de50ca00ba21d3d77112ecd66288757ddfed21f6bee92c3
```

This is a digest recorded from the NIST archive used in the manual Linux build, not an independently signed NIST checksum. If it differs, stop and investigate the archive; do not change the pinned digest merely to make a build pass. Run commands below from the repository root. Prefer a path without spaces, especially on Windows.

## Linux with Docker

Prerequisites: Docker access, Bash, `tar`, and `sha256sum` or `shasum` on the host. On a non-x86-64 host, Docker may emulate the target architecture.

```bash
bash build-linux.sh
# If your Docker installation requires sudo:
DOCKER_SUDO=1 bash build-linux.sh
# To use a different empty output directory:
bash build-linux.sh dist/linux-x86_64-new
```

Output goes to `dist/linux-x86_64/` by default. The image uses Debian 12 slim pinned to a digest. It builds for `linux/amd64`, runs the checks, and exports the results. The image requires the local source archive in its build context; `.dockerignore` allows only that specific ZIP file under `source/`. Git ignores it. The container does not use privileged mode, host mounts, exposed ports, or a Docker socket mount.

The Debian 12 build used GCC 12. NBIS 5.0.0 needs `-fcommon` for tentative definitions with modern GCC. The script adds this flag to generated `rules.mak` before compilation; it does not modify NIST C source. Linux output is linked against glibc. Check `DEPENDENCIES.txt` and test on the oldest Linux environment you intend to support. Alpine/musl is not an established target. The base image is pinned, but apt packages are taken from the current Debian Bookworm repositories.

## Native macOS build

Prerequisites: Apple Command Line Tools (`xcode-select -p`; install with `xcode-select --install` if needed), Bash, `unzip`, `file`, `make`, and the compiler supplied by the tools. Check the process architecture with `uname -m`; Rosetta may report `x86_64` on Apple Silicon. Use a native terminal for the intended target.

```bash
bash build-native.sh
```

Output goes to `dist/macos-arm64/` or `dist/macos-x86_64/`. The script follows NIST's native setup procedure with `--without-X11 --STDLIBS`, patches generated build rules with `-fcommon`, and checks Mach-O format, architecture, linked libraries, and minimum macOS metadata. It retains its temporary working directory after failure and prints its path. Apple Clang and SDK changes may require a targeted fix to NBIS's generated rules. Inspect the first build error and retained logs before changing flags. Test on the oldest supported macOS version; distribution may require signing and Gatekeeper handling. A universal binary is outside this kit.

## Native Windows build

Install [MSYS2](https://www.msys2.org/) and open its **UCRT64** terminal. Update packages with `pacman -Syu`, reopen the terminal if requested, and repeat the update. Then install:

```bash
pacman -S --needed mingw-w64-ucrt-x86_64-gcc make unzip file curl mingw-w64-ucrt-x86_64-cmake
```

Confirm `gcc -dumpmachine` reports `x86_64-w64-mingw32` and `$MSYSTEM` is `UCRT64`. CMake is included among NIST's historical Windows prerequisites, though this minimal build may not need it. From a path such as `C:\dev\nbis-wsq-build`, run in UCRT64:

```bash
cd /c/dev/nbis-wsq-build
bash build-native.sh
```

Output goes to `dist/windows-x86_64/`. The script uses NIST's `--MSYS --STDLIBS --64` setup options and converts the installation path with `cygpath`. MSYS2 UCRT64 is newer than the environment described by NIST's `INSTALL_WINDOWS.txt`, so compatibility remains unverified. The dependency check rejects `msys-2.0.dll` and `cygwin1.dll`. Review `DEPENDENCIES.txt` for other DLLs and run both executables in ordinary PowerShell, preferably in a clean Windows environment without MSYS2 on `PATH`.

## Verify and inspect output

After building, you can rerun the smoke test with the directory containing the binaries:

```bash
bash verify-wsq.sh dist/linux-x86_64
```

The test generates a deterministic 512 × 512 grayscale RAW image, encodes it at 0.75 bitrate, decodes it, and checks decoded size and NISTCOM width, height, bit depth, PPI, lossy flag, and color space. Decoded bytes need not equal the original because WSQ is lossy.

Each successful build exports `cwsq` and `dwsq` (with `.exe` on Windows), `SHA256SUMS`, `BUILD-INFO.txt`, `DEPENDENCIES.txt`, `TEST-RESULT.txt`, `build-rules.diff`, and `setup.log`, `config.log`, `compile.log`, and `install.log`. `BUILD-INFO.txt` records source digest, target, toolchain, and build time. Build logs and metadata can contain local paths or host details; review them before sharing. Use a new empty output directory for each build.

Before distributing binaries, verify their checksums after transfer and test on the actual target system without the build tools. Test known WSQ samples and additional RAW images. For cross-platform use, test that each platform can decode files produced by the others and compare metadata and pixel output with suitable tolerances.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Docker permission denied | Use authorized Docker access, or `DOCKER_SUDO=1 bash build-linux.sh` if appropriate for your host. |
| Source SHA-256 mismatch | Check the original archive and its provenance; do not bypass the check. |
| `multiple definition of histo_head` | Confirm `-fcommon` was applied to generated `rules.mak` before a clean compilation. |
| No `-O2` in `rules.mak` | Inspect the generated rules; the script stops instead of making an unknown substitution. |
| Clang or GCC error | Inspect the first error and retained working directory; document any targeted adjustment. |
| `GLIBC_x.y not found` | Build against an older supported glibc or use a compatible runtime. |
| Missing Windows DLL | Inspect `DEPENDENCIES.txt` and test without MSYS2 on `PATH`. |
| Output directory not empty | Pass a new empty directory to the build script. |

## Sources and rights

- [NIST NBIS overview and source](https://www.nist.gov/services-resources/software/nist-biometric-image-software-nbis)
- [NIST NBIS release information](https://www.nist.gov/itl/iad/btg/products-and-services/image-group-open-source-server-nigos)
- `INSTALL_LINUX_MACOSX.txt` and `INSTALL_WINDOWS.txt` inside the original archive
- [GCC 10 porting notes](https://gcc.gnu.org/gcc-10/porting_to.html)
- [MSYS2 environments](https://www.msys2.org/docs/environments/)

[LICENSE](LICENSE) covers this repository's original scripts, workflow, Dockerfile, and documentation. NBIS source and binaries are outside that MIT license; see [NBIS-NOTICE.md](NBIS-NOTICE.md). The source archive and build outputs must not be committed to this repository. Before distributing NBIS binaries, inspect notices in the exact archive and any bundled third-party components.
