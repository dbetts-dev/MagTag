# Interface Contract — MagTag Firmware ↔ External Services

Defines every API boundary this firmware touches. Implement against this document without reading source.

---

## 1. IoT Server — Telemetry Ingest

### Endpoint
```
POST http://<IOT_SERVER_HOST>/ingest
```

### Auth
```
Authorization: Bearer <iot_bearer_token>
```

### Protocol
Raw HTTP/1.1 over TCP port 80 (hand-rolled socket — `urequests` sends HTTP/1.0 which Azure rejects).

### Request Payload

```json
{
  "device_id":     "magtag",
  "temperature_f": 72,
  "weathercode":   2,
  "weather":       "Partly Cloudy",
  "lat":           40.7128,
  "lon":           -74.0060,
  "ele":           10,
  "rssi":          -65,
  "cpu_temp_f":    120,
  "batt_v":        3.92,
  "batt_status":   "nominal",
  "light":         1800,
  "accel_x":       -12,
  "accel_y":       4,
  "accel_z":       1005,
  "mem_free":      98304,
  "mem_alloc":     45056,
  "fs_total_kb":   2048,
  "fs_free_kb":    1800,
  "reset_cause":   3
}
```

#### Field Reference

| Field | Type | Source | Notes |
|-------|------|--------|-------|
| `device_id` | string | `config.json` | Always `"magtag"` for this board |
| `temperature_f` | integer | Open-Meteo API | Current ambient temperature in Fahrenheit |
| `weathercode` | integer | Open-Meteo API | WMO Weather Interpretation Code |
| `weather` | string | derived | Human-readable from `weather_desc(weathercode)` |
| `lat` | float | `config.json` | Decimal degrees |
| `lon` | float | `config.json` | Decimal degrees |
| `ele` | integer | `config.json` | Elevation in metres |
| `rssi` | integer | WiFi driver | Signal strength dBm; 0 if disconnected |
| `cpu_temp_f` | integer | `esp32.raw_temperature()` | Raw ADC value from ESP32-S2 internal sensor; not calibrated |
| `batt_v` | float | LC709203F I2C (0x0B) | Battery voltage in volts; 0.0 on read error |
| `batt_status` | string | derived | `floating / LOW / depleted / nominal / charging` |
| `light` | integer | GPIO3 ADC (4-sample avg) | Ambient light level (raw ADC 0–4095); 0 on error |
| `accel_x` | integer | LIS3DH I2C (0x19) | Signed 12-bit acceleration; 0 on error |
| `accel_y` | integer | LIS3DH I2C (0x19) | Signed 12-bit acceleration; 0 on error |
| `accel_z` | integer | LIS3DH I2C (0x19) | Signed 12-bit acceleration; ~1000 when flat |
| `mem_free` | integer | `gc.mem_free()` | Free heap bytes |
| `mem_alloc` | integer | `gc.mem_alloc()` | Allocated heap bytes |
| `fs_total_kb` | integer | `uos.statvfs('/')` | Total filesystem KB; 0 on error |
| `fs_free_kb` | integer | `uos.statvfs('/')` | Free filesystem KB; 0 on error |
| `reset_cause` | integer | `machine.reset_cause()` | MicroPython reset cause code |

### Expected Response

Firmware reads first 64 bytes, parses HTTP status from second whitespace token.

| Status | Firmware behaviour |
|--------|-------------------|
| 200 / 202 | Logs success, green NeoPixel flash × 3 |
| Other | Logged; red NeoPixel flash × 2 |
| Connection error | Exception caught, red flash × 2, fall through to sleep |

### Posting Frequency

One POST per wake cycle. Default interval: 300s (5 minutes). Configurable via `set_sleep_interval` command.

---

## 2. IoT Server — Command Protocol

### Poll
```
GET /command/pending?device_id=magtag
Authorization: Bearer <token>
```
Response when command available:
```json
{"command_id": "uuid", "command": "set_sleep_interval", "value": 60}
```
Response when queue empty: `{}`

### Ack
```
POST /command/ack   HTTP/1.1
Authorization: Bearer <token>
Content-Type: application/json

{"command_id": "uuid", "device_id": "magtag"}
```
Uses raw HTTP/1.1 socket (same as telemetry POST).

### Built-in Commands

| Command | value | Effect |
|---------|-------|--------|
| `set_sleep_interval` | integer (seconds) | Updates `cfg.sleep_interval` |
| `force_reboot` | — | `machine.reset()` immediately |
| `set_log_level` | string | Stub |
| `request_full_telemetry` | — | Stub |

### Wake-up sequence
```
poll_command → apply_command → ack_command → weather fetch → telemetry POST
```

---

## 3. Open-Meteo Weather API

```
GET http://api.open-meteo.com/v1/forecast
    ?latitude=<lat>&longitude=<lon>
    &current_weather=true&temperature_unit=fahrenheit
```

No auth required. Uses `urequests.get()` (HTTP/1.0 is fine for GETs).

Reads: `current_weather.temperature` (→ int) and `current_weather.weathercode` (→ int).

On error: NeoPixel amber flash × 2, telemetry posted with `temperature_f=0, weathercode=0`.

---

## 4. WMO Weather Code Mapping

| Code(s) | `weather` string |
|---------|-----------------|
| 0 | `Clear` |
| 1 | `Mainly Clear` |
| 2 | `Partly Cloudy` |
| 3 | `Overcast` |
| 45, 48 | `Fog` |
| 51–67 | `Drizzle/Rain` |
| 71–77 | `Snow` |
| 80–82 | `Showers` |
| 95–99 | `Thunderstorm` |
| other | `Unknown` |

---

## 5. Battery Status Mapping

| Voltage | `batt_status` |
|---------|---------------|
| < 1.0 V | `floating` |
| 1.0–3.29 V | `LOW` |
| 3.3–3.69 V | `depleted` |
| 3.7–3.99 V | `nominal` |
| ≥ 4.0 V | `charging` |

---

## 6. Reset Cause Codes

| Value | Meaning |
|-------|---------|
| 0 | Power-on reset |
| 1 | Hard reset |
| 2 | Watchdog reset |
| 3 | Wake from deep sleep (normal cycle) |
| 4 | Soft reset |

---

## 7. ip-api.com UTC Offset

```
GET http://ip-api.com/json/?fields=offset
```
Returns `{"offset": -18000}` (seconds). Boot converts to integer hours (`// 3600`).
Fallback: `cfg.utc_offset` from `config.json`.

---

## 8. Versioning

No version field in telemetry payload. `device_id = "magtag"` identifies hardware.
New optional fields may be added without coordination. Removing or renaming fields requires coordinated update.

---

## Delta from ESP32 (esp32-IoT) contract

New fields added to telemetry payload:

| Field | Notes |
|-------|-------|
| `light` | Photocell ADC — not present in ESP32 payload |
| `accel_x/y/z` | LIS3DH — not present in ESP32 payload |

Changed fields:

| Field | ESP32 | MagTag |
|-------|-------|--------|
| `device_id` | `"feather-v2"` | `"magtag"` |
| `batt_v` | GPIO35 ADC divider | LC709203F I2C fuel gauge |

Server is schema-flexible (stores any JSON dict) — no server changes required.
