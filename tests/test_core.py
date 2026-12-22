"""核心模块的离线回归测试（不需要硬件）。

运行：python tests/test_core.py
"""
import json
import math
import pathlib
import struct
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pt1000_logger as dev                      # noqa: E402
import thermal_inversion as ti                   # noqa: E402
from core import (audio, calibration, conductance, monitor, ports,  # noqa: E402
                  presets, replay, reporting, runtime, storage,
                  switch_test, temperature_devices)
from ui import font_bundle, inkchart, theme          # noqa: E402


class TestFonts(unittest.TestCase):
    def test_bundled_fonts_and_licenses(self):
        fonts = ROOT / "fonts"
        for name in ("SourceHanSerifCN-VF.otf", "Cardo-Regular.ttf",
                     "Cardo-Bold.ttf", "Cardo-Italic.ttf",
                     "SourceHanSerif-OFL.txt", "Cardo-OFL.txt"):
            self.assertTrue((fonts / name).is_file(), name)
        self.assertIn("SIL Open Font License",
                      (fonts / "SourceHanSerif-OFL.txt").read_text(encoding="utf-8"))
        self.assertIn("SIL Open Font License",
                      (fonts / "Cardo-OFL.txt").read_text(encoding="utf-8"))
        if sys.platform == "win32" or sys.platform.startswith("linux"):
            registered = font_bundle.ensure_bundled_fonts()
            self.assertEqual(
                {pathlib.Path(item).name for item in registered},
                {"SourceHanSerifCN-VF.otf", "Cardo-Regular.ttf",
                 "Cardo-Bold.ttf", "Cardo-Italic.ttf"})

    def test_linux_fontconfig_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            system_config = pathlib.Path(tmp) / "system-fonts.conf"
            system_config.write_text("<fontconfig/>", encoding="utf-8")
            cache_dir = pathlib.Path(tmp) / "cache"
            text = font_bundle.linux_fontconfig_text(
                ROOT / "fonts", cache_dir=cache_dir,
                system_config=system_config)
            document = ET.fromstring(text)
            self.assertEqual(document.tag, "fontconfig")
            self.assertIn(str(system_config), text)
            self.assertIn(str(ROOT / "fonts"), text)
            self.assertIn("Source Han Serif CN VF", text)
            self.assertIn("<const>demibold</const>", text)


class TestPt1000(unittest.TestCase):
    def test_crc_and_request(self):
        # 手册示例：读第一通道，01 04 00 00 00 02 71 CB
        frame = dev.request(1)[:6]
        self.assertEqual(frame.hex(" ").upper(), "01 04 00 00 00 08")
        self.assertEqual(dev.request(1)[6:].hex(" ").upper(), "F1 CC")

    def test_parse_fault(self):
        # 真实回包：CH1 13.43 °C，CH2/3/4 开路（47 7F FF 00）
        frame = bytes.fromhex(
            "01 04 10 41 56 E1 48 47 7F FF 00 47 7F FF 00 47 7F FF 00 93 4B")
        values = dev.parse(frame)
        self.assertIsNotNone(values)
        self.assertAlmostEqual(values[0], 13.43, places=2)
        self.assertIsNone(values[1])
        self.assertIsNone(values[2])
        self.assertEqual(dev.missing(values), ["T_cold"])

    def test_bad_frame(self):
        self.assertIsNone(dev.parse(b""))
        self.assertIsNone(dev.parse(b"\x01\x04\x10" + bytes(18)))

    @staticmethod
    def _frame(channels, addr=1):
        payload = bytes([addr, 4, 16])
        for value in channels:
            payload += (b"\x47\x7f\xff\x00" if value is None
                        else struct.pack(">f", float(value)))
        return payload + dev.crc16(payload)

    def test_cold_on_ch3_is_selected(self):
        frame = self._frame([25.0, None, 24.0, 23.0])
        channels = dev.parse_channels(frame)
        self.assertIsNone(channels[1])
        self.assertAlmostEqual(channels[2], 24.0, places=4)
        name, value, ambiguous = dev.choose_cold(channels)
        self.assertEqual(name, "CH3")
        self.assertAlmostEqual(value, 24.0, places=4)
        self.assertFalse(ambiguous)
        values = dev.parse(frame)
        self.assertAlmostEqual(values[1], 24.0, places=4)
        self.assertEqual(dev.missing(values), [])

    def test_cold_both_channels_prefers_ch2_and_flags(self):
        frame = self._frame([25.0, 24.0, 23.5, 22.0])
        channels = dev.parse_channels(frame)
        name, value, ambiguous = dev.choose_cold(channels)
        self.assertEqual(name, "CH2")
        self.assertAlmostEqual(value, 24.0, places=4)
        self.assertTrue(ambiguous)
        self.assertAlmostEqual(dev.parse(frame)[1], 24.0, places=4)

    def test_no_cold_channel_is_reported(self):
        frame = self._frame([25.0, None, None, 22.0])
        name, value, ambiguous = dev.choose_cold(
            dev.parse_channels(frame))
        self.assertIsNone(name)
        self.assertIsNone(value)
        self.assertFalse(ambiguous)
        self.assertEqual(dev.missing(dev.parse(frame)), ["T_cold"])


class TestColdChannelSource(unittest.TestCase):
    def test_serial_source_locks_detected_cold_channel(self):
        from core.acquisition import SerialSource

        class FakeSerial:
            def __init__(self, frames):
                self.frames = list(frames)

            def reset_input_buffer(self):
                pass

            def write(self, _data):
                pass

            def read(self, _count):
                return self.frames.pop(0)

        source = SerialSource("FAKE")
        source.ser = FakeSerial([
            TestPt1000._frame([25.0, None, 24.0, 23.0]),
            TestPt1000._frame([25.0, 25.5, 24.5, 23.0]),
        ])
        first = source.read(0.0, 20.0)
        self.assertEqual(source.cold_channel, "CH3")
        self.assertFalse(source.cold_ambiguous)
        self.assertAlmostEqual(first[1], 24.0, places=4)
        second = source.read(0.0, 20.0)
        self.assertEqual(source.cold_channel, "CH3")
        self.assertTrue(source.cold_ambiguous)
        self.assertAlmostEqual(second[1], 24.5, places=4)
        self.assertEqual(source.cold_channel, "CH3")


class TestInversion(unittest.TestCase):
    def test_model_phase(self):
        ratio = ti.model_ratio(30.0, 1.15e-4, 0.045)
        self.assertAlmostEqual(abs(ratio), 0.547, places=2)
        self.assertAlmostEqual(np.degrees(-np.angle(ratio)), 76.1, delta=0.5)

    def test_point_stats_phase_near_branch_cut(self):
        period = 10.0
        t = np.arange(0, 8 * period, 1 / 5.0)
        omega = 2 * np.pi / period
        for phase_deg in (171.6, 180.0, 188.4):
            rng = np.random.default_rng(42)
            transfer = 0.2 * np.exp(1j * np.radians(phase_deg))
            hot = np.cos(omega * t) + rng.normal(0, 0.0005, t.size)
            cold = (transfer * np.exp(1j * omega * t)).real
            cold += rng.normal(0, 0.0005, t.size)
            _value, _s_log, s_phase = ti.point_stats(
                t, hot, cold, period, blocks=4)
            self.assertLess(np.degrees(s_phase), 0.2,
                            f"phase={phase_deg}° gave s_phase={np.degrees(s_phase):.3f}°")

    def test_fit_recovers_tau(self):
        rng = np.random.default_rng(3)
        periods = (20, 30, 45)
        points = []
        for period in periods:
            t, hot, cold = ti._synthetic(1.15e-4, period, 0.045, 0.10, 0.0,
                                         5.0, 0.006, rng, cycles=20, fs=5.0)
            t, hot, cold = ti.trim(t, hot, cold, period, 5)
            ratio, s_log, s_phase = ti.point_stats(t, hot, cold, period)
            points.append(dict(period=float(period), ratio=ratio,
                               s_log=s_log, s_phase=s_phase))
        result = ti.fit_points(points, ["alpha", "tau", "H"],
                               dict(alpha=1.2e-4, L=0.045, tau=0.0, H=1.0))
        self.assertAlmostEqual(result["values"]["alpha"] / 1.15e-4, 1.0, delta=0.01)
        self.assertAlmostEqual(result["values"]["tau"], 0.10, delta=0.03)

    def test_optional_ambient_regression_removes_common_drift(self):
        period = 30.0
        t = np.arange(0, 12 * period, 1 / 5.0)
        f = 1.0 / period
        transfer = ti.model_ratio(period, 1.15e-4, 0.045)
        hot_true = np.cos(2 * np.pi * f * t)
        cold_true = (transfer * np.exp(1j * 2 * np.pi * f * t)).real
        ambient = ((t / t[-1]) ** 2 + 0.1 * t / t[-1]
                   + 0.2 * np.sin(2 * np.pi * t / (5 * period)))
        hot = hot_true + 0.5 * ambient
        cold = cold_true + 0.8 * ambient
        default_ratio = ti.ratio(t, hot, cold, f)
        corrected = ti.ratio(t, hot, cold, f, ambient=ambient)
        self.assertGreater(abs(default_ratio - transfer), 1e-3)
        self.assertAlmostEqual(abs(corrected), abs(transfer), places=5)
        self.assertAlmostEqual(np.angle(corrected),
                               np.angle(transfer), places=5)
        corrected_stats, _s_log, _s_phase = ti.point_stats(
            t, hot, cold, period, ambient=ambient)
        self.assertAlmostEqual(abs(corrected_stats), abs(transfer), places=4)

    def test_dual_methods_reference_budget_and_amplitude_warning(self):
        rng = np.random.default_rng(7)
        points = []
        for period in (20, 30, 45, 60):
            t, hot, cold = ti._synthetic(
                1.15e-4, period, 0.045, 0.10, 0.0, 5.0, 0.006, rng,
                cycles=20, fs=5.0)
            t, hot, cold = ti.trim(t, hot, cold, period, 5)
            ratio, s_log, s_phase = ti.point_stats(t, hot, cold, period)
            points.append(dict(
                period=float(period), ratio=ratio, s_log=s_log, s_phase=s_phase,
                hot_amplitude=ti.fundamental_amplitude(t, hot, 1 / period)))
        info = ti.fit_methods(
            points, 8960, 385,
            start=dict(alpha=None, L=0.045, tau=0.0, H=None), dL=0.1)
        self.assertTrue(info["passed"])
        for key in ("phase", "amplitude", "reference"):
            self.assertAlmostEqual(
                info[key]["alpha"] / 1.15e-4, 1.0, delta=0.01)
        report = ti.format_methods_report(info)
        self.assertIn("相位法联合拟合", report)
        self.assertIn("幅值法联合拟合", report)
        self.assertIn("联合拟合双路偏差", report)
        self.assertIn("相位系统项", report)
        self.assertIn("H=0（固定）", report)
        self.assertIn("（B）H 自由：", report)
        self.assertEqual(info["reference"]["phase_system_deg"], 0.1)
        self.assertGreater(info["H_zero"]["alpha"], 0)
        self.assertGreater(info["H_free"]["alpha"], 0)
        self.assertTrue(ti.methods_for_json(info)["phase"]["alpha"] > 0)
        self.assertIn("H_zero", ti.methods_for_json(info))
        self.assertIn("H_free", ti.methods_for_json(info))

        shots = [dict(point) for point in points]
        shots[0]["hot_amplitude"] = 20.0
        warned = ti.fit_methods(
            shots, 8960, 385,
            start=dict(alpha=None, L=0.045, tau=0.0, H=None), dL=0.1)
        self.assertTrue(warned["points"][0]["hot_amplitude_warning"])
        self.assertTrue(any("加热端温度振幅" in item for item in warned["warnings"]))
        self.assertFalse(any("加热端温度振幅" in item for item in warned["failures"]))

    def test_h_free_unavailable_with_two_frequencies(self):
        rng = np.random.default_rng(8)
        points = []
        for period in (20, 30):
            t, hot, cold = ti._synthetic(
                1.15e-4, period, 0.045, 0.10, 0.0, 5.0, 0.006, rng,
                cycles=20, fs=5.0)
            t, hot, cold = ti.trim(t, hot, cold, period, 5)
            ratio, s_log, s_phase = ti.point_stats(t, hot, cold, period)
            points.append(dict(period=float(period), ratio=ratio,
                               s_log=s_log, s_phase=s_phase))
        info = ti.fit_methods(
            points, 8960, 385,
            start=dict(alpha=None, L=0.045, tau=0.0, H=None), dL=0.1)
        self.assertIsNotNone(info["H_zero"])
        self.assertIsNone(info["H_free"])
        self.assertIn("无法拟合", info["H_free_error"])
        self.assertIn("无法拟合", ti.format_methods_report(info))


