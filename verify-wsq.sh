#!/usr/bin/env bash
# Smoke test with a synthetic grayscale pattern, not actual biometric data.
set -euo pipefail
export LC_ALL=C
bin="$(cd "${1:?Usage: bash verify-wsq.sh BIN_DIRECTORY}" && pwd -P)"
suffix=
if [[ -f "$bin/cwsq.exe" && -f "$bin/dwsq.exe" ]]; then suffix=.exe; fi
work="$(mktemp -d /tmp/nbis-test.XXXXXX)"
trap 'rm -rf -- "$work"' EXIT
cd "$work"
awk 'BEGIN {
  for (y=0; y<512; y++)
    for (x=0; x<512; x++)
      printf "%c", int(128+80*sin(x*0.55+10*sin(y*0.015)))
}' > test.raw
[[ "$(wc -c < test.raw | awk '{print $1}')" == 262144 ]]
"$bin/cwsq$suffix" 0.75 wsq test.raw -raw_in 512,512,8,500
[[ -s test.wsq ]]
"$bin/dwsq$suffix" decoded test.wsq -raw_out
[[ "$(wc -c < test.decoded | awk '{print $1}')" == 262144 ]]
tr -d '\r' < test.ncm > metadata.txt
for line in 'PIX_WIDTH 512' 'PIX_HEIGHT 512' 'PIX_DEPTH 8' 'PPI 500' 'LOSSY 1' 'COLORSPACE GRAY'; do
  grep -Fxq "$line" metadata.txt
done
wc -c test.raw test.wsq test.decoded
cat metadata.txt
echo "PASS: RAW -> WSQ -> RAW; dimensions, depth, PPI and colorspace verified."
