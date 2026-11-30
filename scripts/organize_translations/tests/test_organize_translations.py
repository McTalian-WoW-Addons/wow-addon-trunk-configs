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


if __name__ == "__main__":
    unittest.main()
