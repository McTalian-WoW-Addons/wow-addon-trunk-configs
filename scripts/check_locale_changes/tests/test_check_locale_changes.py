import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT_DIR = os.path.dirname(HERE)
sys.path.insert(0, SCRIPT_DIR)

import check_locale_changes as c  # noqa: E402

HEADER = 'local L = LibStub("AceLocale-3.0"):NewLocale("X", "enUS", true)\n\n'


def enus(*regions):
    """regions: (name, [(key, value)]) tuples."""
    out = HEADER
    for name, kvs in regions:
        out += f"--#region {name}\n"
        for k, v in kvs:
            out += f'L["{k}"] = "{v}"\n'
        out += "--#endregion\n\n"
    return out


def locale(*regions):
    """regions: (name, [(key, value, translated)])."""
    out = 'local L = LibStub("AceLocale-3.0"):NewLocale("X", "ruRU")\n\n'
    for name, kvs in regions:
        out += f"--#region {name}\n"
        for k, v, translated in kvs:
            out += f'{"" if translated else "-- "}L["{k}"] = "{v}"\n'
        out += "--#endregion\n\n"
    return out


BASE = enus(("1.40.0", [("A", "a"), ("B", "b")]))
TAG = (1, 40, 5)


class CheckTests(unittest.TestCase):
    def test_no_change_passes_even_if_top_region_released(self):
        errors, warnings = c.check(BASE, BASE, {}, TAG)
        self.assertEqual((errors, warnings), ([], []))

    def test_new_keys_in_higher_top_region_pass(self):
        head = enus(("1.41.0", [("C", "c")]), ("1.40.0", [("A", "a"), ("B", "b")]))
        errors, _ = c.check(BASE, head, {}, TAG)
        self.assertEqual(errors, [])

    def test_next_region_remaining_fails(self):
        head = enus(("next", [("C", "c")]), ("1.40.0", [("A", "a"), ("B", "b")]))
        errors, _ = c.check(BASE, head, {}, TAG)
        self.assertEqual(len(errors), 1)
        self.assertIn("--#region next", errors[0])

    def test_next_region_allowed_only_warns(self):
        head = enus(("next", [("C", "c")]), ("1.40.0", [("A", "a"), ("B", "b")]))
        errors, warnings = c.check(BASE, head, {}, TAG, allow_next=True)
        self.assertEqual(errors, [])
        self.assertTrue(any("--#region next" in w for w in warnings))

    def test_allow_next_still_fails_other_checks(self):
        head = enus(
            ("next", [("C", "c")]), ("1.40.0", [("A", "a"), ("B", "b"), ("D", "d")])
        )
        errors, _ = c.check(BASE, head, {}, TAG, allow_next=True)
        self.assertEqual(len(errors), 1)
        self.assertIn('"D"', errors[0])

    def test_top_region_not_greater_than_tag_fails(self):
        head = enus(("1.40.0", [("A", "a"), ("B", "b"), ("C", "c")]))
        errors, _ = c.check(BASE, head, {}, TAG)
        self.assertTrue(any("not greater" in e for e in errors))

    def test_new_key_outside_top_region_fails(self):
        head = enus(
            ("1.41.0", [("C", "c")]), ("1.40.0", [("A", "a"), ("B", "b"), ("D", "d")])
        )
        errors, _ = c.check(BASE, head, {}, TAG)
        self.assertEqual(len(errors), 1)
        self.assertIn('"D"', errors[0])

    def test_moved_key_is_not_new(self):
        head = enus(("1.41.0", [("B", "b")]), ("1.40.0", [("A", "a")]))
        errors, _ = c.check(BASE, head, {}, TAG)
        self.assertEqual(errors, [])

    def test_changed_value_with_translation_fails(self):
        head = enus(("1.40.0", [("A", "a2"), ("B", "b")]))
        ru = locale(("1.40.0", [("A", "ру", True), ("B", "b", False)]))
        errors, _ = c.check(BASE, head, {"ruRU.lua": ru}, TAG)
        self.assertEqual(len(errors), 1)
        self.assertIn("ruRU.lua", errors[0])

    def test_changed_value_with_commented_translation_warns_only(self):
        head = enus(("1.40.0", [("A", "a2"), ("B", "b")]))
        ru = locale(("1.40.0", [("A", "a", False), ("B", "b", False)]))
        errors, warnings = c.check(BASE, head, {"ruRU.lua": ru}, TAG)
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 1)

    def test_missing_base_file_skips_diff_checks(self):
        errors, warnings = c.check(None, BASE, {}, TAG)
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 1)

    def test_version_helpers(self):
        self.assertEqual(c.parse_version("v1.2.3"), (1, 2, 3))
        self.assertIsNone(c.parse_version("1.2.3-alpha"))
        self.assertEqual(
            c.latest_release_version(["v1.9.0", "1.10.0", "1.11.0-beta", "x"]),
            (1, 10, 0),
        )


