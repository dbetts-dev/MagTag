import urequests, gc, time, usocket, esp32, uos
from machine import Pin, ADC, I2C, deepsleep, reset_cause
import network
from neopixel import NeoPixel
from src.config import cfg
from src.command_client import poll_command, ack_command, apply_command

# ---------------------------------------------------------------------------
# NeoPixel setup — 4 side-emitting pixels, GPIO1 data, GPIO21 power enable
# Must power on before first write; power off before deep sleep.
# ---------------------------------------------------------------------------
_NP_PWR = Pin(21, Pin.OUT)
_NP_PWR(1)                              # enable NeoPixel power rail
_np = NeoPixel(Pin(1), 4)

def np_set(r, g, b):
    for i in range(4):
        _np[i] = (r, g, b)
    _np.write()

def np_flash(r, g, b, count=1, on_ms=80):
    """Flash all 4 NeoPixels count times then leave them off."""
    for _ in range(count):
        np_set(r, g, b)
        time.sleep_ms(on_ms)
        np_set(0, 0, 0)
        time.sleep_ms(on_ms)

def np_off():
    np_set(0, 0, 0)
    _NP_PWR(0)   # cut NeoPixel power rail before sleep

# ---------------------------------------------------------------------------
# Battery — LC709203F fuel gauge IC (I2C 0x0B, SDA=33, SCL=34)
#
# Register 0x05 = Cell Voltage (mV, 16-bit + CRC byte).
# The IC uses SMBus protocol with PEC; we read the raw 16-bit word and
# ignore the CRC byte.  On failure returns (0.0, 'floating').
#
# NOTE: If your unit always returns 0.0 verify I2C address 0x0B is
# present: run dev/diag.py and check the I2C scan output.
# ---------------------------------------------------------------------------
def _read_batt_gauge():
    try:
        i2c = I2C(1, sda=Pin(33), scl=Pin(34), freq=100_000)
        # Wake from sleep: Power Mode register 0x15 = 0x0002 (operational)
        i2c.writeto_mem(0x0B, 0x15, bytes([0x02, 0x00]))
        time.sleep_ms(5)
        # Cell Voltage register 0x05: [volt_lo, volt_hi, crc]
        data = i2c.readfrom_mem(0x0B, 0x05, 3)
        mv = data[0] | (data[1] << 8)
        return round(mv / 1000.0, 2)
    except Exception:
        return 0.0

def batt_status(v):
    if v < 1.0:   return 'floating'
    elif v < 3.3: return 'LOW'
    elif v < 3.7: return 'depleted'
    elif v < 4.0: return 'nominal'
    else:         return 'charging'

# ---------------------------------------------------------------------------
# Light sensor — photocell on GPIO3 / ADC1 channel 2
# ---------------------------------------------------------------------------
def _read_light():
    try:
        adc = ADC(Pin(3))
        adc.atten(ADC.ATTN_11DB)
        return sum(adc.read() for _ in range(4)) // 4
    except Exception:
        return 0

# ---------------------------------------------------------------------------
# Accelerometer — LIS3DH at I2C 0x19 (SA0=high), SDA=33, SCL=34
# Returns (x, y, z) as signed 12-bit integers (±2g range by default).
# ---------------------------------------------------------------------------
def _read_accel():
    try:
        i2c = I2C(1, sda=Pin(33), scl=Pin(34), freq=400_000)
        # CTRL_REG1 (0x20): ODR=10Hz, all axes enabled → 0x27
        i2c.writeto_mem(0x19, 0x20, bytes([0x27]))
        time.sleep_ms(10)
        # Read 6 bytes from OUT_X_L (0x28) with auto-increment flag (|0x80)
        raw = i2c.readfrom_mem(0x19, 0x28 | 0x80, 6)
        x = (raw[1] << 8 | raw[0]) >> 4
        y = (raw[3] << 8 | raw[2]) >> 4
        z = (raw[5] << 8 | raw[4]) >> 4
        # Sign-extend 12-bit values
        if x >= 2048: x -= 4096
        if y >= 2048: y -= 4096
        if z >= 2048: z -= 4096
        return x, y, z
    except Exception:
        return 0, 0, 0

