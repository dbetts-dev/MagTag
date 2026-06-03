import machine, network, time, ntptime, urequests, usocket, gc, json

# ---------------------------------------------------------------------------
# Sleep wrapper — always use this, never call machine.deepsleep() directly.
# Disconnecting WiFi before sleep prevents the watchdog from firing on the
# next wake and causing a double-log cycle.
# ---------------------------------------------------------------------------
def _boot_sleep(ms=None):
    from src.config import cfg
    interval_ms = ms if ms is not None else getattr(cfg, 'sleep_interval', 300) * 1000
    try:
        w = network.WLAN(network.STA_IF)
        w.disconnect()
        w.active(False)
    except Exception:
        pass
    time.sleep(0.5)
    machine.deepsleep(interval_ms)

# ---------------------------------------------------------------------------
# Load config
# ---------------------------------------------------------------------------
try:
    from src.config import cfg
except Exception as e:
    print('Config load failed:', e)
    machine.deepsleep(300_000)

# ---------------------------------------------------------------------------
# Version banner
# ---------------------------------------------------------------------------
try:
    from version import VERSION, BUILD
    print('boot: v{} {}'.format(VERSION, BUILD))
except Exception:
    print('boot: version unknown')

# ---------------------------------------------------------------------------
# Raw HTTP/1.1 POST (urequests sends HTTP/1.0 which Azure rejects)
# ---------------------------------------------------------------------------
def _http11_post(host, path, token, body):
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
# Timestamp helper
# ---------------------------------------------------------------------------
def _ts():
    t = time.localtime(time.time() + cfg.utc_offset * 3600)
    return '{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}'.format(
        t[0], t[1], t[2], t[3], t[4], t[5])

# ---------------------------------------------------------------------------
# Structured event logger → IoT ingest
# ---------------------------------------------------------------------------
def _log_event(event, extra=None):
    try:
        host = cfg.iot_server_url.split('//')[1].split('/')[0]
        data = {'event': event, 'node_id': cfg.device_id, 'timestamp': _ts()}
        if extra:
            for k, v in extra.items():
                data[k] = v
        _http11_post(host, '/ingest', cfg.iot_bearer_token, json.dumps(data))
        gc.collect()
    except Exception as e:
        print('log_event failed:', e)

# ---------------------------------------------------------------------------
# WiFi connect
# ---------------------------------------------------------------------------
wlan = network.WLAN(network.STA_IF)
wlan.active(True)
if not wlan.isconnected():
    wlan.connect(cfg.wifi_ssid, cfg.wifi_pass)
    timeout = 10
    while not wlan.isconnected() and timeout > 0:
        time.sleep(0.5)
        timeout -= 1

if not wlan.isconnected():
    print('WiFi failed')
    _log_event('wifi_failed')
    _boot_sleep()

print('WiFi:', wlan.ifconfig()[0])

# ---------------------------------------------------------------------------
# NTP sync
# ---------------------------------------------------------------------------
try:
    before = time.time()
    ntptime.settime()
    after  = time.time()
    print('NTP synced, RTC drift: {}s'.format(after - before))
except Exception as e:
    print('NTP failed - using RTC:', e)

# Resolve UTC offset from IP geolocation; fall back to cfg.utc_offset
try:
    r = urequests.get('http://ip-api.com/json/?fields=offset')
    tz = r.json()
    r.close()
    del r
    cfg.utc_offset = tz['offset'] // 3600
    del tz
    gc.collect()
    print('UTC offset: {}h (from ip-api)'.format(cfg.utc_offset))
except Exception as e:
    print('UTC offset: {}h (fallback, lookup failed: {})'.format(cfg.utc_offset, e))

# ---------------------------------------------------------------------------
# Main application — weather, commands, telemetry, display
# ---------------------------------------------------------------------------
try:
    import main
except Exception as e:
    print('main crashed:', e)
    _log_event('main_crashed', {'error': str(e)})
    _boot_sleep()

# ---------------------------------------------------------------------------
# OTA — GitHub-based update via ugit, with backup/restore (dual-image)
#
# Before pulling, critical files are snapshotted to .bak copies.
# If ugit raises an exception mid-pull, the backups are restored so the
# device always wakes with a known-good firmware.
# On a successful pull the backups are removed and the device resets.
# ---------------------------------------------------------------------------
CRITICAL_FILES = [
    'boot.py', 'main.py',
    'src/config.py', 'src/command_client.py', 'src/display.py',
]

def _ota_backup():
    import uos
    saved = []
    for f in CRITICAL_FILES:
        try:
            with open(f, 'rb') as src, open(f + '.bak', 'wb') as dst:
                dst.write(src.read())
            saved.append(f)
        except Exception:
            pass
    return saved

def _ota_restore(saved):
    for f in saved:
        try:
            with open(f + '.bak', 'rb') as src, open(f, 'wb') as dst:
                dst.write(src.read())
            print('OTA: restored', f)
        except Exception as e:
            print('OTA: restore failed for', f, e)

def _ota_clean(saved):
    import uos
    for f in saved:
        try:
            uos.remove(f + '.bak')
        except Exception:
            pass

try:
    ota_cfg = json.dumps({
        'user':   cfg.github_user,
        'repo':   cfg.github_repo,
        'branch': cfg.github_branch,
        'token':  cfg.github_token
    })
    with open('OTA.json', 'w') as f:
        f.write(ota_cfg)
    del ota_cfg
    gc.collect()

    import ugit
    ugit.wificonnect(isconnected=True)

    backed_up = _ota_backup()
    try:
        changed = ugit.pull_all(isconnected=True, reset_after=False)
        _ota_clean(backed_up)
        if changed:
            print(_ts(), 'OTA applied, resetting')
            _log_event('ota_applied')
            machine.reset()
        else:
            print(_ts(), 'OTA: firmware up to date')
    except Exception as e:
        print(_ts(), 'OTA pull failed, restoring:', e)
        _ota_restore(backed_up)
        _ota_clean(backed_up)
        _log_event('ota_failed', {'error': str(e)})

    try:
        import uos
        uos.remove('OTA.json')
    except Exception:
        pass

except Exception as e:
    print(_ts(), 'OTA setup failed:', e)
    try:
        import uos
        uos.remove('OTA.json')
    except Exception:
        pass
    _log_event('ota_failed', {'error': str(e)})

# ---------------------------------------------------------------------------
# Deep sleep — interval set by config or last set_sleep_interval command
# ---------------------------------------------------------------------------
print(_ts(), 'Sleeping {}s...'.format(getattr(cfg, 'sleep_interval', 300)))
_boot_sleep()
