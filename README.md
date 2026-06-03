# magtag

MicroPython IoT firmware for the Adafruit MagTag 2025 Edition (ESP32-S2, SSD1680 e-ink display).

Every wake cycle it fetches current weather, polls the IoT server for commands, posts device telemetry, updates the e-ink display, then deep sleeps until the next cycle.

## Hardware

- **Board**: Adafruit MagTag 2025 Edition (ESP32-S2 WROVER, SSD1680 display)
- **MicroPython**: v1.24+ (`ESP32_GENERIC_S2` build)
- **Display**: 2.9" grayscale e-ink, 296×128 px, SSD1680 driver

## What it does

1. **boot.py** — activates WiFi, connects to SSID, syncs RTC via NTP, resolves UTC offset from ip-api.com
2. **main.py** — polls IoT server for commands (apply + ack), fetches weather from Open-Meteo, reads device telemetry (battery, light, accelerometer, CPU temp, RSSI, memory, filesystem), POSTs to IoT server, updates e-ink display, flashes NeoPixels as status indicator
3. **boot.py (OTA)** — checks GitHub for updated firmware via ugit; backs up critical files before applying, restores on failure (dual-image rollback)
4. **Deep sleep** — interval configurable via `set_sleep_interval` command from IoT server

## File structure

| File | Description |
|------|-------------|
| `boot.py` | WiFi, NTP, UTC offset, run main, OTA, deep sleep |
| `main.py` | Command poll/ack, weather, telemetry, IoT POST, display update |
| `src/config.py` | JSON config loader |
| `src/command_client.py` | IoT server command poll + ack (HTTP/1.1) |
| `src/display.py` | SSD1680 e-ink driver (MicroPython framebuf) |
| `config.json.example` | Config template — copy to `config.json` on device |
| `version.py` | VERSION and BUILD strings (updated by CI) |
| `ugit.py` | OTA library (deploy manually, not in repo — see below) |
| `dev/diag.py` | Hardware diagnostics: I2C scan, battery, light, accel, memory |
| `dev/neopixel_test.py` | NeoPixel visual effects test |

## Pin reference

| Signal | GPIO |
|--------|------|
| NeoPixel data | 1 |
| NeoPixel power enable | 21 (active HIGH) |
| Button A | 15 |
| Button B | 14 |
| Button C | 12 |
| Button D | 11 |
| Light sensor (ADC) | 3 |
| I2C SDA (LIS3DH + LC709203F) | 33 |
| I2C SCL | 34 |
| E-ink MOSI | 35 |
| E-ink SCK | 36 |
| E-ink CS | 8 |
| E-ink DC | 7 |
| E-ink RST | 6 |
| E-ink BUSY | 5 |

## config.json

Not committed. Create on the device (copy `config.json.example`, fill in values):

```json
{
    "wifi_ssid": "your_ssid",
    "wifi_pass": "your_password",
    "device_id": "magtag",
    "lat": 0.0,
    "lon": 0.0,
    "ele": 0,
    "utc_offset": -5,
    "sleep_interval": 300,
    "iot_server_url": "http://your-iot-server",
    "iot_bearer_token": "your_token",
    "github_user": "dbetts-dev",
    "github_repo": "magtag",
    "github_branch": "main",
    "github_token": "your_github_pat"
}
```

`sleep_interval` (seconds) is the default deep sleep duration. It can be updated
over the air via the IoT server `set_sleep_interval` command.

## Deployment

### Prerequisites
```
pip install mpremote esptool
```

### Firmware flash (new device or recovery)

Download `ESP32_GENERIC_S2-*.bin` from [micropython.org/download/ESP32_GENERIC_S2/](https://micropython.org/download/ESP32_GENERIC_S2/).

```cmd
esptool --chip esp32s2 --port COM3 --baud 460800 erase-flash
esptool --chip esp32s2 --port COM3 --baud 460800 write-flash -z 0x1000 ESP32_GENERIC_S2-*.bin
```

### First-time device setup

```cmd
:: 1. Deploy ugit (OTA library — one time)
mpremote connect COM3 cp ugit.py :ugit.py

:: 2. Deploy config
mpremote connect COM3 cp config.json :config.json

:: 3. Deploy firmware
deploy COM3

:: 4. Open REPL to monitor first boot
mpremote connect COM3
```

### Subsequent deploys
```
deploy [COM_PORT]
```
Defaults to COM3. Copies `boot.py`, `main.py`, `version.py`, and the `src/` directory.

## OTA (GitHub-based, dual-image rollback)

On each wake, `boot.py` checks GitHub for changes via `ugit.pull_all()`. Before
pulling, it snapshots all critical files to `.bak` copies. If the pull raises an
exception, the backups are restored so the device always wakes with known-good code.
On a clean pull the backups are removed and the device resets to run the new firmware.

`ugit.py` must be on the device filesystem — it is not tracked in this repo.
Download from: https://github.com/turfptax/ugit

## NeoPixel status codes

| Color | Meaning |
|-------|---------|
| Green × 3 | Wake cycle completed successfully |
| Amber × 2 | Weather fetch failed (telemetry still posted) |
| Red × 1 | WiFi connection failed |
| Red × 2 | IoT POST failed |

## IoT server commands

Sent from the IoT server monitor UI or `POST /command`:

| Command | value | Effect |
|---------|-------|--------|
| `set_sleep_interval` | seconds (int) | Update deep sleep interval |
| `force_reboot` | — | `machine.reset()` immediately |
| `set_log_level` | string | Stub — wire to your logger |
| `request_full_telemetry` | — | Stub |

## Documentation

| Doc | Purpose |
|-----|---------|
| `docs/project-context.md` | Architecture, components, gotchas, open items |
| `docs/interface-contract.md` | Full API contract: telemetry payload schema, command protocol |

## Dependencies

- [`mpremote`](https://pypi.org/project/mpremote/) — deploy tool
- [`esptool`](https://pypi.org/project/esptool/) — firmware flashing
- [`ugit`](https://github.com/turfptax/ugit) — OTA library (deploy manually to device)
- MicroPython built-ins: `urequests`, `network`, `machine`, `ntptime`, `esp32`, `neopixel`, `framebuf`
