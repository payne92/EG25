"""
EG25 Modem Interface — Python wrapper for Quectel EG25 modems over USB.

Author: Andrew Payne <andy@payne.org>

Supports two transports:
  - pyusb:  Direct USB bulk transfers (macOS, or when no serial driver)
  - serial: Via /dev/ttyUSB* or similar (Linux, when kernel driver is loaded)

Auto-detects which to use, or you can force one:
    modem = EG25()                      # auto-detect
    modem = EG25(port="/dev/ttyUSB2")   # force serial
    modem = EG25(usb=True)              # force pyusb

Or run directly for an interactive AT command shell:
    python eg25.py
"""

import glob
import time

try:
    import serial
except ImportError:
    serial = None

try:
    import usb.core
    import usb.util
except ImportError:
    usb = None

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


def _find_serial_port():
    """Look for a Quectel AT command serial port."""
    for pattern in ["/dev/ttyUSB2", "/dev/ttyACM*", "/dev/cu.usbmodem*"]:
        for path in sorted(glob.glob(pattern)):
            return path
    return None


class EG25:
    def __init__(self, port=None, usb=False, vid=QUECTEL_VID, pid=EG25G_PID):
        """Create an EG25 modem instance.

        Args:
            port: Serial port path (e.g. "/dev/ttyUSB2"). Forces serial mode.
            usb: If True, force pyusb mode.
            vid/pid: USB vendor/product ID for pyusb discovery.
        """
        self.vid = vid
        self.pid = pid
        self._port = port
        self._force_usb = usb
        self._transport = None  # "serial" or "usb"
        self._dev = None        # usb.core.Device or serial.Serial

    def open(self):
        if self._port:
            self._open_serial(self._port)
        elif self._force_usb:
            self._open_usb()
        else:
            # Auto-detect: try serial first (less invasive), fall back to pyusb
            port = _find_serial_port()
            if port and serial:
                self._open_serial(port)
            else:
                self._open_usb()
        self._flush()
        return self

    def _open_serial(self, port):
        if serial is None:
            raise ImportError("pyserial is required for serial transport: pip install pyserial")
        self._dev = serial.Serial(port, baudrate=115200, timeout=2)
        self._transport = "serial"

    def _open_usb(self):
        if usb is None:
            raise ImportError("pyusb is required for USB transport: pip install pyusb")
        self._dev = usb.core.find(idVendor=self.vid, idProduct=self.pid)
        if self._dev is None:
            raise ConnectionError("EG25 not found on USB bus")
        for i in range(5):
            try:
                if self._dev.is_kernel_driver_active(i):
                    self._dev.detach_kernel_driver(i)
            except (usb.core.USBError, NotImplementedError):
                pass
        self._dev.set_configuration()
        self._transport = "usb"

    def close(self):
        if self._dev is None:
            return
        if self._transport == "serial":
            self._dev.close()
        else:
            usb.util.dispose_resources(self._dev)
        self._dev = None

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *args):
        self.close()

    def _flush(self):
        """Drain any pending data."""
        if self._transport == "serial":
            self._dev.reset_input_buffer()
        else:
            for _ in range(10):
                try:
                    self._dev.read(AT_EP_IN_BULK, 512, timeout=50)
                except usb.core.USBTimeoutError:
                    break

    def _write(self, data, ep=AT_EP_OUT):
        if self._transport == "serial":
            self._dev.write(data)
        else:
            self._dev.write(ep, data)

    def _read(self, ep=AT_EP_IN_BULK, size=4096, timeout=2000):
        """Read until timeout with no more data."""
        if self._transport == "serial":
            self._dev.timeout = timeout / 1000.0
            buf = b""
            while True:
                chunk = self._dev.read(size)
                if not chunk:
                    break
                buf += chunk
            return buf
        else:
            buf = b""
            while True:
                try:
                    chunk = bytes(self._dev.read(ep, size, timeout=timeout))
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

    # ── Device info ──────────────────────────────────────────────

    def info(self):
        """Return a dict of basic modem info."""
        return {
            "manufacturer": self.at("AT+CGMI").replace("OK", "").strip(),
            "model": self.at("AT+CGMM").replace("OK", "").strip(),
            "firmware": self.at("AT+CGMR").replace("OK", "").strip(),
            "imei": self.at("AT+GSN").replace("OK", "").strip(),
        }

    # ── SIM ──────────────────────────────────────────────────────

    def sim_status(self):
        """Check SIM card status. Returns status string or error."""
        return self.at("AT+CPIN?")

    def sim_iccid(self):
        """Read SIM ICCID."""
        return self.at("AT+QCCID")

    def sim_imsi(self):
        """Read SIM IMSI."""
        return self.at("AT+CIMI")

    # ── Network ──────────────────────────────────────────────────

    def signal_quality(self):
        """Return (rssi, ber) tuple. RSSI 0-31 scale, 99=unknown."""
        resp = self.at("AT+CSQ")
        for line in resp.splitlines():
            if "+CSQ:" in line:
                parts = line.split(":")[1].strip().split(",")
                return int(parts[0]), int(parts[1])
        return None, None

    def signal_dbm(self):
        """Return approximate signal strength in dBm."""
        rssi, _ = self.signal_quality()
        if rssi is None or rssi == 99:
            return None
        return -113 + (2 * rssi)

    def operator(self):
        """Return current operator info."""
        return self.at("AT+COPS?")

    def registration_status(self):
        """Return network registration status."""
        return self.at("AT+CREG?")

    def serving_cell(self):
        """Return detailed serving cell info."""
        return self.at('AT+QENG="servingcell"')

    def network_scan(self, timeout=60000):
        """Scan for available networks. Can take 30-60 seconds."""
        return self.at("AT+COPS=?", timeout=timeout)

    # ── APN / Data ───────────────────────────────────────────────

    def apn_list(self):
        """List configured APN profiles."""
        return self.at("AT+CGDCONT?")

    def set_apn(self, cid=1, apn="internet", pdp_type="IP"):
        """Configure an APN."""
        return self.at(f'AT+CGDCONT={cid},"{pdp_type}","{apn}"')

    # ── SMS ──────────────────────────────────────────────────────

    def sms_text_mode(self):
        """Set SMS to text mode."""
        return self.at("AT+CMGF=1")

    def sms_send(self, number, message, timeout=10000):
        """Send an SMS. Requires SIM and network registration."""
        self.sms_text_mode()
        self._flush()
        self._write(f'AT+CMGS="{number}"\r'.encode())
        time.sleep(0.5)
        self._write((message + chr(26)).encode())
        time.sleep(1)
        return self._read(timeout=timeout).decode("utf-8", errors="replace")

    def sms_list(self, status="ALL"):
        """List SMS messages. Status: ALL, REC UNREAD, REC READ, STO UNSENT, STO SENT."""
        self.sms_text_mode()
        return self.at(f'AT+CMGL="{status}"')

    def sms_read(self, index):
        """Read SMS at given index."""
        self.sms_text_mode()
        return self.at(f"AT+CMGR={index}")

    def sms_delete(self, index):
        """Delete SMS at given index."""
        return self.at(f"AT+CMGD={index}")

    # ── GPS/GNSS ─────────────────────────────────────────────────

    def gps_on(self):
        """Enable GPS/GNSS."""
        return self.at("AT+QGPS=1")

    def gps_off(self):
        """Disable GPS/GNSS."""
        return self.at("AT+QGPSEND")

    def gps_status(self):
        """Check GPS fix status."""
        return self.at("AT+QGPS?")

    def gps_location(self):
        """Get current GPS location (requires fix)."""
        return self.at("AT+QGPSLOC=2")

    def gps_nmea(self, sentence="GGA"):
        """Read a specific NMEA sentence. Types: GGA, RMC, GSV, GSA, VTG, GLL."""
        return self.at(f'AT+QGPSGNMEA="{sentence}"')

    # ── USB / Modem config ───────────────────────────────────────

    def usb_mode(self):
        """Query current USB network mode. 0=PPP, 1=ECM, 2=MBIM, etc."""
        return self.at('AT+QCFG="usbnet"')

    def set_usb_mode(self, mode):
        """Set USB network mode. Modem will reboot.
        0=PPP, 1=ECM, 2=MBIM, 3=RNDIS
        """
        return self.at(f'AT+QCFG="usbnet",{mode}')

    def reboot(self):
        """Reboot the modem."""
        return self.at("AT+CFUN=1,1")


