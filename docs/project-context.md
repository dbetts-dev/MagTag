# Project Context — MagTag MicroPython IoT Firmware

## Philosophy

Same principles as the ESP32 project:

- **Memory first**: ESP32-S2 has ~240KB usable heap. Delete large objects and `gc.collect()` explicitly.
- **Power first**: 250µA deep sleep draw. Minimise wake time. Power off NeoPixels and display before sleep.
- **Fail-safe sleep**: Any unrecoverable error ends in deep sleep, not a crash loop.
- **Simplicity**: No frameworks. Two main files (`boot.py` + `main.py`) plus small `src/` modules.

---

## Architecture

```
[boot.py]                         [main.py]
  │                                   │
  ├─ WiFi connect                     ├─ Wait for WiFi (20s)
  ├─ NTP sync                         ├─ Poll IoT commands
  ├─ UTC offset (ip-api)              ├─ Apply + ack command
  ├─ import main ──────────────────►  ├─ GET Open-Meteo weather
  │                                   ├─ Read telemetry (batt, light, accel…)
  ├─ OTA via ugit (backup/restore)    ├─ POST to IoT server (raw HTTP/1.1)
  └─ deep sleep                       ├─ Update e-ink display
                                      └─ NeoPixel status flash → return
```

---

## Components

### boot.py
- WiFi connect with 10s timeout
- NTP sync, UTC offset from ip-api.com (fallback: `cfg.utc_offset`)
- Imports `main` (app logic runs synchronously)
- OTA via `ugit.pull_all()` with file backup/restore (dual-image rollback)
- `_boot_sleep(ms)` — disconnects WiFi, sleeps `cfg.sleep_interval * 1000` ms

### main.py
- `np_set/np_flash/np_off` — NeoPixel helpers; `np_off()` also cuts GPIO21 power rail
- `_read_batt_gauge()` — LC709203F I2C (0x0B, reg 0x05); returns float volts
- `_read_light()` — GPIO3 ADC, 4-sample average
- `_read_accel()` — LIS3DH I2C (0x19); signed 12-bit x/y/z
- `http11_post()` — raw socket POST, HTTP/1.1; required for Azure
- `weather_desc()` — WMO code → string
- `sleep(ms)` — powers off NeoPixels, disconnects WiFi, calls `deepsleep()`
- Wake sequence: command poll → weather → telemetry → IoT POST → display → NeoPixels

### src/config.py
Loads `config.json` from device filesystem. All keys become `cfg` attributes.
`sleep_interval` can be modified at runtime by `apply_command()`.

### src/command_client.py
- `poll_command(base_url, token, device_id)` → dict or None
- `ack_command(base_url, token, command_id, device_id)` → bool
- `apply_command(cmd, cfg)` → current sleep_interval

GET uses `urequests` (HTTP/1.0 fine for reads).
POST (ack) uses raw HTTP/1.1 socket (Azure rejects HTTP/1.0 POSTs).

### src/display.py
- `EPD` class wrapping SSD1680 over SPI2 (MOSI=35, SCK=36, CS=8, DC=7, RST=6, BUSY=5)
- 296×128 px, 1-bit B/W framebuf (4736 bytes)
- `show_lines(lines, title=None)` — clear + render text list + full refresh (~1s)
- `power_off()` — SSD1680 deep sleep (call before `machine.deepsleep()`)

### dev/diag.py
Hardware diagnostics. Assumes WiFi connected. I2C scan + all sensors every 60s, no deep sleep.

### dev/neopixel_test.py
NeoPixel effect cycle. Press CTRL+C to stop and power off pixels.

---

## Config fields

| Key | Type | Notes |
|-----|------|-------|
| `wifi_ssid` | string | |
| `wifi_pass` | string | |
| `device_id` | string | `"magtag"` |
| `lat` | float | Decimal degrees |
| `lon` | float | Decimal degrees |
| `ele` | integer | Metres |
| `utc_offset` | integer | Hours; updated from ip-api at runtime |
| `sleep_interval` | integer | Seconds; default 300; updated by command |
| `iot_server_url` | string | `http://` base URL |
| `iot_bearer_token` | string | Static Bearer token |
| `github_user` | string | OTA repo owner |
| `github_repo` | string | OTA repo name |
| `github_branch` | string | OTA branch (default `"main"`) |
| `github_token` | string | GitHub PAT for private repo OTA |

---

