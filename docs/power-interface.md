# Power interface and protocol adapters

The original bench controlled one current source through a fixed driver. This
repository replaces that with a profile-driven subsystem under `core/power/`.
It supports a small set of common transports and protocols, and intentionally
contains **no vendor-specific waveform sequences**.

## Goals and non-goals

Goals:

- allow a user to describe a real current source or relay/switch in a JSON
  profile;
- provide common interfaces (TCP, serial, VISA) and protocols (SCPI, Modbus
  RTU);
- keep the measurement code independent of the instrument;
- support the low-frequency square excitation or relay switching needed by the
  thermal methods;
- fail safe when communication or output status is lost.

Non-goals for this version:

- a universal instrument driver;
- native sine/high-frequency waveform generation for arbitrary supplies;
- 32-bit Modbus registers, data-format/endianness configuration, or all
  Modbus function codes;
- replacing the power source's hardware current limit, compliance limit,
  interlock, or emergency stop.

## Files

| Path | Responsibility |
| --- | --- |
| `core/power/base.py` | shared types, capabilities, waveform validation, controller interface |
| `core/power/profiles.py` | JSON profile loading, normalization, backend registry |
| `core/power/transports.py` | SCPI over TCP/serial/VISA and Modbus RTU serial frames |
| `core/power/controllers.py` | simulated source/relay, software square/switch engine, SCPI/Modbus controllers |
| `core/power/session.py` | connection state, start/stop timers, health polling, reconnect |
| `ui/power_tab.py` | profile selection, connection, output controls, preview, event log |
| `power_profiles/` | user profiles and examples |
| `tests/test_power.py` | offline protocol, profile, validation, and session tests |

## Registry and profile loading

`profiles.py` always exposes the built-in `sim` (current source) and
`sim_switch` (relay/switch) profiles. Other profiles are read from
`power_profiles/*.json` at the application root (the program directory, or
the project root when running from source). Files in
`power_profiles/examples/` are not auto-loaded.

`reload_profiles()` returns a list of human-readable errors. Invalid files,
duplicate ids, and duplicate labels are skipped while valid profiles remain
available. The power page offers a reload button and shows errors after a
reload.

The editable schema and examples are documented in
[`power_profiles/README.md`](../power_profiles/README.md).

## Transports and protocols

### SCPI

`ScpiTransport` supports:

- **TCP** — newline-terminated commands and one-line responses;
- **serial** — pyserial, newline-terminated commands and responses;
- **VISA** — pyvisa, with optional VISA backend.

SCPI commands are stored in the profile. `output_on`, `output_off`, and
`output_query` are always required; current-source profiles additionally
require `set_current`. Switch profiles (`"mode": "switch"`) omit the current
commands. Optional commands include `clear`, `setup`, `set_compliance`, and
`abort`. `set_current` uses `{current}` or `{current_mA}`; `set_compliance`
uses `{compliance}`.

The connection sequence is:

1. open the transport;
2. send optional `clear` commands;
3. query `idn_query` (default `*IDN?`, disable with `null`);
4. send optional one-time `setup` commands (source mode, range, remote state);
5. query output status as a communication and mapping check.

`setup` runs on every connect/reconnect and must be idempotent. It should not
enable output; the output state is checked immediately afterwards.

It intentionally has no device-specific `*RST` or advanced trigger sequence.
If initialization is required, use the optional `setup` list. The adapter does
not parse `*ESR?`/`SYST:ERR?` after every write; health monitoring relies on the
profile's `output_query`/`compliance_query`. Validate each profile with the real
instrument.

### Modbus RTU

`ModbusRtuClient` supports serial RTU:

- reads: function 01 (coils), 03 (holding registers), and 04 (input registers);
- writes: function 05 (single coil) and 06 (single register);
- `set_current`: one 16-bit register, scaled and optionally signed; required
  for current-source profiles and optional for switch profiles;
- `set_output`: one function 05 or 06 write;
- `read_output`: one 01/03/04 read with optional mask and accepted on-values.

