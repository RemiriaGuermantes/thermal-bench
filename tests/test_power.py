"""Offline tests for the generic power subsystem."""
import json
import pathlib
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import power, power_calc  # noqa: E402
from core.power.controllers import (ModbusPowerController,  # noqa: E402
                                     ScpiPowerController,
                                     SimulatedPowerController)
from core.power.transports import crc16_modbus  # noqa: E402


def _wait_for(predicate, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def _scpi_profile(profile_id="fake_scpi", label="Fake SCPI"):
    return {
        "id": profile_id,
        "label": label,
        "short_name": "FSCPI",
        "description": "test SCPI source",
        "transport": {
            "type": "tcp", "host": "127.0.0.1", "port": 5025,
            "timeout": 0.5,
        },
        "protocol": {
            "type": "scpi",
            "idn_query": "*IDN?",
            "commands": {
                "clear": ["*CLS"],
                "setup": ["SOUR:FUNC CURR"],
                "set_current": "SOUR:CURR {current}",
                "set_compliance": "SOUR:VOLT:COMP {compliance}",
                "output_on": "OUTP ON",
                "output_off": "OUTP OFF",
                "output_query": "OUTP?",
                "abort": ["SOUR:ABOR"],
            },
            "output_on_values": ["1", "ON"],
        },
        "capabilities": {
            "min_current": -1.0, "max_current": 1.0,
            "max_compliance": 30.0, "waveforms": ["square"],
            "min_frequency": 0.001, "max_frequency": 1000.0,
        },
    }


def _modbus_profile(profile_id="fake_modbus", label="Fake Modbus"):
    return {
        "id": profile_id,
        "label": label,
        "short_name": "FModbus",
        "description": "test Modbus source",
        "transport": {
            "type": "serial", "port": "COM_TEST", "baudrate": 9600,
            "timeout": 0.5,
        },
        "protocol": {
            "type": "modbus_rtu",
            "unit_id": 1,
            "setup": [{"address": 10, "value": 2, "function": 6}],
            "registers": {
                "set_current": {"address": 100, "scale": 0.001,
                                "signed": True},
                "set_output": {"address": 101, "function": 6,
                               "on": 1, "off": 0},
                "read_output": {"address": 102, "function": 3,
                                "on_values": [1]},
            },
        },
        "capabilities": {
            "min_current": -1.0, "max_current": 1.0,
            "max_compliance": 30.0, "waveforms": ["square"],
            "min_frequency": 0.001, "max_frequency": 1000.0,
        },
    }


class FakeScpiTransport:
    def __init__(self):
        self.writes = []
        self.queries = []
        self.output = False
        self.opened = False
        self.closed = False

    def open(self):
        self.opened = True

    def close(self):
        self.closed = True

    def write(self, command):
        self.writes.append(command)
        if command == "OUTP ON":
            self.output = True
        elif command == "OUTP OFF":
            self.output = False

    def query(self, command):
        self.queries.append(command)
        if command == "*IDN?":
            return "FAKE,SCPI,0001,1.0"
        if command == "OUTP?":
            return "1" if self.output else "0"
        return ""


class FakeModbusClient:
    def __init__(self):
        self.writes = []
        self.opened = False
        self.closed = False
        self.output = 1

    def open(self):
        self.opened = True

    def close(self):
        self.closed = True

    def read_registers(self, address, count=1, function=3):
        if address == 102:
            return [self.output]
        return [0]

    def write_register(self, address, value, function=6):
        self.writes.append((address, value, function))
        if address == 101:
            self.output = 1 if value in (1, 0xFF00) else 0


class PowerTest(unittest.TestCase):
    def setUp(self):
        power.reload_profiles()

    def tearDown(self):
        power.reload_profiles()

    def test_profile_loader_and_label_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            (directory / "scpi.json").write_text(
                json.dumps(_scpi_profile()), encoding="utf-8")
            (directory / "broken.json").write_text("{broken", encoding="utf-8")
            errors = power.reload_profiles(directory)
            self.assertEqual(len(errors), 1)
            self.assertIn("broken.json", errors[0])
            self.assertIn("Fake SCPI", power.backend_labels())
            self.assertEqual(power.backend_id_from_label("Fake SCPI"),
                             "fake_scpi")
            self.assertEqual(power.backend_label("fake_scpi"), "Fake SCPI")
            self.assertTrue(power.backend_spec("fake_scpi").capabilities.
                            requires_network)

    def test_bundled_example_profiles_are_valid(self):
        errors = power.reload_profiles(
            ROOT / "power_profiles" / "examples")
        self.assertEqual(errors, [])
        ids = {spec.id for spec in power.backend_specs()}
        self.assertTrue({
            "scpi_tcp_example", "scpi_serial_example",
            "scpi_visa_example", "modbus_rtu_example",
        }.issubset(ids))

    def test_profile_schema_rejects_unsupported_waveform(self):
        profile = _scpi_profile()
        profile["capabilities"]["waveforms"] = ["square", "sine"]
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            (directory / "bad_wave.json").write_text(
                json.dumps(profile), encoding="utf-8")
            errors = power.reload_profiles(directory)
            self.assertEqual(len(errors), 1)
            self.assertIn("只支持方波", errors[0])

    def test_default_simulation_round_trip_and_expiry(self):
        spec = power.backend_spec("sim")
        session = power.PowerSession()
        self.assertEqual(power.backend_specs()[0].id, "sim")
        session.connect(SimulatedPowerController(spec))
        events_after_connect = session.event_sequence
        self.assertGreater(events_after_connect, 0)
        session.start_wave("sine", 0.05, 0.0, 12.0, 30.0, 0.02,
                           source="单一样品")
        self.assertGreater(session.event_sequence, events_after_connect)
        self.assertTrue(session.state.output)
        self.assertEqual(session.state.source, "单一样品")
        self.assertTrue(_wait_for(lambda: not session.state.output, 1.0))
        self.assertFalse(session.controller.output)
        session.close()
        self.assertFalse(session.connected)

    def test_wave_validation_honours_current_range(self):
        caps = power.PowerCapabilities(
            "unipolar", "单极性源", "U", 1.0, min_current=0.0,
            waveforms=("square",))
        power.validate_wave("square", 0.4, 0.4, 10.0, 20.0, 30.0,
                            capabilities=caps)
        with self.assertRaises(power.PowerError):
            power.validate_wave("square", 0.6, 0.0, 10.0, 20.0, 30.0,
                                capabilities=caps)
        with self.assertRaises(power.PowerError):
            power.validate_wave("sine", 0.4, 0.4, 10.0, 20.0, 30.0,
                                capabilities=caps)

    def test_scpi_software_square_and_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            (directory / "scpi.json").write_text(
                json.dumps(_scpi_profile()), encoding="utf-8")
            power.reload_profiles(directory)
            transport = FakeScpiTransport()
            controller = ScpiPowerController(
                power.backend_spec("fake_scpi"), transport=transport)
            self.assertIn("FAKE", controller.connect())
            self.assertIn("SOUR:FUNC CURR", transport.writes)
            controller.start_wave("square", 0.5, 0.0, 10.0, 0.08, 5.0)
            self.assertTrue(_wait_for(
                lambda: "SOUR:CURR -0.5" in transport.writes, 1.0))
            self.assertIn("OUTP ON", transport.writes)
            self.assertIn("SOUR:CURR 0.5", transport.writes)
            controller.stop()
            self.assertFalse(transport.output)
            self.assertIn("OUTP OFF", transport.writes)
            controller.close()
            self.assertTrue(transport.closed)

    def test_modbus_register_encoding_and_software_square(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            (directory / "modbus.json").write_text(
                json.dumps(_modbus_profile()), encoding="utf-8")
            power.reload_profiles(directory)
            client = FakeModbusClient()
            controller = ModbusPowerController(
                power.backend_spec("fake_modbus"), client=client)
            controller.connect()
            self.assertIn((10, 2, 6), client.writes)
            self.assertEqual(controller._encode_current(0.5), 500)
            self.assertEqual(controller._encode_current(-0.5), 0xFE0C)
            controller.start_wave("square", 0.5, 0.0, 10.0, 0.08, 5.0)
            self.assertTrue(_wait_for(
                lambda: (100, 0xFE0C, 6) in client.writes, 1.0))
            self.assertIn((100, 500, 6), client.writes)
            controller.stop()
            self.assertIn((101, 0, 6), client.writes)
            controller.close()

    def test_modbus_crc(self):
        self.assertEqual(crc16_modbus(bytes.fromhex("01 03 00 00 00 01")),
                         0x0A84)
        self.assertEqual(crc16_modbus(bytes.fromhex("01 06 00 64 00 01")),
                         0xD509)

    def test_session_reconnects_once_after_link_error(self):
        class FlakySim(SimulatedPowerController):
            def __init__(self, spec):
                super().__init__(spec)
                self.attempts = 0

            def start_wave(self, *args, **kwargs):
                self.attempts += 1
                if self.attempts == 1:
                    raise power.PowerLinkError("simulated link loss")
                return super().start_wave(*args, **kwargs)

        spec = power.backend_spec("sim")
        controller = FlakySim(spec)
        session = power.PowerSession()
        session.connect(controller)
        session.start_wave("square", 0.05, 0.0, 10.0, 20.0, 60.0)
        self.assertEqual(controller.attempts, 2)
        self.assertTrue(session.state.output)
        session.close()

    def test_session_detects_output_loss_and_compliance(self):
        spec = power.backend_spec("sim")
        controller = SimulatedPowerController(spec)
        session = power.PowerSession()
        session.connect(controller)
        session.start_wave("square", 0.05, 0.0, 10.0, 20.0, 60.0)
        controller.output = False
        session.refresh_health(force=True)
        self.assertFalse(session.state.output)
        self.assertFalse(session.health()["output"])
        session.close()

        controller = SimulatedPowerController(spec)
        session = power.PowerSession()
        session.connect(controller)
        session.start_wave("square", 0.05, 0.0, 10.0, 20.0, 60.0)
        controller.in_compliance = True
        session.refresh_health(force=True)
        self.assertTrue(session.state.in_compliance)
        self.assertTrue(session.health()["in_compliance"])
        session.close()

    def test_current_suggestion_uses_given_source_limits(self):
        copper = power_calc.suggest_current(
            alpha=1.15e-4, rho=8960, cp=385, length_m=0.045,
            period=30.0, target_amplitude=5.0, tec_coeff=10.0,
            waveform="square", max_current=0.105)
        stainless = power_calc.suggest_current(
            alpha=4.1e-6, rho=7930, cp=500, length_m=0.045,
            period=300.0, target_amplitude=5.0, tec_coeff=10.0,
            waveform="square", max_current=0.105)
        self.assertTrue(copper["capped"])
        self.assertAlmostEqual(copper["current"], 0.105)
        self.assertAlmostEqual(stainless["current"], 0.03596, places=4)
        unipolar = power_calc.suggest_current(
            alpha=1.15e-4, rho=8960, cp=385, length_m=0.045,
            period=30.0, target_amplitude=5.0, tec_coeff=10.0,
            waveform="square", max_current=1.0, min_current=0.0,
            offset=0.5)
        self.assertAlmostEqual(unipolar["limit"], 0.5)
        with self.assertRaises(ValueError):
            power_calc.suggest_current(
                alpha=1.15e-4, rho=8960, cp=385, length_m=0.045,
                period=30.0, target_amplitude=5.0, tec_coeff=10.0,
                waveform="square", max_current=1.0, min_current=0.0,
                offset=0.0)
        with self.assertRaises(ValueError):
            power_calc.suggest_current(
                alpha=1.15e-4, rho=8960, cp=385, length_m=0.045,
                period=30.0, target_amplitude=5.0, tec_coeff=10.0,
                waveform="sine", max_current=8.0, waveforms=("square",))


    def test_continuous_output_has_no_expiry_timer(self):
        spec = power.backend_spec("sim")
        session = power.PowerSession()
        session.connect(SimulatedPowerController(spec))
        try:
            session.start_wave("square", 0.100, 0.0, 20.0, 30.0,
                               source="持续输出", continuous=True)
            self.assertTrue(session.state.continuous)
            self.assertEqual(session.state.duration, 0.0)
            self.assertIsNone(session._timer)
            time.sleep(0.25)
            self.assertTrue(session.state.output)
            self.assertIsNone(session._timer)
        finally:
            session.stop_wave("manual stop")
            session.close()

    def test_switch_mode_simulation_has_no_current_controls(self):
        spec = power.backend_spec("sim_switch")
        self.assertTrue(spec.capabilities.is_switch)
        session = power.PowerSession()
        session.connect(SimulatedPowerController(spec))
        try:
            session.start_wave("square", 0.0, 0.0, 0.0, 30.0,
                               source="持续输出", continuous=True)
            self.assertTrue(session.state.output)
            self.assertTrue(session.state.continuous)
            self.assertEqual(session.state.amplitude, 0.0)
            self.assertEqual(session.state.period, 30.0)
            self.assertIsNone(session._timer)
        finally:
            session.stop_wave("manual stop")
            session.close()

    def test_switch_validation_rejects_current_values(self):
        caps = power.PowerCapabilities(
            "relay", "Relay", "R", 0.0, min_compliance=0.0,
            max_compliance=0.0, control_mode="switch")
        with self.assertRaises(power.PowerError):
            power.validate_wave("square", 0.1, 0.0, 0.0, 10.0, 1.0,
                                capabilities=caps)
        power.validate_wave("square", 0.0, 0.0, 0.0, 10.0, 1.0,
                            capabilities=caps)

    def test_bundled_switch_examples_are_valid(self):
        errors = power.reload_profiles(
            ROOT / "power_profiles" / "examples")
        self.assertEqual(errors, [])
        ids = {spec.id for spec in power.backend_specs()}
        self.assertTrue({"modbus_relay_example", "scpi_switch_example"}.issubset(ids))


class MeasurementGuardTest(unittest.TestCase):
    def test_guard_requires_continuous_power_and_reads_period(self):
        import thermal_gui
        from core import temperature_devices
        tmp = tempfile.TemporaryDirectory()
        try:
            base = pathlib.Path(tmp.name)
            registry = temperature_devices.TemperatureDeviceRegistry(
                profile_dir=base / "profiles",
                config_path=base / "temperature_devices.json")
            registry.add_device("COM3", temperature_devices.BUILTIN_PROFILE.id)
            self.assertIsNone(registry.measurement_error())
            session = power.PowerSession()
            app = object.__new__(thermal_gui.App)
            app.source_mode = "serial"
            app.temperature = registry
            app.power = session

            self.assertIsNotNone(app.measurement_ready_error())
            app.source_mode = "sim"
            self.assertIsNone(app.measurement_ready_error())
            app.source_mode = "serial"
            session.connect(SimulatedPowerController(
                power.backend_spec("sim")))
            self.assertIsNotNone(app.measurement_ready_error())
            session.start_wave("square", 0.100, 0.0, 20.0, 30.0,
                               duration=5.0, source="2周期短测")
            self.assertIsNotNone(app.measurement_ready_error())
            session.stop_wave("stop")
            session.config.test_period = 45.0
            self.assertEqual(app.measurement_period(), 45.0)
            session.start_wave("square", 0.100, 0.0, 20.0, 30.0,
                               source="持续输出", continuous=True)
            self.assertIsNone(app.measurement_ready_error())
            self.assertEqual(app.measurement_period(), 30.0)
            session.close()
        finally:
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
