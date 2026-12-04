$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    python -m pip install -r requirements.txt "PyInstaller==6.16.0"
    if ($LASTEXITCODE -ne 0) { throw 'Error al instalar las dependencias.' }

    python -m PyInstaller --noconfirm --clean --onefile --windowed --name ADB-Toolkit-PRO --icon assets/logo.png adb_toolkit.py
    if ($LASTEXITCODE -ne 0) { throw 'Error al compilar ADB Toolkit PRO.' }
}
finally {
    Pop-Location
}
