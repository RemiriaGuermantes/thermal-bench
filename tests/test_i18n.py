"""Localization catalogs, display translation and rendered reports."""
import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import i18n, reporting  # noqa: E402


class TestI18n(unittest.TestCase):
    def setUp(self):
        self.previous = i18n.language()

    def tearDown(self):
        i18n.set_language(self.previous, save=False)

    def test_language_preference_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "ui_language.json"
            i18n.save_language_preference("de", path=path)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["language"], "de")
            i18n.save_language_preference("zh-Hant", path=path)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["language"], "zh-Hant")

    def test_language_aliases(self):
        for alias in ("zh-tw", "zh_hant", "zh-hk", "繁體中文", "繁体中文"):
            self.assertEqual(i18n.normalize_language(alias), "zh-Hant")
        for alias in ("zh-cn", "zh_cn", "中文", "简体中文"):
            self.assertEqual(i18n.normalize_language(alias), "zh")
        self.assertEqual(i18n.normalize_language("English"), "en")
        self.assertEqual(i18n.normalize_language("Deutsch"), "de")
        self.assertEqual(i18n.LANGUAGES["zh"], "简体中文")
        self.assertEqual(i18n.LANGUAGES["zh-Hant"], "繁體中文")

    def test_traditional_catalog_and_text(self):
        i18n.set_language("zh-Hant", save=False)
        self.assertEqual(i18n.language_label(), "繁體中文")
        self.assertEqual(i18n.t("测热导台"), "測熱導台")
        self.assertEqual(i18n.t("电源未连接"), "電源未連線")
        self.assertEqual(i18n.t("设备"), "裝置")
        self.assertEqual(
            i18n.t("拟合时使用环境温度做漂移校正"),
            "擬合時使用環境溫度做漂移校正")
        self.assertEqual(i18n.t("整体"), "整體")
        connected = i18n.t("电源已连接，未输出")
        self.assertEqual(connected, "電源已連線，未輸出")
        self.assertIn("，", connected)
        self.assertNotIn("；", connected)
        line = i18n.t("  τ差 = 0.0003 ± 0.0022 s（拟合）")
        self.assertIn("（擬合）", line)
        self.assertNotIn("拟合", line)
        path = "C:\\Users\\example\\Desktop\\thermal-bench\\experiments"
        self.assertIn(path, i18n.t("实验记录：" + path))

    def test_english_and_german_catalogs(self):
        i18n.set_language("en", save=False)
        self.assertEqual(i18n.language_label(), "English")
        self.assertEqual(i18n.t("测热导台"), "Thermal Bench")
        self.assertEqual(i18n.t("电源未连接"), "Power not connected")
        self.assertNotRegex(i18n.t("电源已连接"), r"[\u4e00-\u9fff]")
        self.assertNotRegex(i18n.t("加热端"), r"[\u4e00-\u9fff]")
        i18n.set_language("de", save=False)
        self.assertEqual(i18n.t("设备"), "Geräte")
        self.assertEqual(i18n.t("测热导台"), "Thermische Messbank")
        self.assertNotRegex(i18n.t("电源已连接"), r"[\u4e00-\u9fff]")
        self.assertNotRegex(i18n.t("加热端"), r"[\u4e00-\u9fff]")

    def test_catalogs_have_same_keys(self):
        en = json.loads((ROOT / "core" / "i18n_en.json").read_text(
            encoding="utf-8"))
        de = json.loads((ROOT / "core" / "i18n_de.json").read_text(
            encoding="utf-8"))
        self.assertEqual(set(en), set(de))
        self.assertGreaterEqual(len(en), 1100)
        traditional = json.loads(
            (ROOT / "core" / "i18n_zh-Hant.json").read_text(
                encoding="utf-8"))
        self.assertTrue(set(en) <= set(traditional))
        self.assertGreaterEqual(len(traditional), len(en))

    def test_paths_and_user_text_are_not_mangled(self):
        i18n.set_language("en", save=False)
        path = "C:\\Users\\example\\Desktop\\thermal-bench\\experiments"
        translated = i18n.t("实验记录：" + path)
        self.assertIn(path, translated)
        self.assertNotIn("thermal-bench", translated[:translated.index(path)])
        self.assertTrue(translated.startswith("Experiment record:"))

    def test_fullwidth_punctuation_is_normalized(self):
        i18n.set_language("en", save=False)
        line = i18n.t(
            "L = 45.00 mm；dL = 0.10 mm（实测输入，L 不参与拟合）")
        self.assertNotIn("；", line)
        self.assertNotIn("（", line)
        self.assertNotIn("，", line)

    def test_percent_report_templates_are_translated(self):
        i18n.set_language("en", save=False)
        self.assertGreaterEqual(len(i18n._FORMAT_RULES.get("en", [])), 13)
        line = i18n.t(
            "  自由参数：alpha, tau    χ²/dof = 0.00    条件数 1.6e+02")
        self.assertIn("Free parameters", line)
        self.assertNotIn("条件数", line)
        line = i18n.t("  τ差 = 0.0003 ± 0.0022 s（拟合）")
        self.assertIn("τ difference", line)
        self.assertNotIn("拟合", line)

    def test_report_document_renders_selected_language(self):
        i18n.set_language("de", save=False)
        document = reporting.ReportDocument(
            header=["模式：整体测量（模式 B）"],
            sections=[reporting.ReportSection(
                reporting.RESULTS, "三、最终结果",
                ["  自由参数：alpha, tau    χ²/dof = 0.00    条件数 1.6e+02",
                 "  τ差 = 0.0003 ± 0.0022 s（拟合）"])])
        text = document.render_text()
        self.assertIn("Freie Parameter", text)
        self.assertIn("τ-Differenz", text)
        self.assertNotIn("自由参数", text)
        self.assertNotIn("条件数", text)

    def test_traditional_report_document(self):
        i18n.set_language("zh-Hant", save=False)
        document = reporting.ReportDocument(
            header=["模式：整体测量（模式 B）"],
            sections=[reporting.ReportSection(
                reporting.RESULTS, "三、最终结果",
                ["  自由参数：alpha, tau    χ²/dof = 0.00    条件数 1.6e+02",
                 "  τ差 = 0.0003 ± 0.0022 s（拟合）",
                 "  残差曲率：频点少于 5 个，未做该检验"])])
        text = document.render_text()
        self.assertIn("自由參數", text)
        self.assertIn("條件數", text)
        self.assertIn("τ差", text)
        self.assertIn("（擬合）", text)
        self.assertIn("殘差曲率", text)
        self.assertNotIn("自由参数", text)
        self.assertNotIn("条件数", text)
        self.assertNotIn("拟合", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