class TestCalibration(unittest.TestCase):
    def test_store_and_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "calibration_chain.json"
            record = calibration.add_record({
                "name": "OFHC 标定样", "material": "铜 OFHC",
                "known_alpha": "1.15e-4", "known_alpha_sigma": "1e-6",
                "source": "标准值", "date": "2026-12-15",
                "wf_sigma": "5.8e7", "wf_temperature": "300",
                "lfa_alpha": "1.16e-4", "lfa_alpha_sigma": "3e-6",
                "lfa_source": "示例 LFA",
            }, path=path)
            self.assertAlmostEqual(record["wf_k"], 424.56, places=2)
            analysis = {
                "phase": {"alpha": 1.2075e-4, "sigma_alpha": 1e-6,
                          "s_alpha": 0.01, "k": 416.66, "sigma_k": 5.0},
                "amplitude": {"alpha": 1.15e-4, "sigma_alpha": 1e-6,
                              "s_alpha": 0.01, "k": 396.8, "sigma_k": 5.0},
                "combined": {"alpha": 1.16e-4, "sigma_alpha": 1e-6,
                             "s_alpha": 0.01, "k": 400.2, "sigma_k": 5.0},
                "reference": {"alpha": 1.16e-4, "s_alpha": 0.02},
                "warnings": ["温度振幅警告"], "failures": [], "passed": True,
            }
            link = calibration.compare_analysis(
                record, analysis, "/tmp/20261215_sample_铜OFHC",
                meta={"simulated": True, "sample": "铜 OFHC"})
            self.assertAlmostEqual(link["bias"]["phase"], 0.05, places=6)
            self.assertAlmostEqual(link["bias"]["amplitude"], 0.0, places=6)
            self.assertIn("wf", link)
            self.assertIn("lfa", link)
            self.assertEqual(link["standard"]["name"], "OFHC 标定样")
            calibration.add_link(record["id"], link, path=path)
            loaded = calibration.load_records(path)[0]
            self.assertEqual(len(loaded["links"]), 1)
            self.assertEqual(loaded["links"][0]["session_name"],
                             "20261215_sample_铜OFHC")
            sections = calibration.comparison_sections(loaded, loaded["links"][0])
            text = "\n".join(line for _key, _title, lines in sections
                             for line in lines)
            self.assertIn("系统偏差", text)
            self.assertIn("WF 交叉估算", text)
            self.assertIn("LFA 参考", text)
            # 编辑时保留已有比对记录
            updated = calibration.update_record(
                record["id"], {
                    "name": "OFHC 标定样（改）", "material": "铜 OFHC",
                    "known_alpha": "1.15e-4", "known_alpha_sigma": "1e-6",
                    "source": "标准值", "date": "2026-12-15",
                }, path=path)
            self.assertEqual(len(updated["links"]), 1)
            self.assertEqual(updated["name"], "OFHC 标定样（改）")
            with self.assertRaises(ValueError):
                calibration.validate_record({
                    "name": "缺 WF 温度", "known_alpha": "1.15e-4",
                    "wf_sigma": "5.8e7",
                })


class TestSwitch(unittest.TestCase):
    def _simulate(self, G, C=8.0, K=0.02, duration=600.0, dt=0.2):
        rng = np.random.default_rng(5)
        t = np.arange(0, duration, dt)
        th = 33 + 6 * np.sin(2 * np.pi * t / 120)
        tc = np.empty_like(t)
        tc[0] = 27
        for i in range(1, len(t)):
            tc[i] = tc[i - 1] + (G * (th[i - 1] - tc[i - 1])
                                 - K * (tc[i - 1] - 25)) / C * dt
        return t, th, tc + rng.normal(0, 0.01, len(t)), np.full_like(t, 25.0)

    def test_fit_conductance(self):
        t, th, tc, ta = self._simulate(1.5)
        result = switch_test.fit_conductance(t, th, tc, ta, capacity=8.0,
                                             capacity_sigma=0.16)
        self.assertAlmostEqual(result.conductance, 1.5, delta=0.05)
        self.assertAlmostEqual(result.leak, 0.02, delta=0.01)
        self.assertGreater(result.r2, 0.99)
        # σG 必须与 G 同为 W/K：回归项乘 C，C 的相对误差按 G·σC/C 加入。
        base = switch_test.fit_conductance(t, th, tc, ta, capacity=8.0,
                                           capacity_sigma=0.0)
        expected = math.hypot(base.sigma_g,
                              result.conductance * 0.16 / 8.0)
        self.assertAlmostEqual(result.sigma_g, expected, places=9)
        self.assertGreater(result.sigma_g, 0.02)
        self.assertAlmostEqual(result.sigma_g_combined, result.sigma_g, places=12)
        self.assertAlmostEqual(result.sigma_g_fit, base.sigma_g, places=12)
        self.assertAlmostEqual(result.sigma_g_capacity,
                               result.conductance * 0.16 / 8.0, places=12)
        self.assertAlmostEqual(result.sigma_g_expanded,
                               2.0 * result.sigma_g, places=12)
        self.assertTrue(np.isfinite(result.residual_dw))
        self.assertTrue(any("Durbin-Watson" in item for item in result.warnings))

    def test_missing_ambient_rows_are_reported(self):
        t, th, tc, ta = self._simulate(1.5)
        ta = ta.copy()
        ta[::10] = np.nan
        result = switch_test.fit_conductance(t, th, tc, ta, capacity=8.0,
                                             capacity_sigma=0.16)
        self.assertGreater(result.missing_ambient, 100)
        self.assertTrue(any("环境温度" in item for item in result.warnings))
        self.assertAlmostEqual(result.conductance, 1.5, delta=0.05)

    def test_calibrate_capacity(self):
        t, th, tc, ta = self._simulate(0.0, duration=600.0)
        power = np.where(t < 100, 0.0, 3.0)
        tc = np.empty_like(t)
        tc[0] = 25.0
        for i in range(1, len(t)):
            tc[i] = tc[i - 1] + (power[i - 1] - 0.02 * (tc[i - 1] - 25)) / 8.0 * 0.2
        C, K, sC, sK, r2, warnings = switch_test.calibrate_capacity(t, tc, ta, power)
        self.assertAlmostEqual(C, 8.0, delta=0.1)
        self.assertAlmostEqual(K, 0.02, delta=0.01)


