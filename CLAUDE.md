# CLAUDE.md — MagTag Firmware

## Project

MicroPython IoT firmware for Adafruit MagTag 2025 Edition (ESP32-S2 WROVER).
Canonical docs: `docs/project-context.md` (architecture) and `docs/interface-contract.md` (API).

## Key files

| File | Role |
|------|------|
| `boot.py` | Entry point: WiFi, NTP, UTC offset, run main, OTA, sleep |
| `main.py` | App logic: command poll/ack, weather, telemetry, IoT POST, display |
| `src/config.py` | Loads `config.json` from device filesystem into `cfg` object |
| `src/command_client.py` | `poll_command()` / `ack_command()` / `apply_command()` |
| `src/display.py` | SSD1680 e-ink driver, `EPD.show_lines()` for text rendering |
| `config.json` | Runtime secrets (gitignored — not in repo) |
| `ugit.py` | OTA library (not in repo — deploy manually) |

## Hardware (MagTag 2025 Edition)

- **SoC**: ESP32-S2, single-core 240MHz, 4MB Flash, 2MB PSRAM
- **Display**: 2.9" SSD1680 e-ink, 296×128 px, ~1s full refresh
- **NeoPixels**: 4× side-emitting on GPIO1, power enable GPIO21 (active HIGH)
- **Buttons**: GPIO15 (A), 14 (B), 12 (C), 11 (D) — active LOW
- **Light sensor**: GPIO3 ADC
- **I2C** (SDA=33, SCL=34): LIS3DH accel @ 0x19, LC709203F battery gauge @ 0x0B
- **Deep sleep**: ~250µA draw; buttons can wake from sleep

## MicroPython constraints

- **No f-strings, no walrus, no match/case** — not supported in MicroPython
- Use `.format()` for string interpolation
- `usocket` not `socket`, `uos` not `os`, `ujson` not `json` (except for stdlib `json` which is also available)
- Always call `gc.collect()` after deleting large objects
- **Never call `machine.deepsleep()` directly** — always use `sleep()` in main.py or `_boot_sleep()` in boot.py; these disconnect WiFi first to prevent watchdog double-log
- **Always use `http11_post()`** for POST requests to the IoT server — `urequests` sends HTTP/1.0 which Azure rejects. `urequests.get()` is fine for GETs (Open-Meteo, ip-api, command polling)
- **Power off NeoPixels before sleep** — call `np_off()` which also disables GPIO21 power rail

## Config

`config.json` must exist on the device filesystem. `src/config.py` loads it and exposes all keys as attributes on `cfg`. Key fields:

```
wifi_ssid, wifi_pass         — network credentials
device_id                    — "magtag" (identifies this device to IoT server)
lat, lon, ele                — location for Open-Meteo weather
utc_offset                   — integer hours (updated at runtime from ip-api)
sleep_interval               — seconds (default 300; updated by set_sleep_interval command)
iot_server_url               — base URL of IoT server (http://)
iot_bearer_token             — Bearer token for all IoT server calls
github_user/repo/branch/token — OTA via ugit
```

## OTA

`ugit.pull_all()` pulls all files from the configured GitHub repo. Before pulling,
`boot.py` backs up critical files to `.bak` copies. On exception the backups are
restored (dual-image rollback). `ugit.py` is NOT in this repo — it must be
deployed manually to the device once.

## Wake-up sequence

```
boot.py:  WiFi → NTP → UTC offset → import main → OTA → sleep
main.py:  WiFi wait → command poll/apply/ack → weather → telemetry → IoT POST → display → NeoPixels → return
```

## Deploy

```cmd
deploy [COM_PORT]   # defaults COM3
```

Copies: `boot.py`, `main.py`, `version.py`, `src/` directory.

For first time or config changes:
```cmd
mpremote connect COM3 cp config.json :config.json
mpremote connect COM3 cp ugit.py :ugit.py
```

## CI/CD

- `deploy.yml` — triggers on push to `main`; creates versioned GitHub Release with release notes
- `preview.yml` — triggers on PR; syntax-validates Python files
- `claude.yml` — triggers on `@claude` mentions in issues/PRs

## Known gotchas

1. **LC709203F battery gauge** — uses SMBus PEC; we read raw 16-bit value ignoring CRC. Returns 0.0 if gauge not initialised or I2C fails. Run `dev/diag.py` to verify 0x0B appears in I2C scan.
2. **SSD1680 BUSY pin** — active HIGH means busy. Wait for LOW before sending commands. Full refresh takes ~1s; do not power off during refresh.
3. **NeoPixel power rail** — GPIO21 must be driven HIGH before writing pixels and LOW before sleep. If pixels don't light, check GPIO21 first.
4. **ESP32-S2 ADC** — ADC2 (GPIO11-GPIO20) is unavailable when WiFi is active. Light sensor on GPIO3 (ADC1) is safe.
5. **`esp32.raw_temperature()`** — returns a raw ADC value on ESP32-S2, not a calibrated temperature. Treat as a relative indicator only.
6. **`ugit.py` not in repo** — must be manually deployed once. Download from https://github.com/turfptax/ugit