It implements CRC-16, slave address validation, exception responses, and
timeout/link errors. The optional `protocol.setup` list writes one-time
registers (function 05/06) on connection/reconnection, before the output-status
read; it must be idempotent and must not enable output. It does not implement
32-bit values or broadcast addressing.

### Simulator

The built-in `sim` supports square and sine current waveforms, output state,
capability checks, and history logging. The built-in `sim_switch` supports the
switch/output and period-only path for checking the relay UI and session logic.
Both are for UI and logic tests only; they do not generate a physical current
or simulate the thermal response of a sample.

## Software square waveform

Real SCPI/Modbus sources in this version are **software-timed**:

1. The session validates the request against the profile's capabilities,
   including both minimum and maximum current and the selected offset.
2. The controller stops any previous waveform, sends abort (if configured),
   and writes output off.
3. It applies the compliance setting if the profile provides
   `set_compliance`, writes `offset + amplitude`, and turns output on.
4. A worker thread toggles the current every half-period through the profile's
   command/register map, starting with the positive level.
5. The session arms a timer for the requested duration. Health polling checks
   output state and (when configured) compliance state.
6. On stop, expiration, disconnect, or failure, the session calls the
   controller's stop path, which joins the worker, sends abort when available,
   and writes output off.

Timing is scheduled from `time.monotonic()` and each toggle is best-effort;
if a communication command is slower than a half-period, the loop skips
missed edges instead of queuing a burst. This is intended for the bench's
low-frequency measurement periods (the UI enforces 2–1000 s). It is not a
precision function generator.

Limitations of software square:

- switching jitter depends on serial/network latency and instrument settling;
- only 50% duty cycle, two levels, and square waveform are generated;
- a sine-capable profile is rejected unless a dedicated native waveform
  implementation is added;
- the compliance field is only enforced by the instrument when the profile
  actually defines a compliance command; otherwise it is a software check.

## Session behavior and fail-safe paths

`PowerSession` is the only API used by the measurement pages.

- **Connect**: calls `controller.connect()`, reads health, logs a warning if
  output was already on, and never silently turns an existing instrument
  output off/on during connection beyond what the controller reports.
- **Start**: reconnects once on a `PowerLinkError`, then verifies output via
  the health query. If output is not on, it stops and raises an error.
- **Duration**: a timer stops the waveform after `duration + 0.5 s`; a newer
  start invalidates older timers.
- **Health polling** (from the UI timer): non-near-end output disappearance is
  treated as a lost output; the measurement page is notified and stops the
  point. Near the expected end it is treated as a normal duration stop.
- **Disconnect/close**: stop output, close transport, clear state.
- **Link errors during start**: the controller is closed and reopened; the
  old output is stopped before retry. Failure leaves the session disconnected.

These paths are tested with fakes. They are **not** a certification of safe
shutdown for a particular instrument. Verify the real instrument's output-off
command, output query, and behavior under communication loss.

## Extending the subsystem

A new protocol adapter generally needs:

1. parse and validate new fields in `profiles.py`;
2. implement a transport (or protocol primitive) and a controller that
   inherits the common validation/safety behavior;
3. register the controller in `create_power_controller()`;
4. add offline tests with a fake transport and document the profile schema;
5. state any waveform or shutdown limitations.

A native waveform profile can extend the controller interface to send a
device-specific waveform setup. Keep that command map in the profile, not in
shared code, and do not claim sine support for a path that only generates a
square wave. A 32-bit Modbus extension should add explicit register pairing,
word order, and endianness to the schema plus tests.

## Verification status

The default suite covers:

- profile parsing, rejection, and label lookup;
- example profiles;
- SCPI controller command order, one-time setup, and software-square toggling
  using a fake transport;
- Modbus controller scaling, signed 16-bit encoding, setup writes, and
  software-square toggling using a fake client;
- CRC-16 values;
- waveform range validation and simulator behavior;
- session expiry, output-loss/compliance detection, and one reconnect retry.

The default suite does **not** open a real TCP socket, serial port, or VISA
resource. Validate those paths on the target machine and with the actual
instrument, using a current-limited setup.
