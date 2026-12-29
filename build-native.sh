#!/usr/bin/env bash
# NBIS 5.0.0 – native build (Linux, macOS or Windows UCRT64).
set -euo pipefail
export LC_ALL=C
root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
archive="$root/source/nbis_v5_0_0.zip"
expected=0adf8ab0f6b0e4208de50ca00ba21d3d77112ecd66288757ddfed21f6bee92c3
os="$(uname -s)"
arch="$(uname -m)"
suffix=
case "$os:$arch" in
  Linux:x86_64) target=linux-x86_64 ;;
  Darwin:arm64) target=macos-arm64 ;;
  Darwin:x86_64) target=macos-x86_64 ;;
  MINGW*:x86_64|MSYS*:x86_64|UCRT*:x86_64)
    [[ "${MSYSTEM:-}" == UCRT64 ]] || { echo "Start MSYS2 UCRT64, not MSYS/WSL." >&2; exit 1; }
    [[ "$(gcc -dumpmachine)" == x86_64-w64-mingw32 ]] || { echo "Wrong Windows compiler." >&2; exit 1; }
    target=windows-x86_64; suffix=.exe ;;
  *) echo "Unsupported platform: $os $arch" >&2; exit 1 ;;
esac
for command in gcc make unzip file awk sed tee; do
  command -v "$command" >/dev/null || { echo "Missing: $command" >&2; exit 1; }
done
[[ -f "$archive" ]] || { echo "Missing $archive. Follow README." >&2; exit 1; }
if command -v sha256sum >/dev/null; then
  hash_cmd=(sha256sum)
else
  hash_cmd=(shasum -a 256)
fi
actual="$("${hash_cmd[@]}" "$archive" | awk '{print $1}')"
[[ "$actual" == "$expected" ]] || { echo "Source SHA-256 mismatch: $actual" >&2; exit 1; }

out="${1:-$root/dist/$target}"
mkdir -p "$out"
out="$(cd "$out" && pwd -P)"
[[ -z "$(ls -A "$out")" ]] || { echo "Output directory is not empty: $out; choose a new one." >&2; exit 1; }
work="$(mktemp -d /tmp/nbis-build.XXXXXX)"
success=no
trap 'if [[ "$success" == yes ]]; then rm -rf -- "$work"; else echo "Build failed; working files retained at $work" >&2; fi' EXIT
mkdir -p "$work/install" "$work/stage"
echo "Building $target in $work"
unzip -q "$archive" -d "$work"
cd "$work/Rel_5.0.0"

# NIST's platform-specific installation instructions.
case "$target" in
  linux-*) flags=("$work/install" --without-X11 --STDLIBS --64) ;;
  macos-*) flags=("$work/install" --without-X11 --STDLIBS) ;;
  windows-*) flags=("$(cygpath -am "$work/install")" --MSYS --STDLIBS --64) ;;
esac
{
  echo "NBIS version: 5.0.0"
  echo "Source SHA-256: $actual"
  echo "Build platform: $target"
  echo "Compiler target: $(gcc -dumpmachine)"
  echo "UTC: $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  uname -srm
  # Apple clang's gcc --version also prints "Target:"; the explicit field above
  # records the compiler target for every platform without an ambiguous key.
  gcc --version | sed '/^[[:space:]]*Target:[[:space:]]/d'
  make --version
  if [[ "$os" == Darwin ]]; then sw_vers -productVersion; fi
  if [[ "$target" == windows-* ]]; then pacman -Q mingw-w64-ucrt-x86_64-gcc make; fi
  if [[ "$os" == Linux ]]; then cat /etc/os-release; ldd --version; fi
  printf 'setup.sh options: %s\n' "${flags[*]:1}"
} > "$work/stage/BUILD-INFO.txt"

./setup.sh "${flags[@]}" 2>&1 | tee "$work/setup.log"
make config 2>&1 | tee "$work/config.log"

# Restore historical handling of tentative definitions, required with GCC >= 10.
# Apply this adjustment to generated build rules, not C sources.
[[ -f rules.mak ]] || { echo "No generated rules.mak; inspect setup.log." >&2; exit 1; }
grep -q -- '-O2' rules.mak || { echo "No -O2 in rules.mak; inspect flags before patching." >&2; exit 1; }
sed -i.bak 's/-O2/-O2 -fcommon/g' rules.mak
# diff exits 1 when files differ (expected).
diff -u rules.mak.bak rules.mak > "$work/stage/build-rules.diff" || [[ $? == 1 ]]
make it 2>&1 | tee "$work/compile.log"
if [[ "$target" == windows-* ]]; then
  make install 2>&1 | tee "$work/install.log"
else
  make install LIBNBIS=no 2>&1 | tee "$work/install.log"
fi
for tool in cwsq dwsq; do
  install -m 0755 "$work/install/bin/$tool$suffix" "$work/stage/$tool$suffix"
done

# Reject an output for the wrong operating system/architecture.
{
  for tool in cwsq dwsq; do
    bin="$work/stage/$tool$suffix"
    description="$(file -b "$bin")"
    echo "$tool: $description"
    case "$target" in
      linux-*) [[ "$description" == *"ELF 64-bit"* && "$description" == *x86-64* ]] || exit 1
        ldd "$bin" | tee "$work/ldd-$tool.txt"
        if grep -q 'not found' "$work/ldd-$tool.txt"; then exit 1; fi
        echo "Required GLIBC symbol versions:"
        readelf --version-info "$bin" | grep -oE 'GLIBC_[0-9.]+' | sort -Vu ;;
      macos-arm64) [[ "$description" == *Mach-O* && "$description" == *arm64* ]] || exit 1
        otool -L "$bin"; otool -l "$bin" | grep -A5 -E 'LC_BUILD_VERSION|LC_VERSION_MIN_MACOSX' ;;
      macos-x86_64) [[ "$description" == *Mach-O* && "$description" == *x86_64* ]] || exit 1
        otool -L "$bin"; otool -l "$bin" | grep -A5 -E 'LC_BUILD_VERSION|LC_VERSION_MIN_MACOSX' ;;
      windows-*) [[ "$description" == *PE32+* && "$description" == *x86-64* ]] || exit 1
        objdump -p "$bin" | grep 'DLL Name' | tee "$work/dll-$tool.txt"
        if grep -Eiq 'msys-2\.0\.dll|cygwin1\.dll' "$work/dll-$tool.txt"; then
          echo "Non-native MSYS/Cygwin DLL dependency." >&2; exit 1
        fi ;;
    esac
  done
} > "$work/stage/DEPENDENCIES.txt"
cat "$work/stage/DEPENDENCIES.txt"

bash "$root/verify-wsq.sh" "$work/stage" | tee "$work/stage/TEST-RESULT.txt"
(
  cd "$work/stage"
  "${hash_cmd[@]}" "cwsq$suffix" "dwsq$suffix" > SHA256SUMS
)
# Export only after successful checks. Retain build logs even on successful builds.
cp "$work/"{setup,config,compile,install}.log "$work/stage/"
cp -p "$work/stage/"* "$out/"
success=yes
echo "Ready: $out"