class TestConductance(unittest.TestCase):
    def _points(self, periods=(20, 30, 45), G=1.5, K=0.02, C=8.0,
                tau=0.0, noise=0.002):
        rng = np.random.default_rng(4)
        points = []
        for period in periods:
            transfer = conductance.model_transfer(
                period, {"G": G, "K": K, "tau": tau}, C)
            amp = abs(transfer) * (1 + rng.normal(0, noise))
            phase = np.angle(transfer) + rng.normal(0, noise / 5)
            points.append({
                "period": float(period), "ratio": amp * np.exp(1j * phase),
                "s_log": 0.003, "s_phase": 0.001,
            })
        return points

    def test_k_zero_and_k_fit_are_both_reported(self):
        analysis = conductance.analyse_points(
            self._points(), 8.0, 0.16)
        self.assertEqual(set(analysis["results"]), {"k0", "kfit"})
        for key in ("k0", "kfit"):
            result = analysis["results"][key]
            self.assertTrue(result["ok"], result["error"])
            self.assertAlmostEqual(result["G"], 1.5, delta=0.08)
            self.assertGreater(result["sigma_G"], 0.0)
        self.assertEqual(analysis["results"]["k0"]["K"], 0.0)
        self.assertAlmostEqual(analysis["results"]["kfit"]["K"], 0.02,
                               delta=0.01)
        self.assertNotIn("switch_ratio", analysis)

    def test_positive_tau_reports_swapped_solution(self):
        points = self._points(
            periods=(1, 2, 4, 8, 16, 32, 64), G=1.5, K=0.0, C=50.0,
            tau=60.0, noise=0.0)
        analysis = conductance.analyse_points(points, 50.0, 0.0)
        self.assertTrue(analysis["ambiguous"])
        for key in ("k0", "kfit"):
            result = analysis["results"][key]
            self.assertTrue(result["ambiguous"])
            g_values = sorted((result["G"], result["alt_G"]))
            tau_values = sorted((result["tau"], result["alt_tau"]))
            self.assertAlmostEqual(g_values[0], 50.0 / 60.0, delta=0.005)
            self.assertAlmostEqual(g_values[1], 1.5, delta=0.005)
            self.assertAlmostEqual(tau_values[0], 50.0 / 1.5, delta=0.1)
            self.assertAlmostEqual(tau_values[1], 60.0, delta=0.1)
        self.assertIn("双解", analysis["report"])
        self.assertIn("互换", analysis["report"])

    def test_alternative_branch_preserves_k_ratio(self):
        points = self._points(
            periods=(1, 2, 4, 8, 16, 32, 64), G=1.5, K=0.02, C=50.0,
            tau=60.0, noise=0.0)
        analysis = conductance.analyse_points(points, 50.0, 0.0)
        self.assertTrue(analysis["ambiguous"])
        for key in ("k0", "kfit"):
            result = analysis["results"][key]
            self.assertTrue(result["ambiguous"])
            if key == "kfit":
                self.assertGreater(result["alt_K"], 0.0)
            else:
                self.assertEqual(result["alt_K"], 0.0)
            self.assertAlmostEqual(
                result["alt_G"] / (result["alt_G"] + result["alt_K"]),
                result["G"] / (result["G"] + result["K"]), places=5)

    def test_unknown_c_ref_also_reports_swapped_ratio(self):
        points = self._points(
            periods=(1, 2, 4, 8, 16, 32, 64), G=1.5, K=0.0, C=50.0,
            tau=60.0, noise=0.0)
        analysis = conductance.analyse_points(points, 0.0, 0.1)
        self.assertTrue(analysis["ambiguous"])
        result = analysis["results"]["k0"]
        self.assertTrue(result["ambiguous"])
        self.assertIsNone(result["alt_G"])
        self.assertIsNotNone(result["alt_G_over_C_ref"])
        self.assertIn("G′/C_ref", analysis["report"])

    def test_zero_tau_has_no_swapped_branch(self):
        analysis = conductance.analyse_points(
            self._points(tau=0.0, noise=0.0), 8.0, 0.16)
        self.assertFalse(analysis["ambiguous"])
        for result in analysis["results"].values():
            self.assertFalse(result["ambiguous"])

    def test_poor_data_says_cannot_fit(self):
        one = conductance.analyse_points(self._points(periods=(20,)), 8.0, 0.1)
        for result in one["results"].values():
            self.assertFalse(result["ok"])
            self.assertIn("无法拟合", result["error"])

    def test_missing_c_ref_gives_symbolic_ratio(self):
        points = self._points(G=1.5, K=0.02, C=8.0)
        analysis = conductance.analyse_points(points, 0.0, 0.1)
        self.assertTrue(analysis["C_ref_unknown"])
        self.assertIsNone(analysis["C_ref"])
        for key in ("k0", "kfit"):
            result = analysis["results"][key]
            self.assertTrue(result["ok"], result["error"])
            self.assertTrue(result["C_ref_unknown"])
            self.assertIsNone(result["G"])
            self.assertAlmostEqual(result["G_over_C_ref"], 1.5 / 8.0,
                                   delta=0.01)
        self.assertAlmostEqual(
            analysis["results"]["kfit"]["K_over_C_ref"], 0.02 / 8.0,
            delta=0.002)
        self.assertIsNone(analysis["results"]["kfit"]["K"])
        report = analysis["report"]
        self.assertIn("C_ref 未知", report)
        self.assertIn("G / C_ref", report)
        self.assertIn("K / C_ref", report)

    def test_report_lists_both_leak_models(self):
        analysis = conductance.analyse_points(self._points(), 8.0, 0.16)
        report = analysis["report"]
        self.assertIn("K=0（绝热近似）", report)
        self.assertIn("K 拟合", report)
        self.assertIn("不报告热导率", report)


