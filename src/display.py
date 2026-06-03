# display.py — SSD1680 e-ink driver for Adafruit MagTag 2.9" 296x128 display
#
# MagTag 2025 Edition uses SSD1680 (replaces discontinued ILI0373).
# Requires MicroPython with framebuf support (all standard builds).
#
# Pin assignments (MagTag hardware — do not change):
#   SPI2   MOSI=35  SCK=36  (MISO not used)
#   CS=8   DC=7     RST=6   BUSY=5
#
# Display:  296 px wide (source)  x  128 px tall (gate)
# Buffer:   37 bytes * 128 rows = 4736 bytes (1-bit B/W)
#
# BUSY pin: HIGH = controller busy, LOW = ready.
# Typical full refresh time: ~1 second.

from machine import Pin, SPI
import framebuf
import time

# --- Hardware constants -------------------------------------------------------

WIDTH  = 296
HEIGHT = 128

_MOSI = 35
_SCK  = 36
_CS   = 8
_DC   = 7
_RST  = 6
_BUSY = 5

# SSD1680 command bytes
_SW_RESET          = 0x12
_DRIVER_OUTPUT     = 0x01
_DATA_ENTRY_MODE   = 0x11
_SET_RAM_X         = 0x44
_SET_RAM_Y         = 0x45
_BORDER_WAVEFORM   = 0x3C
_TEMP_SENSOR_SEL   = 0x18
_DISP_UPDATE_CTRL1 = 0x21
_DISP_UPDATE_CTRL2 = 0x22
_WRITE_RAM_BW      = 0x24
_MASTER_ACTIVATE   = 0x20
_SET_RAM_X_ADDR    = 0x4E
_SET_RAM_Y_ADDR    = 0x4F


class EPD:
    """Minimal SSD1680 driver.  Use show_lines() for simple text output.

    All pixels default to WHITE (1).  BLACK is drawn with color=0 in text().
    """

    def __init__(self):
        self._spi  = SPI(2, baudrate=4_000_000, polarity=0, phase=0,
                         sck=Pin(_SCK), mosi=Pin(_MOSI))
        self._cs   = Pin(_CS,   Pin.OUT, value=1)
        self._dc   = Pin(_DC,   Pin.OUT, value=0)
        self._rst  = Pin(_RST,  Pin.OUT, value=1)
        self._busy = Pin(_BUSY, Pin.IN)
        # 1-bit framebuffer — MONO_HLSB: each byte holds 8 horizontal pixels,
        # MSB is the leftmost pixel.
        self._buf  = bytearray(WIDTH * HEIGHT // 8)
        self._fb   = framebuf.FrameBuffer(self._buf, WIDTH, HEIGHT,
                                          framebuf.MONO_HLSB)
        self._reset()
        self._init_display()

    # ------------------------------------------------------------------
    # Low-level helpers
    # ------------------------------------------------------------------

    def _reset(self):
        self._rst(0)
        time.sleep_ms(20)
        self._rst(1)
        time.sleep_ms(20)
        self._wait_busy()

    def _wait_busy(self, timeout_ms=10_000):
        t = timeout_ms
        while self._busy.value() == 1 and t > 0:
            time.sleep_ms(10)
            t -= 10
        if t <= 0:
            print('EPD: busy timeout')

    def _cmd(self, cmd, *data):
        """Send a command byte, then optional data bytes."""
        self._dc(0)
        self._cs(0)
        self._spi.write(bytes([cmd]))
        self._cs(1)
        if data:
            self._dc(1)
            self._cs(0)
            self._spi.write(bytes(data))
            self._cs(1)

    def _set_cursor(self, x, y):
        """Set RAM address counter before writing pixel data."""
        self._cmd(_SET_RAM_X_ADDR, x >> 3)                       # X in bytes
        self._cmd(_SET_RAM_Y_ADDR, y & 0xFF, (y >> 8) & 0x01)   # Y in lines

    # ------------------------------------------------------------------
    # Initialisation sequence
    # ------------------------------------------------------------------

    def _init_display(self):
        self._cmd(_SW_RESET)                          # software reset
        self._wait_busy()

        # Driver Output Control: 128 gate lines (height-1 = 0x7F), scan down
        self._cmd(_DRIVER_OUTPUT, 0x7F, 0x00, 0x00)

        # Data Entry Mode: X+, Y+ (left-to-right, top-to-bottom)
        self._cmd(_DATA_ENTRY_MODE, 0x03)

        # Set RAM X window: byte 0x00 to 0x24 (37 bytes = 296 pixels)
        self._cmd(_SET_RAM_X, 0x00, (WIDTH // 8) - 1)

        # Set RAM Y window: line 0 to 127
        self._cmd(_SET_RAM_Y,
                  0x00, 0x00,                # start Y = 0
                  (HEIGHT - 1) & 0xFF, 0x00) # end Y = 127

        # Border waveform: follow LUT table
        self._cmd(_BORDER_WAVEFORM, 0x05)

        # Temperature sensor: use internal sensor
        self._cmd(_TEMP_SENSOR_SEL, 0x80)

        # Display update control: enable clock / analog during sequence
        self._cmd(_DISP_UPDATE_CTRL1, 0x00, 0x80)

        self._set_cursor(0, 0)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def clear(self, color=1):
        """Fill framebuffer. color=1 → white (default), color=0 → black."""
        self._fb.fill(color)

    def text(self, s, x, y, color=0):
        """Draw 8x8 font text.  color=0 → black on white."""
        self._fb.text(s, x, y, color)

    def hline(self, x, y, w, color=0):
        self._fb.hline(x, y, w, color)

    def show(self):
        """Write framebuffer to display RAM and trigger a full refresh.

        Takes ~1 second.  Call after all text/draw operations.
        """
        self._set_cursor(0, 0)
        # Write BW RAM (0x24)
        self._cmd(_WRITE_RAM_BW)
        self._dc(1)
        self._cs(0)
        self._spi.write(self._buf)
        self._cs(1)
        # Full refresh sequence
        self._cmd(_DISP_UPDATE_CTRL2, 0xF7)   # full update LUT
        self._cmd(_MASTER_ACTIVATE)
        self._wait_busy()

    def show_lines(self, lines, title=None):
        """Clear display and render a list of strings, 10 px per row.

        Optional title is drawn on the first line with an underline,
        then content lines follow.  Max ~16 rows visible.

        Example:
            epd.show_lines(['Temp: 72F', 'Bat: 3.9V'], title='MagTag')
        """
        self.clear(1)          # white background
        y = 2
        if title:
            self.text(title, 2, y, 0)
            y += 9
            self.hline(2, y, WIDTH - 4, 0)
            y += 3
        for line in lines:
            if y + 8 > HEIGHT:
                break
            self.text(str(line)[:37], 2, y, 0)  # clip at display width
            y += 10
        self.show()

    def power_off(self):
        """Put controller into deep sleep (low power).  Requires full
        re-init before next use — call __init__() again after wake."""
        self._cmd(0x10, 0x01)   # Deep sleep mode 1
