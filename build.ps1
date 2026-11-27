# Build the small native yoink launcher (runs yoink.py with Python).
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$source = Join-Path $root "src\launcher\yoink.cpp"
$output = Join-Path $root "bin\yoink.exe"
$temporary = Join-Path $root "bin\yoink.exe.new"

function Find-Compiler {
    if ($env:YOINK_CXX) {
        return $env:YOINK_CXX
    }

    $compiler = Get-Command g++ -ErrorAction SilentlyContinue
    if ($compiler) {
        return $compiler.Source
    }

    # WinLibs installs via winget without needing a PATH refresh.
    $packages = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    $winlibs = Get-ChildItem $packages -Directory -Filter "BrechtSanders.WinLibs*" `
        -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($winlibs) {
        $candidate = Get-ChildItem $winlibs.FullName -Recurse -Filter "g++.exe" `
            -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($candidate) {
            return $candidate.FullName
        }
    }

    $compiler = Get-Command clang++ -ErrorAction SilentlyContinue
    if ($compiler) {
        return $compiler.Source
    }

    throw "No C++ compiler found. Install MinGW (winget install BrechtSanders.WinLibs.POSIX.UCRT) or set YOINK_CXX."
}

$compiler = Find-Compiler
Write-Host "Using compiler: $compiler"

New-Item -ItemType Directory -Path (Join-Path $root "bin") -Force | Out-Null

& $compiler -std=c++17 -O2 -s -static $source -o $temporary -lshell32
if ($LASTEXITCODE -ne 0) {
    Remove-Item $temporary -Force -ErrorAction SilentlyContinue
    throw "Compilation failed."
}

Move-Item $temporary $output -Force
Write-Host "Built $output"