# ---------------------------------------------------------------------------
# Raw HTTP/1.1 POST — urequests sends HTTP/1.0 which Azure rejects
# ---------------------------------------------------------------------------
def http11_post(host, path, token, body):
    addr = usocket.getaddrinfo(host, 80)[0][-1]
    s = usocket.socket()
    s.connect(addr)
    s.write(b'POST ' + path.encode() + b' HTTP/1.1\r\n')
    s.write(('Host: ' + host + '\r\n').encode())
    s.write(('Authorization: Bearer ' + token + '\r\n').encode())
    s.write(b'Content-Type: application/json\r\n')
    s.write(('Content-Length: ' + str(len(body)) + '\r\n').encode())
    s.write(b'Connection: close\r\n\r\n')
    s.write(body.encode())
    status = int(s.read(64).split(b' ')[1])
    s.close()
    return status

# ---------------------------------------------------------------------------
# WMO weather code → human-readable string (matches ESP32 contract)
# ---------------------------------------------------------------------------
def weather_desc(code):
    if code == 0:             return 'Clear'
    elif code == 1:           return 'Mainly Clear'
    elif code == 2:           return 'Partly Cloudy'
    elif code == 3:           return 'Overcast'
    elif code in (45, 48):    return 'Fog'
    elif 51 <= code <= 67:    return 'Drizzle/Rain'
    elif 71 <= code <= 77:    return 'Snow'
    elif 80 <= code <= 82:    return 'Showers'
    elif 95 <= code <= 99:    return 'Thunderstorm'
    return 'Unknown'

# ---------------------------------------------------------------------------
# Timestamp helper
# ---------------------------------------------------------------------------
def ts():
    t = time.localtime(time.time() + cfg.utc_offset * 3600)
    return '{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}'.format(
        t[0], t[1], t[2], t[3], t[4], t[5])

# ---------------------------------------------------------------------------
# Clean WiFi shutdown before deepsleep
# ---------------------------------------------------------------------------
def sleep(ms=None):
    np_off()
    wlan.disconnect()
    wlan.active(False)
    time.sleep(0.5)
    interval = ms if ms is not None else getattr(cfg, 'sleep_interval', 300) * 1000
    deepsleep(interval)

# ---------------------------------------------------------------------------
# Wait for WiFi from boot.py
# ---------------------------------------------------------------------------
wlan = network.WLAN(network.STA_IF)
timeout = 20
while not wlan.isconnected() and timeout > 0:
    time.sleep(0.5)
    timeout -= 1

if not wlan.isconnected():
    print(ts(), 'WiFi timeout')
    np_flash(255, 0, 0, 1)   # red = error
    sleep()

print(ts(), 'IP:', wlan.ifconfig()[0])
gc.collect()

# ---------------------------------------------------------------------------
# Step 1 — Poll IoT server for pending commands, apply, ack
# ---------------------------------------------------------------------------
try:
    cmd = poll_command(cfg.iot_server_url, cfg.iot_bearer_token, cfg.device_id)
    if cmd:
        print(ts(), 'Command:', cmd.get('command'), cmd.get('value'))
        apply_command(cmd, cfg)
        ok = ack_command(cfg.iot_server_url, cfg.iot_bearer_token,
                         cmd['command_id'], cfg.device_id)
        print(ts(), 'Ack:', 'ok' if ok else 'failed')
        gc.collect()
    else:
        print(ts(), 'No pending commands')
except Exception as e:
    print(ts(), 'Command poll error:', e)

# ---------------------------------------------------------------------------
# Step 2 — Fetch weather from Open-Meteo
# ---------------------------------------------------------------------------
temp_f = 0
wcode  = 0
try:
    url = ('http://api.open-meteo.com/v1/forecast'
           '?latitude={}&longitude={}'
           '&current_weather=true&temperature_unit=fahrenheit').format(
        cfg.lat, cfg.lon)
    r = urequests.get(url)
    data = r.json()
    r.close()
    del r
    gc.collect()
    temp_f = int(data['current_weather']['temperature'])
    wcode  = int(data['current_weather']['weathercode'])
    del data
    gc.collect()
    print(ts(), 'Weather:', temp_f, 'F', weather_desc(wcode))
