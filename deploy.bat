@echo off
:: MagTag deploy script
:: Usage: deploy [COM_PORT]
:: Defaults to COM3 (adjust to your port).
:: Copies boot.py, main.py, version.py, and the src/ directory to the device,
:: then opens the REPL console.
::
:: Prerequisites:
::   pip install mpremote
::
:: Deploy secrets (first time or when credentials change):
::   mpremote connect COM3 cp config.json :config.json
::
:: Deploy ugit (required for OTA, one-time):
::   mpremote connect COM3 cp ugit.py :ugit.py

set PORT=%1
if "%PORT%"=="" set PORT=COM3

echo Deploying to %PORT%...

mpremote connect %PORT% cp boot.py :boot.py
mpremote connect %PORT% cp main.py :main.py
mpremote connect %PORT% cp version.py :version.py

:: Create src directory and copy modules
mpremote connect %PORT% mkdir :src 2>nul
mpremote connect %PORT% cp src/__init__.py :src/__init__.py
mpremote connect %PORT% cp src/config.py :src/config.py
mpremote connect %PORT% cp src/command_client.py :src/command_client.py
mpremote connect %PORT% cp src/display.py :src/display.py

echo Done. Opening REPL...
mpremote connect %PORT%
