# dev/neopixel_test.py — MagTag NeoPixel visual effects test
#
# Cycles through effects: rainbow, fire, breathe, color wipe, police strobe.
# Press CTRL+C to stop and power off the NeoPixels.

import time
from machine import Pin
from neopixel import NeoPixel

NP_PWR = Pin(21, Pin.OUT)
NP_PWR(1)
np = NeoPixel(Pin(1), 4)

def wheel(pos):
    """0-255 position on color wheel → (r, g, b)."""
    pos = pos % 256
    if pos < 85:
        return (255 - pos * 3, pos * 3, 0)
    elif pos < 170:
        pos -= 85
        return (0, 255 - pos * 3, pos * 3)
    else:
        pos -= 170
        return (pos * 3, 0, 255 - pos * 3)

def rainbow(cycles=2, delay=20):
    for _ in range(cycles):
        for j in range(256):
            for i in range(4):
                np[i] = wheel((i * 64 + j) % 256)
            np.write()
            time.sleep_ms(delay)

def fire(cycles=60, delay=50):
    import urandom as r
    for _ in range(cycles):
        for i in range(4):
            heat = r.randint(100, 255)
            np[i] = (heat, heat // 4, 0)
        np.write()
        time.sleep_ms(delay)

def breathe(color=(0, 0, 80), steps=50, delay=20):
    r, g, b = color
    for _ in range(3):
        for v in range(steps):
            f = v / steps
            np.fill((int(r*f), int(g*f), int(b*f)))
            np.write(); time.sleep_ms(delay)
        for v in range(steps, 0, -1):
            f = v / steps
            np.fill((int(r*f), int(g*f), int(b*f)))
            np.write(); time.sleep_ms(delay)

def color_wipe(color, delay=80):
    for i in range(4):
        np[i] = color
        np.write()
        time.sleep_ms(delay)
    time.sleep_ms(200)
    for i in range(4):
        np[i] = (0, 0, 0)
        np.write()
        time.sleep_ms(delay)

def police_strobe(cycles=10, delay=60):
    for _ in range(cycles):
        np.fill((255, 0, 0)); np.write(); time.sleep_ms(delay)
        np.fill((0, 0, 0));   np.write(); time.sleep_ms(delay)
        np.fill((0, 0, 255)); np.write(); time.sleep_ms(delay)
        np.fill((0, 0, 0));   np.write(); time.sleep_ms(delay)

try:
    while True:
        print('Rainbow...');      rainbow()
        print('Fire...');         fire()
        print('Breathe (blue)...'); breathe()
        print('Color wipe...');
        for c in [(255,0,0),(0,255,0),(0,0,255),(255,255,0)]:
            color_wipe(c)
        print('Police strobe...');  police_strobe()
except KeyboardInterrupt:
    pass
finally:
    np.fill((0, 0, 0))
    np.write()
    NP_PWR(0)
    print('NeoPixels off.')
