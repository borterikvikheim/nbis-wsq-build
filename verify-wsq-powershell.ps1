param(
    [Parameter(Mandatory = $true)][string]$BinDir,
    [Parameter(Mandatory = $true)][string]$Report
)

$ErrorActionPreference = 'Stop'
$bin = (Resolve-Path -LiteralPath $BinDir).Path
$reportPath = [IO.Path]::GetFullPath($Report)
$env:PATH = (($env:PATH -split ';') | Where-Object {
    $_ -notmatch '(?i)[\\/](msys64|ucrt64|mingw64|mingw32)[\\/]'
}) -join ';'
$testDir = Join-Path ([IO.Path]::GetTempPath()) ("nbis-powershell-smoke-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testDir -ErrorAction Stop | Out-Null
Push-Location $testDir
try {
    [byte[]]$pixels = New-Object byte[] (512*512)
    for ($y = 0; $y -lt 512; $y++) {
        for ($x = 0; $x -lt 512; $x++) {
            $pixels[$y*512+$x] = [byte][math]::Floor(128+80*[math]::Sin($x*0.55+10*[math]::Sin($y*0.015)))
        }
    }
    [IO.File]::WriteAllBytes((Join-Path $testDir 'test.raw'), $pixels)
    & (Join-Path $bin 'cwsq.exe') 0.75 wsq test.raw -raw_in '512,512,8,500'
    if ($LASTEXITCODE -ne 0) { throw "cwsq.exe exited with $LASTEXITCODE" }
    if (-not (Test-Path 'test.wsq') -or (Get-Item 'test.wsq').Length -eq 0) {
        throw 'cwsq.exe did not create a nonempty test.wsq'
    }
    & (Join-Path $bin 'dwsq.exe') decoded test.wsq -raw_out
    if ($LASTEXITCODE -ne 0) { throw "dwsq.exe exited with $LASTEXITCODE" }
    if ((Get-Item 'test.decoded').Length -ne 262144) { throw 'Decoded RAW size mismatch' }
    $metadata = Get-Content 'test.ncm'
    foreach ($line in @('PIX_WIDTH 512','PIX_HEIGHT 512','PIX_DEPTH 8','PPI 500','LOSSY 1','COLORSPACE GRAY')) {
        if ($metadata -notcontains $line) { throw "Missing NISTCOM metadata: $line" }
    }
    'PASS: PowerShell RAW -> WSQ -> RAW and NISTCOM checks.' |
        Set-Content -LiteralPath $reportPath -Encoding utf8
    Write-Output 'PASS: PowerShell RAW -> WSQ -> RAW and NISTCOM checks.'
} finally {
    Pop-Location
    Remove-Item -LiteralPath $testDir -Recurse -Force -ErrorAction SilentlyContinue
}