except Exception as e:
    print(ts(), 'Weather error:', e)
    np_flash(255, 80, 0, 2)   # amber = weather fetch failed, continuing
    # do not sleep — still post telemetry with zeros

# ---------------------------------------------------------------------------
# Step 3 — Collect device telemetry
# ---------------------------------------------------------------------------
rssi = wlan.status('rssi') if wlan.isconnected() else 0

try:
    cpu_temp_f = esp32.raw_temperature()
except Exception:
    cpu_temp_f = 0

batt_v  = _read_batt_gauge()
batt_s  = batt_status(batt_v)
light   = _read_light()
ax, ay, az = _read_accel()

mem_free  = gc.mem_free()
mem_alloc = gc.mem_alloc()
rc        = reset_cause()

try:
    fs = uos.statvfs('/')
    bs = fs[0]
    fs_total_kb = (fs[2] * bs) // 1024
    fs_free_kb  = (fs[3] * bs) // 1024
except Exception:
    fs_total_kb = 0
    fs_free_kb  = 0

# ---------------------------------------------------------------------------
# Step 4 — POST telemetry to IoT server
# ---------------------------------------------------------------------------
iot_ok = False
try:
    host = cfg.iot_server_url.split('//')[1].split('/')[0]
    payload = (
        '{{"device_id": "{}", '
        '"temperature_f": {}, "weathercode": {}, "weather": "{}", '
        '"lat": {}, "lon": {}, "ele": {}, '
        '"rssi": {}, "cpu_temp_f": {}, '
        '"batt_v": {}, "batt_status": "{}", '
        '"light": {}, '
        '"accel_x": {}, "accel_y": {}, "accel_z": {}, '
        '"mem_free": {}, "mem_alloc": {}, '
        '"fs_total_kb": {}, "fs_free_kb": {}, "reset_cause": {}}}'
    ).format(
        cfg.device_id,
        temp_f, wcode, weather_desc(wcode),
        cfg.lat, cfg.lon, cfg.ele,
        rssi, cpu_temp_f,
        batt_v, batt_s,
        light,
        ax, ay, az,
        mem_free, mem_alloc,
        fs_total_kb, fs_free_kb, rc
    )
    status = http11_post(host, '/ingest', cfg.iot_bearer_token, payload)
    print(ts(), 'IoT POST:', status)
    iot_ok = (status in (200, 202))
    gc.collect()
except Exception as e:
    print(ts(), 'IoT POST error:', e)

# ---------------------------------------------------------------------------
# Step 5 — Update e-ink display
# ---------------------------------------------------------------------------
try:
    from src.display import EPD
    epd = EPD()
    epd.show_lines([
        ts(),
        'Temp: {}F  {}'.format(temp_f, weather_desc(wcode)[:12]),
        'Batt: {}V  {}'.format(batt_v, batt_s),
        'Light: {}  RSSI: {}'.format(light, rssi),
        'Accel: {}/{}/{}'.format(ax, ay, az),
        'Mem: {}K free'.format(mem_free // 1024),
        'IoT: {}'.format('ok' if iot_ok else 'err'),
    ], title='MagTag')
    epd.power_off()
    del epd
    gc.collect()
    print(ts(), 'Display updated')
except Exception as e:
    print(ts(), 'Display error:', e)

# ---------------------------------------------------------------------------
# Step 6 — NeoPixel status flash then power off before sleep
# ---------------------------------------------------------------------------
if iot_ok:
    np_flash(0, 50, 0, 3)   # green = success
else:
    np_flash(255, 0, 0, 2)  # red = IoT POST failed

np_off()

# boot.py handles deep sleep after this module returns
print(ts(), 'main done')
