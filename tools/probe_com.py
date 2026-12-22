"""Probe a ZhongSheng PT1000 temperature-acquisition module on a COM port.

Automatically tries every port / baud rate / parity / slave address combination
documented in the PT1000 RS485 manual and reports the first one that answers.
Read-only: only Modbus function 03/04 (read) requests are sent — no registers
are ever written.

用法：
  python tools/probe_com.py            # 自动扫本机所有串口，从站地址 1–9
  python tools/probe_com.py COM3       # 只扫这个口
  python tools/probe_com.py COM3 1 2   # 只扫这个口、地址 1 和 2
"""

import itertools
import sys
import time

import serial
from serial.tools import list_ports

BAUD_CODES = {4800: 0, 9600: 1, 14400: 2, 19200: 3, 38400: 4, 56000: 5, 57600: 6, 115200: 7}
BAUDS = list(BAUD_CODES)
PARITIES = {"N": serial.PARITY_NONE, "E": serial.PARITY_EVEN, "O": serial.PARITY_ODD}


def crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return bytes((crc & 0xFF, crc >> 8))  # Modbus RTU: low byte first


def build(slave, func, start, count):
    body = bytes((slave, func)) + start.to_bytes(2, "big") + count.to_bytes(2, "big")
    return body + crc16(body)


def transact(port, req, timeout=0.5):
    port.reset_input_buffer()
    port.write(req)
    port.flush()
    deadline = time.monotonic() + timeout
    buf = bytearray()
    while time.monotonic() < deadline:
        chunk = port.read(max(1, port.in_waiting))
        if chunk:
            buf += chunk
            deadline = max(deadline, time.monotonic() + 0.05)
    return bytes(buf)


def valid_reply(reply, slave, func):
    """Return None if the frame is a well-formed response, else why it was rejected."""
    if not reply:
        return "no bytes"
    if len(reply) < 5:
        return f"short frame ({len(reply)} B)"
    if crc16(reply[:-2]) != reply[-2:]:
        return "bad CRC"
    if reply[0] != slave:
        return f"wrong slave 0x{reply[0]:02X}"
    if reply[1] == (func | 0x80):
        codes = {1: "illegal function", 2: "illegal data address",
                 3: "illegal data value", 4: "slave device failure"}
        return f"exception: {codes.get(reply[2], reply[2])}"
    if reply[1] != func:
        return f"wrong function 0x{reply[1]:02X}"
    return None


def probe(port_name, baud, parity, slave, read_timeouts=2):
    """Two successful reads in a row => we really found the module."""
    with serial.Serial(port_name, baud, bytesize=8, parity=PARITIES[parity],
                       stopbits=1, timeout=0.2, write_timeout=0.2) as port:
        hits = []
        for attempt in range(read_timeouts + 1):
            req = build(slave, 4, 0, 8)  # read 4 channels = 8 holding... input registers
            reply = transact(port, req, timeout=0.6)
            problem = valid_reply(reply, slave, 4)
            if problem:
                return False, None, attempt, reply.hex(" ").upper(), problem
            hits.append(reply)
            time.sleep(0.05)
        return True, hits, read_timeouts, "", None


def candidate_ports():
    ports = []
    for p in list_ports.comports():
        # Prefer USB serial adapters over Bluetooth links; probe both, USB first.
        is_bluetooth = (p.device and "BTHENUM" in (p.hwid or "")) or (p.hwid or "").startswith("BTHENUM")
        ports.append((0 if not is_bluetooth else 1, p.device))
    return [d for _, d in sorted(ports)]


def main():
    args = sys.argv[1:]
    explicit = [a for a in args if a[:3].upper() == "COM"]
    addresses = [int(a) for a in args if a.isdigit()] or list(range(1, 10))
    ports = explicit or candidate_ports()
    print(f"probing ports: {ports}", flush=True)
    print(f"slave addresses: {addresses}", flush=True)
    for port_name in ports:
        opened = False
        for baud, parity, slave in itertools.product(BAUDS, ["N", "E", "O"], addresses):
            try:
                ok, hits, _, raw, problem = probe(port_name, baud, parity, slave)
                opened = True
            except (serial.SerialException, OSError) as exc:
                if not opened:
                    print(f"  {port_name}: cannot open ({exc}) — 跳过这个口",
                          flush=True)
                    break          # 这个口打不开，换下一个口，不要终止整个扫描
                print(f"  {port_name} {baud:>6} 8{parity}1 addr={slave}: "
                      f"read error ({exc})", flush=True)
                continue
            status = "RESPONSE" if ok else problem
            print(f"  {port_name} {baud:>6} 8{parity}1 addr={slave}: {status}"
                  + (f" | {raw}" if raw and ok else ""), flush=True)
            if ok:
                print(f"\nFOUND: port={port_name} baud={baud} 8{parity}1 slave={slave}")
                print("reply:", hits[0].hex(" ").upper())
                return 0
    print("\nNo module answered on any tried configuration.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