class TestReplay(unittest.TestCase):
    def test_period_from_name(self):
        self.assertEqual(replay._period_from_name("raw_T20s.csv"), 20.0)
        self.assertEqual(
            replay._period_from_name("raw_T20s_20261214_221530.csv"), 20.0)
        self.assertEqual(
            replay._period_from_name("raw_T20s_20261214_221530_2.csv"), 20.0)
        self.assertEqual(
            replay._period_from_name("raw_T2.5s_20261214_221530.csv"), 2.5)
        self.assertEqual(
            replay._period_from_name("raw_T60s_20261214_221530_12.csv"), 60.0)
        self.assertIsNone(
            replay._period_from_name("raw_ON_1_20261214_221530.csv"))
        self.assertIsNone(replay._period_from_name("prompts_T20s_20261214.csv"))

    def test_point_from_raw_optional_ambient_regression(self):
        period = 30.0
        t = np.arange(0, 10 * period, 1 / 5.0)
        f = 1.0 / period
        transfer = ti.model_ratio(period, 1.15e-4, 0.045)
        hot = np.cos(2 * np.pi * f * t)
        cold = (transfer * np.exp(1j * 2 * np.pi * f * t)).real
        ambient = ((t / t[-1]) ** 2 + 0.1 * t / t[-1]
                   + 0.2 * np.sin(2 * np.pi * t / (5 * period)))
        hot = hot + 0.5 * ambient
        cold = cold + 0.8 * ambient
        with tempfile.TemporaryDirectory() as tmp:
            raw = pathlib.Path(tmp) / "raw_T30s_test.csv"
            lines = ["# skip=1", "time,T_hot,T_cold,T_amb"]
            lines.extend(
                f"{tt:.3f},{hh:.6f},{cc:.6f},{aa:.6f}"
                for tt, hh, cc, aa in zip(t, hot, cold, ambient))
            raw.write_text("\n".join(lines) + "\n", encoding="utf-8")
            baseline = replay.point_from_raw(raw, period, 1, ambient=False)
            corrected = replay.point_from_raw(raw, period, 1, ambient=True)
            self.assertGreater(abs(baseline["ratio"] - transfer), 1e-3)
            self.assertAlmostEqual(abs(corrected["ratio"]), abs(transfer), places=4)
            self.assertAlmostEqual(np.angle(corrected["ratio"]),
                                   np.angle(transfer), places=4)
            self.assertTrue(np.isfinite(
                corrected["ambient_drift_per_period"]))

    def test_switch_name(self):
        self.assertEqual(
            replay._switch_from_name("raw_ON_1_20261214_221530.csv"),
            ("1", "ON"))
        self.assertEqual(
            replay._switch_from_name("raw_OFF_1_20261214_221530_2.csv"),
            ("1", "OFF"))
        self.assertEqual(replay._switch_from_name("raw_CUSTOM_12.csv"),
                         ("12", "CUSTOM"))
        self.assertEqual(replay._switch_from_name("raw_ON.csv"), ("", "ON"))
        self.assertEqual(
            replay._switch_from_name("raw_ON_20261215_123456.csv"),
            ("", "ON"))
        self.assertEqual(
            replay._switch_from_name("raw_OFF_20261215_123456_2.csv"),
            ("", "OFF"))
        self.assertIsNone(
            replay._switch_from_name("raw_T20s_20261214_221530.csv"))

    def _write_sample_raw(self, directory, period, cycles=20,
                          stamp="20261214_221530"):
        rng = np.random.default_rng(7 + int(period))
        t, hot, cold = ti._synthetic(
            1.15e-4, period, 0.045, 0.10, 0.0, 5.0, 0.006, rng,
            cycles=cycles, fs=5.0)
        name = f"raw_T{period}s_{stamp}.csv"
        with open(directory / name, "w", encoding="utf-8") as handle:
            handle.write("# 丢弃=5\n")
            handle.write("time,T_hot,T_cold,T_amb\n")
            for row in zip(t, hot, cold, np.full_like(t, 25.0)):
                handle.write(",".join(f"{value:.6f}" for value in row) + "\n")
        return name

    def test_sample_points_reads_timestamped_raw(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / "session"
            directory.mkdir()
            storage.write_meta(directory, {"mode": "sample", "skip": 5})
            for period in (20, 30):
                self._write_sample_raw(directory, period)
            points, _meta = replay.sample_points(directory)
            self.assertEqual(sorted(p["period"] for p in points), [20.0, 30.0])
            outcome = replay.recompute_sample(directory)
            self.assertGreater(len(outcome["report"]), 0)
            self.assertIn("phase", outcome["analysis"])
            self.assertIn("amplitude", outcome["analysis"])
            self.assertIn("H_zero", outcome["analysis"])
            self.assertIn("H_free", outcome["analysis"])
            self.assertIn("H=0（固定）", outcome["report"])

    def test_short_raw_reports_value_error_instead_of_system_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / "session"
            directory.mkdir()
            storage.write_meta(directory, {"mode": "sample", "skip": 5})
            name = self._write_sample_raw(directory, 20, cycles=2)
            points, _meta = replay.sample_points(directory)
            self.assertEqual(points, [])
            with self.assertRaises(ValueError) as context:
                replay.recompute_sample(directory)
            message = str(context.exception)
            self.assertIn("不足 2 个有效频点", message)
            self.assertIn(name, message)

    def test_duplicate_period_keeps_latest_raw(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / "session"
            directory.mkdir()
            storage.write_meta(directory, {"mode": "sample", "skip": 5})
            old_20 = self._write_sample_raw(
                directory, 20, stamp="20261214_221530")
            new_20 = self._write_sample_raw(
                directory, 20, stamp="20261214_231530")
            raw_30 = self._write_sample_raw(
                directory, 30, stamp="20261214_231530")
            points, _meta = replay.sample_points(directory)
            self.assertEqual(
                [(point["period"], pathlib.Path(point["raw"]).name)
                 for point in points],
                [(20.0, new_20), (30.0, raw_30)])
            outcome = replay.recompute_sample(directory)
            self.assertEqual(outcome["points"], 2)
            self.assertEqual(outcome["duplicates"], [old_20])
            self.assertIn("同周期", outcome["report"])
            self.assertIn(old_20, outcome["report"])

    def test_only_same_period_files_rejected_after_dedupe(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / "session"
            directory.mkdir()
            storage.write_meta(directory, {"mode": "sample", "skip": 5})
            self._write_sample_raw(directory, 20, stamp="20261214_221530")
            self._write_sample_raw(directory, 20, stamp="20261214_231530")
            points, _meta = replay.sample_points(directory)
            self.assertEqual(len(points), 1)
            with self.assertRaises(ValueError) as context:
                replay.recompute_sample(directory)
            message = str(context.exception)
            self.assertIn("不足 2 个有效频点", message)
            self.assertIn("同周期旧文件", message)

    def test_aborted_raw_is_skipped_when_two_points_remain(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / "session"
            directory.mkdir()
            storage.write_meta(directory, {"mode": "sample", "skip": 5})
            self._write_sample_raw(directory, 20)
            self._write_sample_raw(directory, 30)
            short_name = self._write_sample_raw(directory, 45, cycles=2)
            outcome = replay.recompute_sample(directory)
            self.assertEqual(outcome["points"], 2)
            self.assertEqual([item["raw"] for item in outcome["skipped"]],
                             [short_name])
            self.assertIn("已跳过 1 个", outcome["report"])
            self.assertIn(short_name, outcome["report"])

    def _write_switch_raw(self, path, G, C=8.0, K=0.02, duration=600.0, dt=0.2):
        rng = np.random.default_rng(5)
        t = np.arange(0, duration, dt)
        hot = 33 + 6 * np.sin(2 * np.pi * t / 120)
        cold = np.empty_like(t)
        cold[0] = 27
        for i in range(1, len(t)):
            cold[i] = cold[i - 1] + (
                G * (hot[i - 1] - cold[i - 1])
                - K * (cold[i - 1] - 25)) / C * dt
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("time,T_hot,T_cold,T_amb\n")
            for index in range(len(t)):
                handle.write(
                    f"{t[index]:.3f},{hot[index]:.6f},"
                    f"{cold[index] + rng.normal(0, 0.01):.6f},25.0\n")

    def test_switch_grouped_by_object_and_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / "session"
            directory.mkdir()
            storage.write_meta(directory, {
                "mode": "switch", "C_J_per_K": 8.0, "sigma_C": 0.16,
                "C_origin": "未标定"})
            data = {
                ("1", "ON"): 1.5, ("1", "OFF"): 0.3,
                ("2", "ON"): 1.2, ("2", "OFF"): 0.2,
            }
            for (object_id, state), G in data.items():
                self._write_switch_raw(
                    directory / f"raw_{state}_{object_id}_20261214_221530.csv", G)
            # 旧的一份同名（对象+状态）数据不应被采用。
            self._write_switch_raw(
                directory / "raw_ON_1_20261214_215000.csv", 3.0)

            outcome = replay.recompute_switch(directory)
            results = outcome["results"]
            self.assertEqual(len(results), 4)
            self.assertEqual({(r["object"], r["state"]) for r in results},
                             set(data))
            for entry in results:
                self.assertEqual(entry["raw"],
                                 f"raw_{entry['state']}_{entry['object']}_20261214_221530.csv")
                self.assertAlmostEqual(
                    entry["G"], data[(entry["object"], entry["state"])],
                    delta=0.15)
                self.assertTrue(any("未标定" in warning
                                    for warning in entry["warnings"]))
            self.assertNotIn("comparisons", outcome)

    def test_switch_does_not_compare_different_objects(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / "session"
            directory.mkdir()
            storage.write_meta(directory, {
                "mode": "switch", "C_J_per_K": 8.0, "sigma_C": 0.16})
            self._write_switch_raw(
                directory / "raw_ON_1_20261214_221530.csv", 1.5)
            self._write_switch_raw(
                directory / "raw_OFF_2_20261214_221530.csv", 0.3)
            outcome = replay.recompute_switch(directory)
            self.assertEqual(len(outcome["results"]), 2)
            self.assertNotIn("comparisons", outcome)

    def test_legacy_switch_names_still_recompute(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / "session"
            directory.mkdir()
            storage.write_meta(directory, {
                "mode": "switch", "C_J_per_K": 8.0, "sigma_C": 0.16})
            self._write_switch_raw(directory / "raw_ON.csv", 1.5)
            self._write_switch_raw(directory / "raw_OFF.csv", 0.3)
            outcome = replay.recompute_switch(directory)
            self.assertEqual(
                {(r["object"], r["state"]) for r in outcome["results"]},
                {("", "ON"), ("", "OFF")})
            self.assertNotIn("comparisons", outcome)

    def test_switch_new_names_group_under_meta_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / "session"
            directory.mkdir()
            storage.write_meta(directory, {
                "mode": "switch", "object": "铜样品A",
                "C_J_per_K": 8.0, "sigma_C": 0.16})
            self._write_switch_raw(
                directory / "raw_ON_20261215_123456.csv", 1.5)
            self._write_switch_raw(
                directory / "raw_OFF_20261215_123456.csv", 0.3)
            outcome = replay.recompute_switch(directory)
            self.assertEqual(
                {(r["object"], r["state"]) for r in outcome["results"]},
                {("铜样品A", "ON"), ("铜样品A", "OFF")})


    def _write_conductance_raw(self, directory, period, G=1.5, K=0.02,
                               C=1.0, cycles=8, dt=0.1,
                               stamp="20261216_000000"):
        t = np.arange(0.0, cycles * period, dt)
        transfer = conductance.model_transfer(
            period, {"G": G, "K": K, "tau": 0.0}, C)
        hot = 25.0 + 5.0 * np.cos(2 * np.pi * t / period)
        cold = 25.0 + 5.0 * np.real(
            transfer * np.exp(1j * 2 * np.pi * t / period))
        name = f"raw_T{period}s_{stamp}.csv"
        with open(directory / name, "w", encoding="utf-8") as handle:
            handle.write("# 丢弃=0\n")
            handle.write("time,T_hot,T_cold,T_amb\n")
            for row in zip(t, hot, cold, np.full_like(t, 25.0)):
                handle.write(",".join(f"{value:.6f}" for value in row) + "\n")
        return name

    def test_recompute_dynamic_conductance(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp) / "session"
            directory.mkdir()
            storage.write_meta(directory, {
                "mode": "switch", "model_version": conductance.MODEL_VERSION,
                "object": "动态测试", "C_ref": 1.0, "sigma_C_ref": 0.01,
                "C_origin": "用户输入", "skip": 0, "source": "SIM",
            })
            for period in (2.0, 3.0, 4.0):
                self._write_conductance_raw(directory, period)
            outcome = replay.recompute_conductance(directory)
            self.assertEqual(outcome["points"], 3)
            self.assertIn("K=0", outcome["report"])
            self.assertIn("K 拟合", outcome["report"])
            result = outcome["analysis"]["results"]["kfit"]
            self.assertTrue(result["ok"], result["error"])
            self.assertAlmostEqual(result["G"], 1.5, delta=0.1)
            self.assertAlmostEqual(result["K"], 0.02, delta=0.02)
            unknown = replay.recompute_conductance(directory, c_ref=0.0)
            self.assertTrue(unknown["analysis"]["C_ref_unknown"])
            self.assertIsNone(unknown["analysis"]["C_ref"])
            self.assertIn("G / C_ref", unknown["report"])
            self.assertIsNone(unknown["params"]["C_ref"])


class TestAudio(unittest.TestCase):
    def test_prompt_assets_are_packaged(self):
        for kind in ("heat", "cool"):
            path = audio.sound_path(kind)
            self.assertTrue(path.is_file(), str(path))
            with path.open("rb") as handle:
                self.assertEqual(handle.read(4), b"RIFF")
                handle.seek(8)
                self.assertEqual(handle.read(4), b"WAVE")


class TestPresets(unittest.TestCase):
    def test_builtin_and_custom(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "sample_presets.json"
            saved = presets.save_custom("黄铜 H62", {
                "rho": 8500, "cp": 395, "dL": 0.1,
                "periods": "45, 20, 30, 20", "alpha": 3.5e-5,
            }, path=path)
            self.assertEqual(saved["periods"], "20, 30, 45")
            custom = presets.load_custom(path)
            self.assertEqual(custom["黄铜 H62"]["rho"], 8500)
            merged = presets.all_presets(path)
            self.assertIn("黄铜 H62", merged)
            self.assertIn("铜 OFHC", merged)
            self.assertEqual(list(merged)[:3], ["铜 OFHC", "铝 6061", "不锈钢 304"])

    def test_invalid_and_reserved_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "sample_presets.json"
            values = {"rho": 8500, "cp": 395, "dL": 0.1,
                      "periods": "20, 30, 45", "alpha": 3.5e-5}
            for name in ("", "铜 OFHC", presets.NEW_PRESET):
                with self.assertRaises(ValueError):
                    presets.save_custom(name, values, path=path)
            for change in ({"rho": 20}, {"cp": 1},
                           {"periods": "20"}, {"periods": "abc"},
                           {"alpha": 0}):
                bad = dict(values, **change)
                with self.assertRaises(ValueError):
                    presets.save_custom("黄铜", bad, path=path)
            self.assertFalse(path.exists())

    def test_bad_file_does_not_break_startup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "sample_presets.json"
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(presets.load_custom(path), {})
            self.assertIn("铜 OFHC", presets.all_presets(path))


class TestStorage(unittest.TestCase):
    def test_old_mode_name_displays_new_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, _ = storage.new_session(
                storage.MODE_SWITCH, "旧记录", base=tmp)
            storage.write_meta(directory, {
                "mode": storage.MODE_SWITCH,
                "mode_name": "热开关整机",
            })
            items = storage.list_sessions(base=tmp)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["mode_name"], "整体测量")

    def test_session_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, raw = storage.new_session("sample", "铜 OFHC", base=tmp)
            storage.write_meta(directory, {"mode": "sample", "label": "铜 OFHC"})
            with open(raw, "w", encoding="utf-8") as handle:
                handle.write("time,T_hot,T_cold,T_amb\n0,25,24,22\n1,26,25,22\n")
            t, hot, cold, amb = storage.read_raw(raw)
            self.assertEqual(len(t), 2)
            meta = storage.read_meta(directory)
            self.assertEqual(meta["mode"], "sample")
            items = storage.list_sessions(base=tmp)
            self.assertEqual(len(items), 1)
            self.assertFalse(items[0]["simulated"])

    def test_simulated_goes_to_other_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            d_sim, _ = storage.new_session("sample", "x", base=tmp, simulated=True)
            d_real, _ = storage.new_session("sample", "y", base=tmp, simulated=False)
            self.assertEqual(d_sim.parent.name, "simulations")
            self.assertEqual(d_real.parent.name, "experiments")

    def test_delete_session_only_inside_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, _ = storage.new_session("sample", "x", base=tmp)
            storage.delete_session(directory, base=tmp)
            self.assertFalse(directory.exists())
            with self.assertRaises(ValueError):
                storage.delete_session(tmp, base=tmp)
            with self.assertRaises(FileNotFoundError):
                storage.delete_session(directory, base=tmp)

    def test_blank_ambient_rows_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "raw_T20s_test.csv"
            path.write_text(
                "time,T_hot,T_cold,T_amb\n"
                "0,25,24,\n"
                "1,26,25,22\n", encoding="utf-8")
            t, hot, cold, ambient = storage.read_raw(path)
            self.assertEqual(len(t), 2)
            self.assertTrue(np.isnan(ambient[0]))
            self.assertAlmostEqual(ambient[1], 22.0)


class TestReporting(unittest.TestCase):
    def test_switch_report_sections_and_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, _ = storage.new_session(
                storage.MODE_SWITCH, "ON · 对象1", base=tmp, simulated=True)
            storage.write_meta(directory, {
                "mode": storage.MODE_SWITCH, "simulated": True,
                "state": "ON（充氦导通）", "object_id": 1,
                "C_J_per_K": 8.0, "sigma_C": 0.16,
                "C_origin": "电标定（本程序计算）",
                "duration_s": 600.0, "dt_s": 0.5, "source": "SIM",
            })
            raw = directory / "raw_ON_1_20261215_000000.csv"
            raw.write_text(
                "# 模式=热开关整机, 对象=1, 状态=ON（充氦导通）\n"
                "# 采样间隔=0.5s, 时长=600s, 数据源=SIM\n"
                "time,T_hot,T_cold,T_amb\n"
                "0,30.0,25.0,25.0\n0.5,30.1,25.1,25.0\n",
                encoding="utf-8")
            storage.write_result(directory, {
                "mode": storage.MODE_SWITCH, "state": "ON（充氦导通）",
                "object_id": 1, "raw": str(raw),
                "G0": 1.5, "G": 1.5, "K0": 0.02, "leak": 0.02,
                "sigma_G": 0.03, "sigma_G_fit": 0.001,
                "sigma_G_combined": 0.03, "sigma_G_expanded": 0.06,
                "sigma_K": 0.0004, "sigma_K_fit": 0.00001,
                "sigma_K_combined": 0.0004, "sigma_K_expanded": 0.0008,
                "r2": 0.999, "condition": 100.0, "residual_dw": 0.34,
                "missing_ambient": 0, "C": 8.0, "sigma_C": 0.16,
                "C_origin": "电标定（本程序计算）",
                "warnings": ["残差存在正自相关（Durbin-Watson=0.34）"],
            })
            document = reporting.from_session(directory)
            self.assertEqual([s.key for s in document.sections],
                             ["monitor", "inputs", "results"])
            text = document.render_text()
            self.assertLess(text.index("一、监测到的数据"),
                            text.index("二、须填写的参数"))
            self.assertLess(text.index("二、须填写的参数"),
                            text.index("三、最终结果"))
            self.assertIn(raw.name, text)
            self.assertIn("C = 8.000 ± 0.160 J/K", text)
            self.assertIn("G0（未加不确定度）= 1.5000 W/K", text)
            self.assertIn("仅回归", text)
            self.assertIn("扩展 U(k=2", text)
            self.assertIn("Durbin-Watson", text)

    def test_switch_multistate_report_without_ratio(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, _ = storage.new_session(
                storage.MODE_SWITCH, "铜样品A", base=tmp)
            storage.write_meta(directory, {
                "mode": storage.MODE_SWITCH, "simulated": True,
                "object": "铜样品A", "label": "铜样品A",
                "C_J_per_K": 8.0, "sigma_C": 0.16,
                "C_origin": "电标定（本程序计算）",
                "duration_s": 600.0, "dt_s": 0.5, "source": "SIM",
            })
            raw_on = directory / "raw_ON_20261215_000000.csv"
            raw_off = directory / "raw_OFF_20261215_000000.csv"
            for raw, state in ((raw_on, "ON（充氦导通）"),
                               (raw_off, "OFF（抽气断开）")):
                raw.write_text(
                    f"# 模式=整体测量, 对象=铜样品A, 状态={state}\n"
                    "# 采样间隔=0.5s, 时长=600s, 数据源=SIM\n"
                    "time,T_hot,T_cold,T_amb\n"
                    "0,30.0,25.0,25.0\n0.5,30.1,25.1,25.0\n",
                    encoding="utf-8")
            storage.write_result(directory, {
                "mode": storage.MODE_SWITCH,
                "object": "铜样品A", "label": "铜样品A",
                "states": {
                    "ON（充氦导通）": {
                        "state": "ON（充氦导通）", "raw": str(raw_on),
                        "G0": 1.5, "G": 1.5, "K0": 0.02,
                        "sigma_G_combined": 0.03,
                        "sigma_K_combined": 0.001, "r2": 0.99,
                        "warnings": [],
                    },
                    "OFF（抽气断开）": {
                        "state": "OFF（抽气断开）", "raw": str(raw_off),
                        "G0": 0.3, "G": 0.3, "K0": 0.01,
                        "sigma_G_combined": 0.01,
                        "sigma_K_combined": 0.001, "r2": 0.98,
                        "warnings": [],
                    },
                },
                "switch_ratio": {
                    "a": "ON（充氦导通）", "b": "OFF（抽气断开）",
                    "ratio": 5.0, "sigma_ratio": 0.2, "gain_db": 14.0,
                },
            })
            text = reporting.from_session(directory).render_text()
            self.assertIn("模式：整体测量（模式 B）", text)
            self.assertIn("对象名称：铜样品A", text)
            self.assertIn("ON（充氦导通）：", text)
            self.assertIn("OFF（抽气断开）：", text)
            self.assertNotIn("开关比", text)
            self.assertNotIn("对象编号", text)
            self.assertIn(raw_on.name, text)
            self.assertIn(raw_off.name, text)

    def test_dynamic_conductance_report_has_both_k_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, _ = storage.new_session(
                storage.MODE_SWITCH, "动态样品", base=tmp)
            raw = directory / "raw_T20s_20261216_000000.csv"
            raw.write_text(
                "# 丢弃=0\n"
                "time,T_hot,T_cold,T_amb\n"
                "0,25,25,25\n0.1,25.1,25.0,25\n",
                encoding="utf-8")
            points = []
            for period in (20.0, 30.0):
                transfer = conductance.model_transfer(
                    period, {"G": 1.5, "K": 0.02, "tau": 0.0}, 8.0)
                points.append({
                    "period": period, "ratio": transfer,
                    "s_log": 0.003, "s_phase": 0.001,
                })
            analysis = conductance.analyse_points(points, 8.0, 0.16)
            storage.write_meta(directory, {
                "mode": storage.MODE_SWITCH, "simulated": True,
                "model_version": conductance.MODEL_VERSION,
                "object": "动态样品", "C_ref": 8.0,
                "sigma_C_ref": 0.16, "C_origin": "用户输入",
                "source": "SIM",
            })
            storage.write_result(directory, {
                "mode": storage.MODE_SWITCH,
                "model_version": conductance.MODEL_VERSION,
                "object": "动态样品", "label": "动态样品",
                "C_ref": 8.0, "sigma_C_ref": 0.16,
                "C_origin": "用户输入",
                "points": [{
                    "period": 20.0, "ratio_re": 0.5, "ratio_im": -0.3,
                    "cycles": 5, "raw": str(raw), "hot_amplitude": 5.0,
                }],
                "results": analysis["results"],
                "report": analysis["report"],
            })
            text = reporting.from_session(directory).render_text()
            self.assertIn("两端动态热导", text)
            self.assertIn("C_ref = 8.000 ± 0.160 J/K", text)
            self.assertIn("K=0（绝热近似）", text)
            self.assertIn("K 拟合", text)
            self.assertNotIn("开关比", text)
            self.assertNotIn("状态：ON", text)

    def test_dynamic_report_missing_c_ref_keeps_symbol(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, _ = storage.new_session(
                storage.MODE_SWITCH, "未知C", base=tmp)
            raw = directory / "raw_T20s_20261216_000000.csv"
            raw.write_text(
                "# 丢弃=0\n"
                "time,T_hot,T_cold,T_amb\n"
                "0,25,25,25\n0.1,25.1,25.0,25\n",
                encoding="utf-8")
            points = []
            for period in (20.0, 30.0):
                transfer = conductance.model_transfer(
                    period, {"G": 1.5, "K": 0.02, "tau": 0.0}, 8.0)
                points.append({
                    "period": period, "ratio": transfer,
                    "s_log": 0.003, "s_phase": 0.001,
                })
            analysis = conductance.analyse_points(points, 0.0, 0.0)
            storage.write_meta(directory, {
                "mode": storage.MODE_SWITCH, "simulated": True,
                "model_version": conductance.MODEL_VERSION,
                "object": "未知C", "C_ref": 0.0, "C_ref_unknown": True,
                "C_origin": "用户输入", "source": "SIM",
            })
            storage.write_result(directory, {
                "mode": storage.MODE_SWITCH,
                "model_version": conductance.MODEL_VERSION,
                "object": "未知C", "label": "未知C",
                "C_ref": None, "C_ref_unknown": True,
                "C_ref_symbol": "C_ref", "C_origin": "用户输入",
                "points": [{
                    "period": 20.0, "ratio_re": 0.5, "ratio_im": -0.3,
                    "cycles": 5, "raw": str(raw),
                }],
                "results": analysis["results"],
                "report": analysis["report"],
            })
            text = reporting.from_session(directory).render_text()
            self.assertIn("C_ref = 未知", text)
            self.assertIn("G / C_ref", text)
            self.assertIn("K / C_ref", text)
            self.assertIn("G = C_ref", text)
            self.assertNotIn("开关比", text)

    def test_sample_report_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, _ = storage.new_session(
                storage.MODE_SAMPLE, "铜 OFHC", base=tmp)
            storage.write_meta(directory, {
                "mode": storage.MODE_SAMPLE, "label": "铜 OFHC",
                "sample": "铜 OFHC", "L_mm": 45.0, "dL_mm": 0.1,
                "rho": 8960, "cp": 385, "skip": 5, "cycles": 30,
                "dt_s": 0.2, "prompt": True, "source": "COM3",
            })
            raw = directory / "raw_T20s_20261215_000000.csv"
            raw.write_text(
                "# 样品=铜 OFHC, L=45.00mm, dL=0.10mm, rho=8960, cp=385\n"
                "# 周期=20s, 采样间隔=0.2s, 丢弃=5, 采集=30, 数据源=COM3\n"
                "time,T_hot,T_cold,T_amb\n0,25.0,25.0,25.0\n0.2,25.1,25.0,25.0\n",
                encoding="utf-8")
            storage.write_result(directory, {
                "mode": storage.MODE_SAMPLE, "passed": True,
                "points": [{"period": 20.0, "cycles": 30, "raw": str(raw),
                            "ratio_re": 0.3, "ratio_im": -0.4}],
                "L_mm": 45.0, "dL_mm": 0.1, "rho": 8960, "cp": 385,
                "skip": 5, "cycles": 30, "dt_s": 0.2, "prompt": True,
                "report": "α = 1.1500e-04 m²/s\n判定：通过",
            })
            document = reporting.from_session(directory)
            text = document.render_text()
            self.assertIn(raw.name, text)
            self.assertIn("L = 45.00 mm；dL = 0.10 mm", text)
            self.assertIn("ρ = 8960 kg/m³；cp = 385 J/(kg·K)", text)
            self.assertIn("丢弃周期数：5；采集周期数：30", text)
            self.assertIn("测点 T=20 s", text)
            self.assertIn("α = 1.1500e-04", text)
            self.assertIn("判定：通过", text)

    def test_sample_report_records_legacy_power_excitation(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, _ = storage.new_session(
                storage.MODE_SAMPLE, "铜 OFHC", base=tmp)
            storage.write_meta(directory, {
                "mode": storage.MODE_SAMPLE, "label": "铜 OFHC",
                "sample": "铜 OFHC", "L_mm": 45.0, "dL_mm": 0.1,
                "rho": 8960, "cp": 385, "skip": 5, "cycles": 30,
                "dt_s": 0.2, "prompt": True, "tec_auto": True,
            })
            storage.write_result(directory, {
                "mode": storage.MODE_SAMPLE, "passed": True,
                "points": [{
                    "period": 20.0, "cycles": 30, "ratio_re": 0.3,
                    "ratio_im": -0.4, "tec_enabled": True,
                    "tec_waveform": "square", "tec_amplitude_mA": 50.0,
                    "tec_compliance_hit": True,
                }],
                "L_mm": 45.0, "dL_mm": 0.1, "rho": 8960, "cp": 385,
                "skip": 5, "cycles": 30, "dt_s": 0.2,
                "prompt": True, "tec_auto": True,
                "report": "α = 1.1500e-04 m²/s\n判定：通过",
            })
            text = reporting.from_session(directory).render_text()
            self.assertIn("电源 自动输出：开", text)
            self.assertIn("每半周期提示音：开", text)
            self.assertIn("电源 方波 50% ±50.00 mA", text)
            self.assertIn("COMPLIANCE（实际电流可能低于设定）", text)

    def test_sample_report_uses_recorded_power_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, _ = storage.new_session(
                storage.MODE_SAMPLE, "铜 OFHC", base=tmp)
            storage.write_meta(directory, {
                "mode": storage.MODE_SAMPLE, "label": "铜 OFHC",
                "sample": "铜 OFHC", "L_mm": 45.0, "dL_mm": 0.1,
                "rho": 8960, "cp": 385, "skip": 5, "cycles": 30,
                "dt_s": 0.2, "prompt": True, "tec_auto": True,
                "tec_source": "高流模拟",
            })
            storage.write_result(directory, {
                "mode": storage.MODE_SAMPLE, "passed": True,
                "points": [{
                    "period": 20.0, "cycles": 30, "ratio_re": 0.3,
                    "ratio_im": -0.4, "tec_enabled": True,
                    "tec_source": "高流模拟",
                    "tec_waveform": "square", "tec_amplitude_mA": 8000.0,
                }],
                "L_mm": 45.0, "dL_mm": 0.1, "rho": 8960, "cp": 385,
                "skip": 5, "cycles": 30, "dt_s": 0.2,
                "prompt": True, "tec_auto": True,
                "tec_source": "高流模拟",
                "ambient_correction": True,
                "ambient_correction_method": "CH4 T_amb 作为额外基线回归项（仅分析）",
                "report": "α = 1.1500e-04 m²/s",
            })
            text = reporting.from_session(directory).render_text()
            self.assertIn("高流模拟 自动输出：开", text)
            self.assertIn("高流模拟 方波 50% ±8000.00 mA", text)
            self.assertIn("环境漂移校正：已启用", text)


    def test_external_power_and_role_mapping_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory, _ = storage.new_session(
                storage.MODE_SAMPLE, "铜 OFHC", base=tmp)
            storage.write_meta(directory, {
                "mode": storage.MODE_SAMPLE, "label": "铜 OFHC",
                "sample": "铜 OFHC", "L_mm": 45.0, "dL_mm": 0.1,
                "rho": 8960, "cp": 385, "skip": 5, "cycles": 30,
                "dt_s": 0.2, "source": "COM3+COM4",
                "power_control": "external_manual", "tec_auto": True,
                "tec_source": "模拟电源",
                "channel_map": [
                    {"role": "hot", "label": "加热端", "port": "COM3",
                     "channel": 1, "profile_label": "PT1000 四通道模块",
                     "unit_id": 1},
                    {"role": "cold", "label": "冷端", "port": "COM4",
                     "channel": 2, "profile_label": "PT1000 四通道模块",
                     "unit_id": 1},
                ],
                "channel_map_text": "加热端 COM3·CH1；冷端 COM4·CH2",
            })
            raw = directory / "raw_T20s_20261215_000000.csv"
            raw.write_text(
                "# 通道映射=加热端 COM3·CH1；冷端 COM4·CH2\n"
                "time,T_hot,T_cold,T_amb\n"
                "0,30.0,25.0,\n0.2,30.1,25.1,\n",
                encoding="utf-8")
            storage.write_result(directory, {
                "mode": storage.MODE_SAMPLE, "passed": True,
                "points": [{
                    "period": 20.0, "cycles": 30, "raw": str(raw),
                    "ratio_re": 0.3, "ratio_im": -0.4,
                    "tec_enabled": True, "tec_source": "模拟电源",
                    "tec_waveform": "square", "tec_amplitude_mA": 50.0,
                }],
                "L_mm": 45.0, "dL_mm": 0.1, "rho": 8960, "cp": 385,
                "skip": 5, "cycles": 30, "dt_s": 0.2,
                "power_control": "external_manual", "tec_auto": True,
                "tec_source": "模拟电源",
                "report": "α = 1.1500e-04 m²/s",
            })
            text = reporting.from_session(directory).render_text()
            self.assertIn("电源控制：外部手动", text)
            self.assertIn("测量时电源输出：开", text)
            self.assertNotIn("自动输出：", text)
            self.assertNotIn("每半周期提示音", text)
            self.assertIn(
                "通道角色：加热端 = COM3 · CH1（PT1000 四通道模块，地址 1）；"
                "冷端 = COM4 · CH2（PT1000 四通道模块，地址 1）；"
                "环境 未指定（可选）。", text)
            self.assertNotIn("CH2/CH3 冷端（程序自动检测", text)


class TestMonitor(unittest.TestCase):
    def test_channel_health_states(self):
        now = 100.0
        self.assertEqual(monitor.channel_health(None, None, now), "waiting")
        self.assertEqual(monitor.channel_health(25.0, 99.5, now), "ok")
        self.assertEqual(monitor.channel_health(900.0, 99.5, now), "abnormal")
        self.assertEqual(monitor.channel_health(-300.0, 99.5, now), "abnormal")
        self.assertEqual(monitor.channel_health(None, 99.5, now), "open")
        self.assertEqual(monitor.channel_health(25.0, 90.0, now), "stale")

    def test_runner_reads_only_in_memory(self):
        class FakeSource:
            name = "FAKE"

            def __init__(self):
                self.opened = False
                self.closed = False

            def open(self):
                self.opened = True

            def close(self):
                self.closed = True

            def read(self, t, period):
                return [25.0, 24.5, 23.0]

        source = FakeSource()
        runner = monitor.MonitorRunner(source, interval=0.01)
        runner.start()
        try:
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                snapshot = runner.snapshot()
                if snapshot.frames > 0:
                    break
                time.sleep(0.01)
            self.assertTrue(source.opened)
            self.assertGreater(snapshot.frames, 0)
            self.assertEqual(snapshot.values, (25.0, 24.5, 23.0, None))
            self.assertTrue(snapshot.history)
            self.assertIsNone(snapshot.last_error)
        finally:
            runner.stop()
        self.assertTrue(source.closed)
        self.assertFalse(runner.snapshot().running)


class TestPorts(unittest.TestCase):
    def test_virtual_filter(self):
        self.assertTrue(ports._is_virtual(
            {"hwid": "BTHENUM\\{...}", "description": "Standard Serial over Bluetooth"}))
        self.assertFalse(ports._is_virtual(
            {"hwid": "USB VID:PID=1A86:55D3", "description": "USB-Enhanced-SERIAL CH343"}))

    def test_probe_missing_port(self):
        self.assertIsNone(ports.probe_module("COM_NOT_EXIST", timeout=0.05))


class TestTheme(unittest.TestCase):
    def test_cardo_visual_balance_constants(self):
        # Cardo 是当前拉丁/数字字族；笔画偏轻，独立数字字号比中文大一档。
        self.assertEqual(theme.LATIN_FAMILY, "Cardo")
        self.assertEqual(theme.LATIN_WEIGHT, "bold")
        if sys.platform.startswith("linux"):
            self.assertEqual(theme.CJK_FAMILY, "Source Han Serif CN VF")
            self.assertEqual(theme.EDITOR_FAMILY, "DejaVu Sans Mono")
        else:
            self.assertIn("SemiBold", theme.CJK_FAMILY)
            self.assertEqual(theme.EDITOR_FAMILY, "Consolas")
        self.assertGreater(theme.SIZE["lat"], theme.SIZE["cjk"])
        self.assertGreater(theme.SIZE["lat_value"], theme.SIZE["cjk_value"])
        self.assertLess(theme.SIZE["lat_tick"], theme.SIZE["lat"])
        self.assertGreater(theme.SIZE["cjk_headline"], theme.SIZE["cjk"])
        self.assertLess(theme.SIZE["cjk_meta"], theme.SIZE["cjk"])

    def test_english_german_use_cardo(self):
        for language in ("en", "de"):
            self.assertEqual(theme.ui_font_family(language), "Cardo")
            self.assertEqual(theme.ui_font_weight(language), "bold")
        for language in ("zh", "zh-Hant"):
            self.assertEqual(theme.ui_font_family(language),
                             theme.CJK_DEFAULT_FAMILY)
            self.assertEqual(theme.ui_font_weight(language), "normal")

    def test_temperature_display_pair(self):
        self.assertEqual(theme.temp_text(25.0, 2), "25.00 °C")
        self.assertEqual(theme.temp_text(25.0, 2, "K"), "298.15 K")
        self.assertEqual(theme.dual_temp_text(25.0, 2), "25.00 °C / 298.15 K")
        self.assertEqual(theme.temp_text(25.123, 3, "K"), "298.273 K")
        self.assertEqual(theme.temp_text(None), "—")
        self.assertEqual(theme.temp_text(float("nan")), "—")

    def test_night_palette_preserves_brand_colours(self):
        light = theme.palette("light")
        dark = theme.palette("dark")
        self.assertEqual(light["BG"], "#F5F0E6")
        self.assertEqual(light["GOLD"], "#C6A66B")
        self.assertEqual(dark["BG"], "#1D1B18")
        self.assertEqual(dark["PANEL"], "#24211D")
        self.assertEqual(dark["FIELD"], "#171614")
        self.assertEqual(dark["CHART"], "#24211D")
        self.assertEqual(dark["INK"], "#EEE6D5")
        self.assertEqual(dark["HAIR"], "#3B352C")
        self.assertEqual(dark["GOLD"], "#C6A66B")
        self.assertEqual(dark["BRICK"], "#C25A4B")
        self.assertEqual(theme.normalize_theme("夜间"), "dark")
        self.assertEqual(theme.normalize_theme("DAY"), "light")
        self.assertEqual(theme.normalize_theme("unknown"), theme.DEFAULT_THEME)

    def test_theme_preference_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "ui_theme.json"
            self.assertTrue(theme.save_theme_preference("dark", path))
            self.assertEqual(theme.load_theme_preference(path), "dark")
            self.assertTrue(theme.save_theme_preference("light", path))
            self.assertEqual(theme.load_theme_preference(path), "light")
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(theme.load_theme_preference(path),
                             theme.DEFAULT_THEME)

    def test_set_theme_switches_globals_and_restores(self):
        original = theme.current_theme()
        try:
            theme.set_theme("dark")
            self.assertEqual(theme.current_theme(), "dark")
            self.assertEqual(theme.BG, "#1D1B18")
            self.assertEqual(theme.color("CHART"), "#24211D")
            theme.set_theme("light")
            self.assertEqual(theme.current_theme(), "light")
            self.assertEqual(theme.BG, "#F5F0E6")
        finally:
            theme.set_theme(original)

    def test_theme_launch_arguments(self):
        from thermal_gui import requested_theme
        self.assertEqual(requested_theme(["--night"]), "dark")
        self.assertEqual(requested_theme(["--day"]), "light")
        self.assertEqual(requested_theme(["--theme", "dark"]), "dark")
        self.assertEqual(requested_theme(["--theme=night"]), "dark")
        self.assertEqual(requested_theme(["--theme=bad"]), None)
        self.assertEqual(requested_theme(["--unknown"]), None)


class TestInkChart(unittest.TestCase):
    def test_lttb_keeps_endpoints_and_budget(self):
        x = np.arange(2000, dtype=float)
        y = np.sin(x / 15.0)
        sx, sy = inkchart._lttb(x, y, 80)
        self.assertEqual(len(sx), 80)
        self.assertEqual(len(sy), 80)
        self.assertEqual((sx[0], sx[-1]), (x[0], x[-1]))
        self.assertEqual((sy[0], sy[-1]), (y[0], y[-1]))

    def test_ink_lines_image_is_transparent_rgba(self):
        if inkchart.Image is None:
            self.skipTest("Pillow unavailable")
        x = np.linspace(0.0, 10.0, 200)
        image = inkchart.render_ink_lines(
            360, 190,
            [{"x": x, "y": np.sin(x), "color": theme.BRICK}],
            (50, 40, 340, 165), (0.0, 10.0), (-1.2, 1.2))
        self.assertEqual(image.size, (360, 190))
        self.assertEqual(image.mode, "RGBA")
        self.assertEqual(image.getpixel((0, 0))[3], 0)


def _float_registers(values):
    registers = []
    for value in values:
        registers.extend(struct.unpack(">HH", struct.pack(">f", float(value))))
    return registers


def _modbus_response(registers, unit_id=1, function=4):
    payload = b"".join(int(register).to_bytes(2, "big")
                       for register in registers)
    frame = bytes([int(unit_id), int(function), len(payload)]) + payload
    return frame + temperature_devices._crc16(frame)


class _FakeModbusSerial:
    def __init__(self, registers, unit_id=1, function=4):
        self._response = _modbus_response(registers, unit_id, function)
        self._pending = self._response
        self.closed = False
        self.requests = []

    def reset_input_buffer(self):
        self._pending = self._response

    def write(self, data):
        self.requests.append(bytes(data))
        return len(data)

    def flush(self):
        return None

    def read(self, count):
        chunk = self._pending[:count]
        self._pending = self._pending[count:]
        return chunk

    def close(self):
        self.closed = True


class TestTemperatureDevices(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.profile_dir = self.root / "profiles"
        self.profile_dir.mkdir()
        self.config_path = self.root / "temperature_devices.json"
        self.registry = temperature_devices.TemperatureDeviceRegistry(
            self.profile_dir, self.config_path)

    def tearDown(self):
        self._tmp.cleanup()

    def _write_profile(self, name, data):
        (self.profile_dir / name).write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.registry.reload_profiles(), [])

    def test_defaults_roles_and_global_limits(self):
        first = self.registry.add_device("COM3", "pt1000_4ch")
        self.assertEqual([channel.role for channel in first.channels],
                         ["hot", "cold", "unused", "ambient"])
        self.assertIsNone(self.registry.measurement_error())
        self.registry.add_device("COM4", "pt1000_4ch")
        second = self.registry.device("COM4")
        self.assertEqual([channel.role for channel in second.channels],
                         ["unused", "unused", "unused", "unused"])
        with self.assertRaises(temperature_devices.TemperatureError):
            self.registry.apply_channel_settings("COM4", [
                temperature_devices.ChannelSetting("hot"),
                temperature_devices.ChannelSetting("unused"),
                temperature_devices.ChannelSetting("unused"),
                temperature_devices.ChannelSetting("unused"),
            ])
        self.registry.apply_channel_settings("COM3", [
            temperature_devices.ChannelSetting("unused")
            for _ in range(4)])
        self.registry.apply_channel_settings("COM4", [
            temperature_devices.ChannelSetting("hot"),
            temperature_devices.ChannelSetting("cold"),
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("ambient"),
        ])
        self.assertIsNone(self.registry.measurement_error())
        self.assertEqual(self.registry.role_map()["hot"].port, "COM4")
        self.registry.apply_channel_settings("COM4", [
            temperature_devices.ChannelSetting("hot"),
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("ambient"),
        ])
        self.assertIn("冷端", self.registry.measurement_error())

    def test_custom_role_is_global_unique_and_named(self):
        self.registry.add_device("COM3", "pt1000_4ch")
        self.registry.apply_channel_settings("COM3", [
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("custom", "参考通道"),
            temperature_devices.ChannelSetting("unused"),
        ])
        self.registry.add_device("COM4", "pt1000_4ch")
        self.assertEqual(
            [channel.role for channel in self.registry.device("COM4").channels],
            ["unused", "unused", "unused", "unused"])
        custom = self.registry.role_map(
            temperature_devices.MONITOR_ROLES)["custom"]
        self.assertEqual(custom.custom_name, "参考通道")
        self.assertEqual(custom.device_label, "COM3·CH3")
        self.assertIn("CH3 参考通道",
                      self.registry.device_mapping_text(
                          self.registry.device("COM3")))
        self.assertIn("参考通道",
                      self.registry.mapping_text(
                          temperature_devices.MONITOR_ROLES))
        self.assertEqual(
            temperature_devices.role_color_token("custom"), "SILVER")
        with self.assertRaises(temperature_devices.TemperatureError):
            self.registry.apply_channel_settings("COM4", [
                temperature_devices.ChannelSetting("custom", "第二个"),
                temperature_devices.ChannelSetting("unused"),
                temperature_devices.ChannelSetting("unused"),
                temperature_devices.ChannelSetting("unused"),
            ])
        self.registry.apply_channel_settings("COM3", [
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("custom", ""),
            temperature_devices.ChannelSetting("unused"),
        ])
        self.assertEqual(
            self.registry.role_map(
                temperature_devices.MONITOR_ROLES)["custom"].custom_name,
            "自定义")

    def test_profile_channel_count_first_four_and_persistence(self):
        channels = [
            {"offset": index * 2, "type": "float32"}
            for index in range(8)
        ]
        self._write_profile("eight.json", {
            "id": "eight_ch",
            "label": "八通道示例",
            "channel_count": 8,
            "read": {"function": 4, "address": 0, "channels": channels},
        })
        profile = self.registry.profile("eight_ch")
        self.assertIsNotNone(profile)
        self.assertEqual(profile.channel_count, 8)
        self.assertEqual(profile.recognized_count, 4)
        self.assertEqual(len(profile.channels), 4)
        self.assertEqual(len(profile.read_channels), 8)
        self.registry.add_device("COM5", "eight_ch")
        device = self.registry.device("COM5")
        self.assertEqual(len(device.channels), 4)
        self.assertEqual([channel.role for channel in device.channels],
                         ["hot", "cold", "unused", "ambient"])
        self.registry.apply_channel_settings("COM5", [
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("hot"),
            temperature_devices.ChannelSetting("cold"),
            temperature_devices.ChannelSetting("ambient"),
        ])
        self.assertTrue(self.config_path.is_file())
        reloaded = temperature_devices.TemperatureDeviceRegistry(
            self.profile_dir, self.config_path)
        self.assertEqual([item.port for item in reloaded.devices], ["COM5"])
        self.assertEqual(
            [channel.role for channel in reloaded.device("COM5").channels],
            ["unused", "hot", "cold", "ambient"])

    def test_generic_uint16_decode_scale_and_fault(self):
        self._write_profile("u16.json", {
            "id": "u16_4ch",
            "label": "U16 示例",
            "channel_count": 4,
            "read": {
                "function": 4, "address": 0,
                "channels": [
                    {"offset": index, "type": "uint16", "scale": 0.1}
                    for index in range(4)
                ],
                "fault_values": [65535],
            },
        })
        profile = self.registry.profile("u16_4ch")
        self.assertEqual(
            temperature_devices.decode_channels(
                [250, 1000, 65535, 0], profile),
            [25.0, 100.0, None, 0.0])

    def test_detection_adds_multiple_modules(self):
        available = [
            {"device": "COM3", "description": "fake A"},
            {"device": "COM4", "description": "fake B"},
        ]
        values = {"COM3": [25.0, 24.0, 23.0, 22.0],
                  "COM4": [35.0, 34.0, 33.0, 32.0]}

        def open_serial(port, _settings):
            return _FakeModbusSerial(_float_registers(values[port]))

        with patch("core.ports.list_serial_ports", return_value=available), \
                patch("core.ports.candidate_ports", return_value=available), \
                patch.object(temperature_devices, "_open_serial",
                             side_effect=open_serial):
            result = self.registry.detect()
        self.assertEqual(result.added_ports, ["COM3", "COM4"])
        self.assertEqual(result.online_ports, ["COM3", "COM4"])
        self.assertEqual([device.port for device in self.registry.devices],
                         ["COM3", "COM4"])
        self.assertEqual(
            [channel.role for channel in self.registry.device("COM3").channels],
            ["hot", "cold", "unused", "ambient"])
        self.assertEqual(
            [channel.role for channel in self.registry.device("COM4").channels],
            ["unused", "unused", "unused", "unused"])
        self.assertEqual(
            self.registry.last_values["COM3"][:2], [25.0, 24.0])
        with patch("core.ports.list_serial_ports", return_value=available), \
                patch("core.ports.candidate_ports", return_value=available), \
                patch.object(temperature_devices, "_open_serial",
                             side_effect=open_serial):
            again = self.registry.detect()
        self.assertEqual(again.added_ports, [])
        self.assertEqual(again.online_ports, ["COM3", "COM4"])

    def test_role_source_uses_user_channel_assignment(self):
        self.registry.add_device("COM3", "pt1000_4ch")
        self.registry.add_device("COM4", "pt1000_4ch")
        self.registry.apply_channel_settings("COM3", [
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("hot"),
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("ambient"),
        ])
        self.registry.apply_channel_settings("COM4", [
            temperature_devices.ChannelSetting("cold"),
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("unused"),
            temperature_devices.ChannelSetting("unused"),
        ])
        self.assertIsNone(self.registry.measurement_error())
        values = {"COM3": [10.0, 20.0, 30.0, 40.0],
                  "COM4": [50.0, 60.0, 70.0, 80.0]}

        def open_serial(port, _settings):
            return _FakeModbusSerial(_float_registers(values[port]))

        source = self.registry.make_source()
        with patch.object(temperature_devices, "_open_serial",
                          side_effect=open_serial):
            source.open()
            try:
                self.assertEqual(source.read(0.0, 1.0),
                                 [20.0, 50.0, 40.0])
            finally:
                source.close()
        self.assertEqual(source.name, "COM3+COM4")


class TestRuntime(unittest.TestCase):
    def test_open_path_windows_shell(self):
        with patch.object(runtime.sys, "platform", "win32"), \
                patch.object(runtime.os, "startfile", create=True) as start:
            runtime.open_path("C:/example")
            start.assert_called_once_with("C:/example")

    def test_open_path_linux_xdg(self):
        with patch.object(runtime.sys, "platform", "linux"), \
                patch.object(runtime.subprocess, "Popen") as popen:
            runtime.open_path("/tmp/example")
            popen.assert_called_once_with(["xdg-open", "/tmp/example"])

    def test_open_path_macos_open(self):
        with patch.object(runtime.sys, "platform", "darwin"), \
                patch.object(runtime.subprocess, "Popen") as popen:
            runtime.open_path("/tmp/example")
            popen.assert_called_once_with(["open", "/tmp/example"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
