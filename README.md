# EG25

Minimal Python interface for Quectel EG25 LTE modems over USB.

Supports two transports:
- **serial** — via `/dev/ttyUSB*` (Linux) or similar, using pyserial
- **pyusb** — direct USB bulk transfers, for macOS and other platforms
  where the Quectel interfaces don't get a `/dev/ttyUSB*` device node

Auto-detects which to use based on what's available.

## Install

```bash
pip install .[all]        # both transports
pip install .[serial]     # serial only (Linux)
pip install .[usb]        # pyusb only (macOS)
```

pyusb requires [libusb](https://libusb.info/). On macOS: `brew install libusb`.

## Usage

```python
from eg25 import EG25

with EG25() as modem:                      # auto-detect transport
    print(modem.info())
    print(modem.signal_dbm(), "dBm")

# Or force a specific transport:
modem = EG25(port="/dev/ttyUSB2")           # serial
modem = EG25(usb=True)                      # pyusb
```

## Interactive shell

```bash
python eg25.py
# or, if installed:
eg25
```

## Known issues

### Serial port busy (`/dev/ttyUSB*` in use)

On Linux, ModemManager often claims the Quectel serial ports as soon as they
appear. If you see `PermissionError` or "device busy" errors, stop
ModemManager before using this library:

```bash
sudo systemctl stop ModemManager
```

To prevent it from starting on boot:

```bash
sudo systemctl disable ModemManager
```

## License

MIT
