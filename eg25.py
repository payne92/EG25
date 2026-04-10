"""
EG25 Modem Interface — Python wrapper for Quectel EG25 modems over USB.

Uses pyusb for direct USB bulk transfers since macOS lacks a kernel
serial driver for the Quectel vendor-specific interfaces.

Usage:
    from eg25 import EG25

    modem = EG25()
    modem.open()
    print(modem.at("ATI"))
    modem.close()

Or run directly for an interactive AT command shell:
    python eg25.py
"""

import time
import usb.core
import usb.util

QUECTEL_VID = 0x2C7C
EG25G_PID = 0x0125

# Interface 2 is the AT command port
AT_INTERFACE = 2
AT_EP_OUT = 0x03
AT_EP_IN_BULK = 0x84

# Interface 1 is NMEA (GPS)
NMEA_INTERFACE = 1
NMEA_EP_OUT = 0x02
NMEA_EP_IN_BULK = 0x82


class EG25:
    def __init__(self, vid=QUECTEL_VID, pid=EG25G_PID):
        self.vid = vid
        self.pid = pid
        self.dev = None

    def open(self):
        self.dev = usb.core.find(idVendor=self.vid, idProduct=self.pid)
        if self.dev is None:
            raise ConnectionError("EG25 not found on USB bus")
        for i in range(5):
            try:
                if self.dev.is_kernel_driver_active(i):
                    self.dev.detach_kernel_driver(i)
            except (usb.core.USBError, NotImplementedError):
                pass
        self.dev.set_configuration()
        self._flush()
        return self

    def close(self):
        if self.dev:
            usb.util.dispose_resources(self.dev)
            self.dev = None

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *args):
        self.close()

    def _flush(self):
        """Drain any pending data from the AT bulk-in endpoint."""
        for _ in range(10):
            try:
                self.dev.read(AT_EP_IN_BULK, 512, timeout=50)
            except usb.core.USBTimeoutError:
                break

    def _write(self, data, ep=AT_EP_OUT):
        self.dev.write(ep, data)

    def _read(self, ep=AT_EP_IN_BULK, size=4096, timeout=2000):
        """Read until timeout with no more data."""
        buf = b""
        while True:
            try:
                chunk = bytes(self.dev.read(ep, size, timeout=timeout))
                buf += chunk
            except usb.core.USBTimeoutError:
                break
        return buf

    def at(self, command, timeout=2000):
        """Send an AT command and return the response string.

        Args:
            command: AT command string (e.g. "AT+CSQ")
            timeout: Read timeout in ms per chunk

        Returns:
            Response string with echo stripped if present.
        """
        self._flush()
        self._write((command + "\r\n").encode())
        time.sleep(0.1)
        raw = self._read(timeout=timeout).decode("utf-8", errors="replace")
        lines = raw.strip().splitlines()
        if lines and lines[0].strip() == command.strip():
            lines = lines[1:]
        return "\n".join(line.strip() for line in lines)

    def at_ok(self, command, timeout=2000):
        """Send an AT command and return (success, response).

        Returns:
            Tuple of (bool, str) — True if response ends with OK.
        """
        resp = self.at(command, timeout=timeout)
        ok = resp.rstrip().endswith("OK")
        return ok, resp
