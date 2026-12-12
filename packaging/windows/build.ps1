# Windows 用インストーラーを作るスクリプト
#
# 使い方（リポジトリのトップで PowerShell から）:
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
#
# 必要なもの:
#   - Python 3.9 以上（tkinter 付きの公式版）
#   - Inno Setup 6（https://jrsoftware.org/isinfo.php、または winget install JRSoftware.InnoSetup）
#
# 出力: dist\installer\PDFUtil-Setup-<version>.exe

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root

function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed (exit $LASTEXITCODE)" }
}

$Python = if ($env:PYTHON) { $env:PYTHON } else { "python" }

Write-Host "==> 依存パッケージをインストール"
Invoke-Checked $Python @("-m", "pip", "install", "--upgrade", "pip")
Invoke-Checked $Python @("-m", "pip", "install", "-e", ".", "pyinstaller")

$Version = (& $Python -c "import pdfutil; print(pdfutil.__version__)").Trim()
Write-Host "==> バージョン $Version"

Write-Host "==> PyInstaller で exe を作成"
if (Test-Path "dist\PDFUtil") { Remove-Item -Recurse -Force "dist\PDFUtil" }
Invoke-Checked $Python @("-m", "PyInstaller", "--noconfirm", "--clean",
    "--distpath", "dist", "--workpath", "build\pyinstaller",
    "packaging\windows\pdfutil.spec")

Write-Host "==> Inno Setup でインストーラーを作成"
$Iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $Iscc) {
    $Iscc = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $Iscc) {
    throw "Inno Setup (ISCC.exe) が見つかりません。'winget install JRSoftware.InnoSetup' などでインストールしてください。"
}
Invoke-Checked $Iscc @("/DMyAppVersion=$Version", "packaging\windows\pdfutil.iss")

$Out = "dist\installer\PDFUtil-Setup-$Version.exe"
Write-Host "==> 完了: $Out"
