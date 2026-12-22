# Security and safety

## Reporting a vulnerability

Please report suspected software vulnerabilities privately, for example
through the GitHub **Security → Advisories → Report a vulnerability** flow for
this repository. Do not open a public issue with exploit details. The project
maintainer account is [@RemiriaGuermantes](https://github.com/RemiriaGuermantes);
private contact: [DeGuermantesCSQ@outlook.com](mailto:DeGuermantesCSQ@outlook.com).

Include:

- affected commit or version;
- the affected component (SCPI/Modbus transport, session state machine, file
  handling, UI, etc.);
- reproduction steps and the observed impact;
- whether the issue can leave a power source enabled or otherwise affect
  hardware safety.

This project does not have a published security response SLA. The maintainers
will acknowledge reports as capacity permits.

## Scope

The software controls external power sources and reads temperature data. A
vulnerability can matter beyond data confidentiality:

- a failed output-off path;
- a reconnect path that leaves the previous output enabled;
- a relay/switch profile that leaves the relay energized;
- injection or malformed responses from a network/serial instrument;
- path traversal in session deletion or report export;
- accidental inclusion of credentials or private network configuration.

Power and temperature-device profiles contain addresses, command maps, and
register maps. Do not store passwords, API tokens, or other credentials in
them. SCPI-over-TCP, Modbus RTU, and serial temperature acquisition are
generally unauthenticated and unencrypted; keep them on an isolated lab
network/bus.

## Hardware safety

This is laboratory data-acquisition and analysis software, not a certified
safety controller. Software limits, automatic shutdown, and communication-loss
detection do not replace:

- the power source's own current/voltage compliance and protection;
- independent over-temperature, fuse, and emergency-stop protection;
- qualified wiring, grounding, and lab procedures.

If a hardware safety incident occurs, stop the experiment and follow the
instrument and laboratory safety procedures first. Do not rely on this
repository's issue tracker for emergency response.
