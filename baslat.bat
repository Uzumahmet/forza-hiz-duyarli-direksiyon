@echo off
chcp 65001 >nul
title Direksiyon Motoru Baslatici
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python bulunamadi. https://www.python.org adresinden kur ve kurulumda "Add Python to PATH" kutusunu isaretle.
    pause
    exit /b 1
)

python -c "import vgamepad, pynput, webview" >nul 2>nul
if errorlevel 1 (
    echo Gerekli paketler kuruluyor ^(vgamepad, pynput, pywebview^), bir kereye mahsus...
    python -m pip install vgamepad pynput pywebview
    if errorlevel 1 (
        echo Paket kurulumu basarisiz oldu. Internet baglantini kontrol edip tekrar dene.
        pause
        exit /b 1
    )
)

python main.py
if errorlevel 1 (
    echo.
    echo Uygulama hata ile kapandi.
    pause
)