## Deploy workflow

### Prerequisites
```
pip install mpremote esptool
```

### Firmware flash
```cmd
esptool --chip esp32s2 --port COM3 --baud 460800 erase-flash
esptool --chip esp32s2 --port COM3 --baud 460800 write-flash -z 0x1000 ESP32_GENERIC_S2-*.bin
```
Firmware: `ESP32_GENERIC_S2` from micropython.org/download/ESP32_GENERIC_S2/

### First-time setup
```cmd
mpremote connect COM3 cp ugit.py :ugit.py       # OTA library (one-time)
mpremote connect COM3 cp config.json :config.json
deploy COM3
```

### Subsequent deploys
```cmd
deploy [COM3]
```
Copies `boot.py`, `main.py`, `version.py`, `src/` directory.

---

## CI/CD (GitHub Actions)

| Workflow | Trigger | Action |
|----------|---------|--------|
| `deploy.yml` | Push to `main` | Creates versioned GitHub Release with release notes |
| `preview.yml` | PR to `main` | Python syntax validation |
| `claude.yml` | `@claude` in issue/PR | Interactive Claude Code assistance |

---

## OTA design (dual-image rollback)

`ugit.pull_all()` overwrites files in place from the GitHub repo. To add rollback:

1. **Backup phase**: Before calling `ugit`, snapshot `boot.py`, `main.py`, and all `src/*.py` files to `.bak` copies.
2. **Pull phase**: `ugit.pull_all()` — may overwrite any tracked file.
3. **On success**: Remove `.bak` files, `machine.reset()` to run new firmware.
4. **On exception**: Restore all `.bak` files, remove backups, log `ota_failed`, fall through to sleep.

This gives "dual-image" semantics — the device always has a known-good version to fall back to.

`ugit.py` is NOT in this repo and must be deployed to the device once manually.
Download: https://github.com/turfptax/ugit

---

## Known gotchas

1. **HTTP/1.0 Azure rejection** — `urequests` sends HTTP/1.0. All POST requests (IoT ingest, command ack) use `http11_post()` raw socket. GET requests (Open-Meteo, ip-api, command polling) use `urequests.get()`.

2. **Never call `machine.deepsleep()` directly** — always use `sleep()` (main.py) or `_boot_sleep()` (boot.py). Direct calls skip WiFi disconnect, causing watchdog double-log on next wake.

3. **LC709203F battery gauge** — uses SMBus PEC (CRC-8). We read raw bytes and ignore the CRC byte. If `batt_v` is always 0.0, run `dev/diag.py` and check that 0x0B appears in the I2C scan. The gauge may need initial programming with the battery capacity register.

4. **SSD1680 BUSY pin** — HIGH means busy. `_wait_busy()` polls until LOW. Timeout is 10s. If display doesn't refresh, check RST is wired correctly and that SPI2 is being used (not SPI1 which has different default pins on ESP32-S2).

5. **NeoPixel power rail** — GPIO21 must be HIGH before writing and LOW before sleep. If NeoPixels are unresponsive, check GPIO21 state first.

6. **ESP32-S2 ADC2 unavailable with WiFi** — buttons on GPIO11-15 are ADC2 channels; do not try to read them as ADC while WiFi is active. Digital GPIO reads (for buttons) work fine.

7. **`esp32.raw_temperature()`** — returns raw ADC counts on ESP32-S2, not calibrated Fahrenheit. Stored as `cpu_temp_f` for consistency with ESP32 payload schema; treat as relative indicator only.

8. **MicroPython syntax** — no f-strings, no walrus operator (``:=``), no `match/case`, no type annotations. Use `.format()`, standard `if/elif`, `try/except`.

---

## Open items

- **LC709203F initial programming** — the gauge IC may need the battery design capacity register (0x0B) written once before accurate readings. Current code reads register 0x05 only.
- **Button wake from deep sleep** — `machine.wake_on_ext1()` with GPIO11/12/14/15 can wake the device from deep sleep for interactive mode. Not yet implemented.
- **Grayscale display** — SSD1680 supports 4 gray levels by writing both BW and Red RAM. Current driver is 1-bit B/W only.
- **Display partial refresh** — SSD1680 supports partial refresh for faster updates without full screen flash. Not yet implemented.
- **HTTPS** — all external calls use plain HTTP. TLS on MicroPython is possible but memory-intensive (~50KB heap for mbedTLS).