def interactive_shell():
    """Interactive AT command shell."""
    import sys
    print("EG25 Interactive AT Shell")
    print("Commands: info, sms <number> <message>, quit")
    print("Or type any AT command directly.\n")

    # Accept optional --port argument
    port = None
    force_usb = False
    for i, arg in enumerate(sys.argv[1:], 1):
        if arg == "--port" and i < len(sys.argv) - 1:
            port = sys.argv[i + 1]
        elif arg == "--usb":
            force_usb = True

    with EG25(port=port, usb=force_usb) as modem:
        ok, _ = modem.at_ok("AT")
        print("Modem connected.\n" if ok else "Modem not responding.\n")

        while True:
            try:
                print("AT> ", end="", flush=True)
                cmd = input().strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if not cmd:
                continue
            if cmd.lower() in ("quit", "exit", "q"):
                break
            if cmd.lower() == "info":
                info = modem.info()
                for k, v in info.items():
                    print(f"  {k}: {v}")
                continue
            if cmd.lower().startswith("sms "):
                parts = cmd.split(None, 2)
                if len(parts) < 3:
                    print("Usage: sms <number> <message>")
                else:
                    print(modem.sms_send(parts[1], parts[2]))
                continue

            resp = modem.at(cmd)
            print(resp)
            print()


if __name__ == "__main__":
    interactive_shell()
