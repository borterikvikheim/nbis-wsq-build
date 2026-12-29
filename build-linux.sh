#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
out="${1:-$root/dist/linux-x86_64}"
mkdir -p "$out"
out="$(cd "$out" && pwd -P)"
[[ -z "$(ls -A "$out")" ]] || { echo "Output directory is not empty: $out"; exit 1; }
docker_cmd=(docker)
if [[ "${DOCKER_SUDO:-0}" == 1 ]]; then docker_cmd=(sudo docker); fi
tag=nbis-wsq-build:5.0.0-linux-amd64
"${docker_cmd[@]}" build --platform linux/amd64 --progress=plain -t "$tag" "$root"
# Extract as the calling user, not as root; no bind mounts or permanent services.
"${docker_cmd[@]}" run --rm --platform linux/amd64 "$tag" tar -C /out -cf - . | tar -xf - -C "$out"
(cd "$out" && { if command -v sha256sum >/dev/null; then sha256sum -c SHA256SUMS; else shasum -a 256 -c SHA256SUMS; fi; })
echo "Ready: $out"
