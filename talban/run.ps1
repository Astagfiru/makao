# Запуск сайта «Талбан» на своём компьютере одной командой (из папки talban):
#   powershell -ExecutionPolicy Bypass -File run.ps1
# Что делает: создаёт .venv и .env (если их нет), ставит пакеты, готовит базу и запускает сайт на http://localhost:3000
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "1. Создаю виртуальное окружение .venv ..."
    py -3.13 -m venv .venv
}
if (-not (Test-Path ".env")) {
    Write-Host "   Создаю файл настроек .env из .env.example ..."
    Copy-Item ".env.example" ".env"
}
Write-Host "2. Ставлю пакеты из requirements.txt ..."
& .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements.txt
Write-Host "3. Готовлю базу, администратора, рубрики и надписи ..."
& .venv\Scripts\python.exe manage.py setup
Write-Host "4. Сайт: http://localhost:3000   Админка: http://localhost:3000/admin/ (admin / admin)   Остановить - Ctrl+C"
& .venv\Scripts\python.exe manage.py runserver 3000
