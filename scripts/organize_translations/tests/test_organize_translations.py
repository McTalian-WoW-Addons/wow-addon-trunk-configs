import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "organize_translations.py")
sys.path.insert(0, os.path.dirname(HERE))

import organize_translations as o  # noqa: E402

INDEX = """<Ui xmlns="http://www.blizzard.com/wow/ui/">
\t<Script file="enUS.lua"/>
\t<Script file="ruRU.lua"/>
</Ui>
"""

ENUS = """local L = {}

--#region 1.40.0
L["Old"] = "Old"
--#endregion

--#region next
L["Zed"] = "Zed"
L["Alpha"] = "Alpha"
--#endregion
"""

RU = """local L = {}

--#region 1.40.0
L["Old"] = "Старый"
--#endregion
"""


class OrderTests(unittest.TestCase):
    def test_next_sorted_first_others_keep_order(self):
        regions = o.OrderedDict(
            [("1.41.0", []), ("1.40.0", []), ("next", []), ("1.39.0", [])]
        )
        self.assertEqual(
            list(o.order_regions(regions)), ["next", "1.41.0", "1.40.0", "1.39.0"]
        )

    def test_no_next_is_unchanged(self):
        regions = o.OrderedDict([("1.41.0", []), ("1.40.0", [])])
        self.assertEqual(list(o.order_regions(regions)), ["1.41.0", "1.40.0"])


class EndToEndTests(unittest.TestCase):
    def run_script(self, tmp):
        subprocess.run(
            [sys.executable, SCRIPT, "--locale-dir", tmp],
            check=True,
            capture_output=True,
        )

    def write(self, tmp, name, text):
        with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, tmp, name):
        with open(os.path.join(tmp, name), encoding="utf-8") as f:
            return f.read()

    def test_next_first_and_mirrored(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, "index.xml", INDEX)
            self.write(tmp, "enUS.lua", ENUS)
            self.write(tmp, "ruRU.lua", RU)
            self.run_script(tmp)
            en = self.read(tmp, "enUS.lua")
            ru = self.read(tmp, "ruRU.lua")
            for text in (en, ru):
                self.assertLess(
                    text.index("--#region next"), text.index("--#region 1.40.0")
                )
            self.assertLess(en.index('L["Alpha"]'), en.index('L["Zed"]'))
            self.assertIn('-- L["Alpha"] = "Alpha"', ru)
            self.assertIn('L["Old"] = "Старый"', ru)

    def test_idempotent_and_region_removed_when_resolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, "index.xml", INDEX)
            self.write(tmp, "enUS.lua", ENUS)
            self.write(tmp, "ruRU.lua", RU)
            self.run_script(tmp)
            first = self.read(tmp, "ruRU.lua")
            self.run_script(tmp)
            self.assertEqual(first, self.read(tmp, "ruRU.lua"))
            # Rename `next` to a release version in enUS: locales follow.
            self.write(
                tmp, "enUS.lua", self.read(tmp, "enUS.lua").replace("next", "1.41.0")
            )
            self.run_script(tmp)
            ru = self.read(tmp, "ruRU.lua")
            self.assertNotIn("--#region next", ru)
            self.assertIn("--#region 1.41.0", ru)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def write(self, path, text):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, path):
        with open(os.path.join(self.root, path), encoding="utf-8") as f:
            return f.read()

    def add_locale(self, locale_dir, index=True):
        if index:
            self.write(f"{locale_dir}/index.xml", INDEX)
        self.write(f"{locale_dir}/enUS.lua", ENUS)
        self.write(f"{locale_dir}/ruRU.lua", RU)

    def add_addon(self, name, index=True):
        self.write(f"{name}/{name}.toc", "")
        self.add_locale(f"{name}/locale", index)

    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_organized(self, locale_dir):
        self.assertIn('-- L["Alpha"] = "Alpha"', self.read(f"{locale_dir}/ruRU.lua"))

    def assert_untouched(self, locale_dir):
        self.assertEqual(ENUS, self.read(f"{locale_dir}/enUS.lua"))
        self.assertEqual(RU, self.read(f"{locale_dir}/ruRU.lua"))

    def test_single_addon_matches_explicit_dir(self):
        self.add_addon("Core")
        explicit = self.run_script("--locale-dir", os.path.join("Core", "locale"))
        expected = [self.read(f"Core/locale/{n}") for n in ("enUS.lua", "ruRU.lua")]
        self.add_locale("Core/locale")
        detected = self.run_script()
        self.assertEqual(detected.returncode, 0, detected.stderr)
        self.assertEqual(detected.stdout, explicit.stdout)
        self.assertNotIn("Results:", detected.stdout)
        self.assertEqual(
            expected, [self.read(f"Core/locale/{n}") for n in ("enUS.lua", "ruRU.lua")]
        )

    def test_two_addons_are_both_organized(self):
        self.add_addon("Core")
        self.add_addon("Core_Module")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in ("Core", "Core_Module"):
            locale_dir = os.path.join(name, "locale")
            self.assert_organized(locale_dir)
            self.assertIn(f"OK      {locale_dir}\n", result.stdout)

    def test_explicit_dir_touches_only_that_dir(self):
        self.add_addon("Core")
        self.add_addon("Core_Module")
        result = self.run_script("--locale-dir", "Core_Module/locale")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_organized("Core_Module/locale")
        self.assert_untouched("Core/locale")

    def test_one_addon_keeps_previous_detection(self):
        # With a single addon, the shortest index.xml still wins.
        self.add_addon("Core")
        self.add_locale("locale")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_organized("locale")
        self.assert_untouched("Core/locale")

    def test_other_layout_uses_fallback(self):
        self.add_locale("src/Addon/locale")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_organized("src/Addon/locale")

    def test_broken_dirs_fail_without_stopping_the_rest(self):
        self.add_addon("A_NoIndex", index=False)
        self.add_addon("B_BadXml")
        self.write("B_BadXml/locale/index.xml", "<Ui>")
        self.add_addon("C_Good")
        result = self.run_script()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for name in ("A_NoIndex", "B_BadXml"):
            locale_dir = os.path.join(name, "locale")
            self.assertIn(f"FAILED  {locale_dir}: ", result.stdout)
            self.assert_untouched(locale_dir)
        self.assert_organized("C_Good/locale")


if __name__ == "__main__":
    unittest.main()