def run(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


class CliTests(unittest.TestCase):
    """End-to-end against a throwaway git repo."""

    def make_repo(self, tmp, head_enus, ru):
        loc = os.path.join(tmp, "Addon", "locale")
        os.makedirs(loc)
        run(tmp, "init", "-q", "-b", "main")
        run(tmp, "config", "user.email", "t@example.com")
        run(tmp, "config", "user.name", "t")
        with open(os.path.join(loc, "enUS.lua"), "w") as f:
            f.write(BASE)
        with open(os.path.join(loc, "ruRU.lua"), "w") as f:
            f.write(locale(("1.40.0", [("A", "ру", True), ("B", "b", False)])))
        run(tmp, "add", "-A")
        run(tmp, "commit", "-q", "-m", "base")
        run(tmp, "tag", "v1.40.5")
        run(tmp, "checkout", "-q", "-b", "feature")
        with open(os.path.join(loc, "enUS.lua"), "w") as f:
            f.write(head_enus)
        with open(os.path.join(loc, "ruRU.lua"), "w") as f:
            f.write(ru)
        run(tmp, "commit", "-qam", "change")
        return loc

    def invoke(self, tmp, loc, *extra):
        return subprocess.run(
            [
                sys.executable,
                os.path.join(SCRIPT_DIR, "check_locale_changes.py"),
                "--locale-dir",
                loc,
                "--base-ref",
                "main",
                *extra,
            ],
            cwd=tmp,
            capture_output=True,
            text=True,
        )

    def test_cli_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            head = enus(("1.41.0", [("C", "c")]), ("1.40.0", [("A", "a"), ("B", "b")]))
            ru = locale(
                ("1.41.0", [("C", "c", False)]),
                ("1.40.0", [("A", "ру", True), ("B", "b", False)]),
            )
            loc = self.make_repo(tmp, head, ru)
            result = self.invoke(tmp, loc)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cli_fails_on_stale_translation(self):
        with tempfile.TemporaryDirectory() as tmp:
            head = enus(("1.40.0", [("A", "a2"), ("B", "b")]))
            ru = locale(("1.40.0", [("A", "ру", True), ("B", "b", False)]))
            loc = self.make_repo(tmp, head, ru)
            result = self.invoke(tmp, loc)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("ruRU.lua", result.stdout)

    def test_cli_allow_next(self):
        with tempfile.TemporaryDirectory() as tmp:
            head = enus(("next", [("C", "c")]), ("1.40.0", [("A", "a"), ("B", "b")]))
            ru = locale(
                ("next", [("C", "c", False)]),
                ("1.40.0", [("A", "ру", True), ("B", "b", False)]),
            )
            loc = self.make_repo(tmp, head, ru)
            self.assertEqual(self.invoke(tmp, loc).returncode, 1)
            self.assertEqual(self.invoke(tmp, loc, "--allow-next").returncode, 0)

    def test_cli_bad_base_ref_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            loc = self.make_repo(tmp, BASE, locale(("1.40.0", [("A", "a", False)])))
            result = subprocess.run(
                [
                    sys.executable,
                    os.path.join(SCRIPT_DIR, "check_locale_changes.py"),
                    "--locale-dir",
                    loc,
                    "--base-ref",
                    "nope",
                ],
                cwd=tmp,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
