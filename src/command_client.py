# command_client.py — IoT server command poll / ack for MagTag
#
# Uses urequests.get() for polling (HTTP/1.0 is fine for GET).
# Uses a raw HTTP/1.1 socket for POST /command/ack — same approach as
# the main telemetry POST, because Azure Container Apps rejects HTTP/1.0 POSTs.

import usocket
import urequests
import ujson
import gc


# ---------------------------------------------------------------------------
# Raw HTTP/1.1 POST helper (mirrors main.py's http11_post)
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
# Public API
# ---------------------------------------------------------------------------

def poll_command(base_url, token, device_id):
    """Poll GET /command/pending for the next unacknowledged command.

    Returns a dict {command_id, command, value} if one is waiting,
    or None if the queue is empty or on network error.
    """
    url = base_url.rstrip('/') + '/command/pending?device_id=' + device_id
    headers = {'Authorization': 'Bearer ' + token}
    try:
        r = urequests.get(url, headers=headers)
        if r.status_code == 200:
            data = r.json()
            r.close()
            del r
            gc.collect()
            return data if data else None   # server returns {} when queue empty
        r.close()
    except Exception as e:
        print('poll_command error:', e)
    return None


def ack_command(base_url, token, command_id, device_id):
    """POST /command/ack to acknowledge a command has been applied.

    Returns True on HTTP 200, False otherwise.
    """
    try:
        host = base_url.split('//')[1].split('/')[0]
        body = ujson.dumps({'command_id': command_id, 'device_id': device_id})
        status = _http11_post(host, '/command/ack', token, body)
        gc.collect()
        return status == 200
    except Exception as e:
        print('ack_command error:', e)
    return False


def apply_command(cmd, cfg):
    """Apply a command dict to the running config.

    Modifies cfg attributes in place and returns the (possibly updated)
    sleep interval in seconds.

    Supported commands:
      set_sleep_interval  value=<seconds int>   update cfg.sleep_interval
      force_reboot        (no value)             machine.reset() after ack
      set_log_level       value=<string>         stub — wire to your logger
      request_full_telemetry  (no value)         stub — set a flag if needed
    """
    command = cmd.get('command', '')
    value   = cmd.get('value')

    if command == 'set_sleep_interval':
        try:
            cfg.sleep_interval = int(value)
            print('command: sleep_interval ->', cfg.sleep_interval, 's')
        except Exception as e:
            print('set_sleep_interval bad value:', e)

    elif command == 'force_reboot':
        import machine
        machine.reset()  # reset happens immediately; ack won't be sent

    elif command == 'set_log_level':
        print('command: set_log_level ->', value)   # stub

    elif command == 'request_full_telemetry':
        pass   # stub — set a module-level flag in main if needed

    else:
        print('command: unknown ->', command)

    return getattr(cfg, 'sleep_interval', 300)
