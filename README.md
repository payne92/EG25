# EG25

Minimal Python interface for Quectel EG25 LTE modems over USB.

Uses **pyusb** for direct USB bulk transfers — no kernel serial driver
needed. Useful on macOS and other platforms where the Quectel USB
interfaces don't get a `/dev/ttyUSB*` device node.

## Install

```bash
pip install .
```

Requires [libusb](https://libusb.info/). On macOS: `brew install libusb`.

## Usage

```python
from eg25 import EG25

with EG25() as modem:
    print(modem.info())
    print(modem.signal_dbm(), "dBm")
    print(modem.at("AT+COPS?"))
```

## Interactive shell

```bash
python eg25.py
# or, if installed:
eg25
```

## How it works

The EG25 exposes several USB interfaces. Interface 2 is the AT command
port — this module claims it and does bulk reads/writes directly via
pyusb, bypassing the need for a serial driver.

## License

MIT
