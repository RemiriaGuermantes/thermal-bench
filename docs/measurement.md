# Measurement methods

This is a condensed description of the two measurement modes in the software.
The application reports more diagnostics than are listed here. Always retain
the raw temperature records when interpreting a result.

A detailed Chinese technical note on the periodic thermal-wave model, the
data-processing algorithm and uncertainty propagation is in
[dynamic-method.md](dynamic-method.md).

## Method provenance

The software implements the standard periodic thermal-wave ("dynamic") method
for both modes; the equations and conventions used by this code are documented
in this file and in `thermal_inversion.py`.

## Common excitation and acquisition

The sample or two-end stack is driven by a periodic heating/cooling output from
the configured power source (a current source, or a switch/relay). The source
runs through the shared power session and can be simulated for interface
testing. Temperature acquisition uses the global role map configured on the
Devices page, not a fixed channel order.

Terminology used in the UI and reports:

| Role | Meaning |
| --- | --- |
| 加热端 / `T_hot` | heated-end temperature measurement |
| 冷端 / `T_cold` | cold-end temperature measurement |
| 环境 / `T_amb` | optional ambient temperature measurement |
| 自定义 | live-monitoring-only channel; not used by a measurement |

The heating and cooling roles are required for a measurement. The ambient role
is optional; when it is not assigned, the ambient column stays empty and
ambient drift correction cannot be enabled. Each role can be assigned to only
one channel globally. The built-in PT1000 profile is an optional preset and
does not force a CH1/CH2/CH3/CH4 mapping; the user assigns roles explicitly.
There is no automatic selection of CH2 as the cold channel.

Measurements are acquired period by period. Period T must be set on the Power
page; the measurement page reads it and does not control output. The user must
connect the power source and start continuous output on the Power page before a
real-source measurement. Measurement pages do not start or stop the power
output and leave it unchanged when acquisition ends. To change period, stop
output, change the period on the Power page, and start continuous output again.
The simulated temperature source is exempt from the real-power requirement.

An excitation period can be 2–1000 s in the UI. A single-sample measurement
normally takes several different periods, discarding initial cycles at each
period. Measurements preserve raw rows before results are computed. The actual
period range is limited by the selected power profile.

## Mode A — single sample (rod dynamic method)

`ui/sample_tab.py` / `thermal_inversion.py`

Inputs include:

- material density ρ and specific heat capacity cp (built-in preset or custom);
- sensor spacing L and its uncertainty dL; the software computes `2·dL/L`
  and uses it as an uncertainty input for α;
- period T, number of discarded cycles, number of collected cycles, and sample
  interval; T is read-only here and comes from the Power page;
- optional ambient-role drift correction for the fit (default off).

The model assumes the cold sensor is at the sample's actual insulated end
(`theta'(L) = 0`). Do not leave a further conductive sample segment or attach a
heat sink behind that sensor: the `1/cosh(qL)` solution no longer applies, and
fitting H (side-wall loss only) cannot correct an end heat sink.

Measured outputs:

- thermal diffusivity α and thermal conductivity k = α ρ cp;
- phase method and amplitude method values, their cross-check, and a combined
  result;
- comparisons with the H=0 (adiabatic approximation) model and an H-fitted
  model; the H-fitted version requires at least three different periods and
  otherwise is declared unavailable rather than inferred from too little data;
- fit diagnostics, reference uncertainty, amplitude warnings, and explicit
  pass/fail checks.

The current-suggestion helper in `core/power_calc.py` uses a finite-rod
thermal-impedance model and the selected current-source profile's current
range and offset. It is a starting estimate for current-source mode, not a
closed-loop control: the user should confirm the measured temperature
amplitude. Relay/switch mode exposes only on/off and period and has no current
suggestion.

## Mode B — two-end dynamic conductance

`ui/switch_tab.py` / `core/switch_test.py` / `core/conductance.py`

This measures the total effective thermal conductance G (W/K) from the sample
heated end through the sample/contact path to a cold-end copper reference
block. G includes contact resistance; it is not the material thermal
conductivity k.

Inputs include the object name, optional C_ref (J/K) with uncertainty, and/or
reference-block mass, copper cp, and sensor/glue/fixture heat capacity. A
missing or zero C_ref is treated as unknown; the result is then reported as
G/C_ref and K/C_ref rather than absolute G and K.

Results include:

- K=0 (adiabatic approximation) and freely fitted K models;
- warnings when K hits a boundary or the periods are insufficient/unidentifiable;
- G and K, or the symbolic ratios when C_ref is unknown;
- when the fitted τ > 0, the exact swapped solution and a warning: the reference
  block time constant C_ref/(G+K) and the sensor-lag difference τ are
  interchangeable in the transfer function. Both branches are shown; the
  measurement alone cannot determine which is which. Independent τ calibration
  or a joint fit with two different known C_ref values is required.

Each Mode B session records one object; it does not compute an ON/OFF switching
ratio. Mode A and Mode B results are not interchangeable. Both modes may use a
current-source or relay/switch power profile, but the measurement pages never
operate output.

## Ambient channel and drift correction

The ambient-role temperature is recorded in raw data. It is displayed on the
monitor and measurement pages and used for diagnostics regardless of the fit
option. The default fit does **not** subtract an ambient trend.

If the user enables the fit option:

1. the ambient-role series is read from the same raw series and missing ambient
   elements are handled explicitly;
2. its constant and linear-in-time trend is removed for the regression;
3. it is added as an explanatory term in the fit;
4. metadata/result/report note that ambient correction was enabled;
5. raw data, metadata, and displayed measurement points are not rewritten.

If ambient data are missing because no ambient role is assigned or its channel
is offline, the option cannot be used for that fit.

## Recalculation and reporting

The history/replay code rereads raw and metadata, so previously recorded
measurements can be recalculated without overwriting the original derived
result. A recalculation writes a separate `recalc_report.txt`; see
`core/replay.py`. Reports state parameters, periods, model warnings, and the
power source label/mode where available. Power-source labels come from the
selected profile and may be updated in reports for future experiments; older
records are displayed with their recorded labels. Reports and UI display text
are translated according to the selected interface language.

## Uncertainty and validity

The software reports uncertainty estimates, condition numbers, residuals, and
amplitude warnings, but no automated result is a substitute for checking:

- sample geometry and sensor spacing;
- thermal contact and insulation;
- steady-periodicity and signal-to-noise ratio;
- sensor calibration and acquisition sample timing;
- electrical current/voltage limits, relay switching limits, and thermal limits
  of the source, relay and sample;
- the assigned temperature roles and their configuration.

The raw data and warnings are part of the result. A clean-looking α or G value
with an invalid excitation or too few frequencies is still not a valid
measurement.
