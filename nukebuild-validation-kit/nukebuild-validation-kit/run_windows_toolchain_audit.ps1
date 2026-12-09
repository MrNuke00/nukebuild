$ErrorActionPreference = 'Continue'

Write-Host '=== NukeBuild Windows Toolchain Audit ===' -ForegroundColor Cyan
Write-Host "PowerShell: $($PSVersionTable.PSVersion)"
Write-Host "OS: $([System.Environment]::OSVersion.VersionString)"

$tools = @('cl', 'link', 'lib', 'clang', 'clang++', 'clang-cl', 'llvm-lib', 'gcc', 'g++', 'ld', 'ar', 'ranlib')
foreach ($tool in $tools) {
    $command = Get-Command $tool -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $command) {
        Write-Host "[NOT FOUND] $tool" -ForegroundColor DarkYellow
        continue
    }
    Write-Host "[FOUND] $tool -> $($command.Source)" -ForegroundColor Green
    if ($tool -in @('gcc', 'g++')) {
        & $command.Source -dumpmachine
    } elseif ($tool -eq 'cl') {
        & $command.Source /Bv 2>&1 | Select-Object -First 4
    } elseif ($tool -in @('clang', 'clang++', 'clang-cl')) {
        & $command.Source --version 2>&1 | Select-Object -First 2
    }
}

foreach ($name in @('MINGW_HOME', 'MINGW_ROOT', 'MINGW_PREFIX', 'MSYS2_ROOT', 'MSYS2_HOME', 'LLVMInstallDir', 'VCToolsInstallDir', 'WindowsSdkDir')) {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ([string]::IsNullOrWhiteSpace($value)) {
        Write-Host "[UNSET] $name" -ForegroundColor DarkGray
    } else {
        Write-Host "[SET]   $name=$value" -ForegroundColor Cyan
    }
}

Write-Host "`n=== Running NukeBuild toolchain validation ===" -ForegroundColor Cyan
python .\run_validation.py --section toolchains
exit $LASTEXITCODE
