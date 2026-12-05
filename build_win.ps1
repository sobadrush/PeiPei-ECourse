# -*- coding: utf-8 -*-
# Windows PyInstaller 打包腳本：將 PeiPei-ECourse (guiCourse.py) 打包為 Windows 可執行檔 (.exe)
# 使用方式：
#   預設單檔模式 (--onefile)： .\build_win.ps1
#   目錄模式 (--onedir)：     .\build_win.ps1 -OneDir

param(
    [switch]$OneDir
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$AppName = "PeiPei-ECourse"
$EntryScript = "guiCourse.py"
$PngIconPath = "build_icons\Bazzi_icon.png"
$IcoIconPath = "build_icons\Bazzi_icon.ico"

Write-Host "1. 確認 uv 虛擬環境與相依套件..." -ForegroundColor Cyan
if (-not (Test-Path ".venv")) {
    uv venv --python python
}
uv pip install -r requirements.txt pillow

Write-Host "2. 執行語法編譯自檢..." -ForegroundColor Cyan
uv run python -m compileall -q guiCourse.py myUtils.py base_logger.py

Write-Host "3. 清理舊的建置產物..." -ForegroundColor Cyan
if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
if (Test-Path "dist") { Remove-Item -Recurse -Force "dist" }
Get-ChildItem -Filter "*.spec" | Remove-Item -Force -ErrorAction SilentlyContinue

# 將 PNG 圖示轉為多尺寸 Windows ICO，確保工作列與檔案總管顯示清晰
$IconArgs = @()
$DataArgs = @()
if (Test-Path $PngIconPath) {
    if (-not (Test-Path $IcoIconPath)) {
        Write-Host "4. 轉換 PNG 圖示為 Windows ICO..." -ForegroundColor Cyan
        uv run python -c "from PIL import Image; img = Image.open(r'$PngIconPath').convert('RGBA'); img.save(r'$IcoIconPath', format='ICO', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"
    }
    if (Test-Path $IcoIconPath) {
        $IconArgs = @("--icon", $IcoIconPath)
        $DataArgs = @("--add-data", "$IcoIconPath;build_icons")
    }
} else {
    Write-Host "[警告] 找不到圖示檔案：$PngIconPath，將使用預設圖示。" -ForegroundColor Yellow
}

$ModeFlag = if ($OneDir) { "--onedir" } else { "--onefile" }
Write-Host "5. 開始使用 PyInstaller 打包 ($ModeFlag, --windowed)..." -ForegroundColor Cyan

# --windowed: 隱藏命令提示字元黑窗（適合 Tkinter GUI）
# --add-data: 嵌入 ICO 資源供 Tkinter 視窗左上角與工作列顯示
# --collect-all selenium: 包含 Selenium 4 內建的 selenium-manager.exe
# --collect-all webdriver_manager: 保留相容模組資源
# --collect-data certifi: 確保 HTTPS SSL 憑證完整打包
uv run pyinstaller --noconfirm --clean `
    $ModeFlag `
    --windowed `
    --name $AppName `
    @IconArgs `
    @DataArgs `
    --collect-all "selenium" `
    --collect-all "webdriver_manager" `
    --collect-data "certifi" `
    $EntryScript

Write-Host ""
if ($OneDir) {
    Write-Host "[完成] 打包成功！執行檔位於：dist\$AppName\$AppName.exe" -ForegroundColor Green
} else {
    Write-Host "[完成] 打包成功！單一執行檔位於：dist\$AppName.exe" -ForegroundColor Green
}
