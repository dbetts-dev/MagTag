# dev/diag.py — MagTag hardware diagnostics
#
# Run AFTER boot.py has connected WiFi.
# Logs battery, light, accel, CPU temp, RSSI, memory, and filesystem
# stats every 60 seconds. Does NOT call deepsleep — intended for bench
# monitoring over USB. Press CTRL+C to stop.
#
# Also scans both I2C buses and reports found addresses.
# Expected devices: 0x0B (LC709203F battery gauge), 0x19 (LIS3DH accel)

import gc, time, esp32, uos
from machine import Pin, ADC, I2C

def i2c_scan():
    i2c = I2C(1, sda=Pin(33), scl=Pin(34), freq=100_000)
    devices = i2c.scan()
    if devices:
        print('I2C devices:', ['0x{:02X}'.format(d) for d in devices])
    else:
        print('I2C: no devices found')
    return devices

def read_batt_v():
    try:
        i2c = I2C(1, sda=Pin(33), scl=Pin(34), freq=100_000)
        i2c.writeto_mem(0x0B, 0x15, bytes([0x02, 0x00]))
        time.sleep_ms(5)
        data = i2c.readfrom_mem(0x0B, 0x05, 3)
        mv = data[0] | (data[1] << 8)
        return round(mv / 1000.0, 2)
    except Exception as e:
        return 0.0

def read_light():
    try:
        adc = ADC(Pin(3))
        adc.atten(ADC.ATTN_11DB)
        return sum(adc.read() for _ in range(4)) // 4
    except Exception:
        return 0

def read_accel():
    try:
        i2c = I2C(1, sda=Pin(33), scl=Pin(34), freq=400_000)
        i2c.writeto_mem(0x19, 0x20, bytes([0x27]))
        time.sleep_ms(10)
        raw = i2c.readfrom_mem(0x19, 0x28 | 0x80, 6)
        x = (raw[1] << 8 | raw[0]) >> 4
        y = (raw[3] << 8 | raw[2]) >> 4
        z = (raw[5] << 8 | raw[4]) >> 4
        if x >= 2048: x -= 4096
        if y >= 2048: y -= 4096
        if z >= 2048: z -= 4096
        return x, y, z
    except Exception as e:
        print('accel error:', e)
        return 0, 0, 0

def read_cpu_temp():
    try:
        return esp32.raw_temperature()
    except Exception:
        return 0

import network
wlan = network.WLAN(network.STA_IF)

print('=== MagTag Diagnostics ===')
print('Press CTRL+C to stop\n')

i2c_scan()

n = 0
while True:
    n += 1
    batt_v = read_batt_v()
    light  = read_light()
    ax, ay, az = read_accel()
    cpu_t  = read_cpu_temp()
    rssi   = wlan.status('rssi') if wlan.isconnected() else 0

    try:
        fs = uos.statvfs('/')
        bs = fs[0]
        fs_free_kb  = (fs[3] * bs) // 1024
        fs_total_kb = (fs[2] * bs) // 1024
    except Exception:
        fs_free_kb = fs_total_kb = 0

    gc.collect()

    print('[{}] batt={:.2f}V  light={}  accel={}/{}/{}  cpu_raw={}  rssi={}dBm  '
          'mem_free={}B  fs={}/{}KB'.format(
        n, batt_v, light, ax, ay, az, cpu_t, rssi,
        gc.mem_free(), fs_free_kb, fs_total_kb))

    time.sleep(60)
