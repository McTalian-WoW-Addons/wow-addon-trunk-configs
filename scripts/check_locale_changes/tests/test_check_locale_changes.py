import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT_DIR = os.path.dirname(HERE)
SCRIPT = os.path.join(SCRIPT_DIR, "check_locale_changes.py")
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

    def test_token_region_skips_region_rules(self):
        head = enus(
            ("@project-version@", [("C", "c")]),
            ("next", [("D", "d")]),
            ("v1.40.0", [("A", "a"), ("B", "b")]),
        )
        self.assertEqual(len(c.check(BASE, head, {}, TAG)[0]), 2)
        errors, _ = c.check(BASE, head, {}, TAG, token_region=True)
        self.assertEqual(errors, [])

    def test_token_region_keeps_stale_translation_rule(self):
        head = enus(("1.40.0", [("A", "a2"), ("B", "b")]))
        ru = locale(("1.40.0", [("A", "ру", True), ("B", "b", False)]))
        errors, _ = c.check(BASE, head, {"ruRU.lua": ru}, TAG, token_region=True)
        self.assertEqual(len(errors), 1)
        self.assertIn("ruRU.lua", errors[0])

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

    def test_cli_token_region(self):
        with tempfile.TemporaryDirectory() as tmp:
            head = enus(
                ("@project-version@", [("C", "c")]),
                ("v1.40.5", [("D", "d")]),
                ("1.40.0", [("A", "a"), ("B", "b")]),
            )
            ru = locale(
                ("@project-version@", [("C", "c", False)]),
                ("v1.40.5", [("D", "d", False)]),
                ("1.40.0", [("A", "ру", True), ("B", "b", False)]),
            )
            loc = self.make_repo(tmp, head, ru)
            self.assertEqual(self.invoke(tmp, loc).returncode, 1)
            result = self.invoke(tmp, loc, "--token-region")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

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


class DiscoveryTests(unittest.TestCase):
    """Locale dir discovery, end-to-end against a throwaway git repo."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        run(self.root, "init", "-q", "-b", "main")
        run(self.root, "config", "user.email", "t@example.com")
        run(self.root, "config", "user.name", "t")

    def write(self, path, text):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)

    def add_locale(self, locale_dir, index=True):
        if index:
            self.write(f"{locale_dir}/index.xml", "<Ui/>")
        self.write(f"{locale_dir}/enUS.lua", BASE)

    def add_addon(self, name, index=True):
        self.write(f"{name}/{name}.toc", "")
        self.add_locale(f"{name}/locale", index)

    def commit_base(self):
        run(self.root, "add", "-A")
        run(self.root, "commit", "-q", "-m", "base")
        run(self.root, "tag", "v1.40.5")

    def add_next_region(self, locale_dir):
        head = enus(("next", [("C", "c")]), ("1.40.0", [("A", "a"), ("B", "b")]))
        self.write(f"{locale_dir}/enUS.lua", head)

    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, "--base-ref", "main", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_single_addon_matches_explicit_dir(self):
        self.add_addon("Core")
        self.commit_base()
        self.add_next_region("Core/locale")
        explicit = self.run_script("--locale-dir", os.path.join("Core", "locale"))
        detected = self.run_script()
        self.assertEqual(detected.returncode, 1, detected.stdout + detected.stderr)
        self.assertEqual(detected.stdout, explicit.stdout)
        self.assertNotIn("Results:", detected.stdout)

    def test_two_addons_are_both_checked(self):
        self.add_addon("Core")
        self.add_addon("Core_Module")
        self.commit_base()
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in ("Core", "Core_Module"):
            self.assertIn(f"OK      {os.path.join(name, 'locale')}\n", result.stdout)

    def test_explicit_dir_checks_only_that_dir(self):
        self.add_addon("Core")
        self.add_addon("Core_Module")
        self.commit_base()
        self.add_next_region("Core/locale")
        result = self.run_script("--locale-dir", "Core_Module/locale")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Core/locale", result.stdout)

    def test_one_addon_keeps_previous_detection(self):
        # With a single addon, the shortest index.xml still wins.
        self.add_addon("Core")
        self.add_locale("locale")
        self.commit_base()
        self.add_next_region("Core/locale")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Core/locale", result.stdout)

    def test_other_layout_uses_fallback(self):
        self.add_locale("src/Addon/locale")
        self.commit_base()
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("src/Addon/locale/enUS.lua", result.stdout)

    def test_broken_dirs_fail_without_stopping_the_rest(self):
        self.add_addon("A_NoIndex", index=False)
        self.add_addon("B_Next")
        self.add_addon("C_Unreadable")
        self.add_addon("D_Good")
        self.commit_base()
        self.add_next_region("B_Next/locale")
        with open(os.path.join(self.root, "C_Unreadable/locale/enUS.lua"), "wb") as f:
            f.write(b"\xff")
        result = self.run_script()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for name in ("A_NoIndex", "B_Next", "C_Unreadable"):
            self.assertIn(f"FAILED  {os.path.join(name, 'locale')}: ", result.stdout)
        self.assertIn(f"OK      {os.path.join('D_Good', 'locale')}\n", result.stdout)

    def test_args_are_applied_to_every_dir(self):
        self.add_addon("Core")
        self.add_addon("Core_Module")
        self.commit_base()
        run(self.root, "branch", "release")
        run(self.root, "checkout", "-q", "-b", "feature")
        for name in ("Core", "Core_Module"):
            self.add_next_region(f"{name}/locale")
        run(self.root, "commit", "-qam", "change")

        # --allow-next, as passed by the pre-push action.
        self.assertEqual(self.run_script().returncode, 1)
        allowed = self.run_script("--allow-next", "--base-ref", "release")
        self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)
        self.assertEqual(allowed.stdout.count("vs release"), 2)
        self.assertEqual(allowed.stdout.count("WARNING: `--#region next`"), 2)

        tagged = self.run_script("--allow-next", "--latest-tag", "9.9.9")
        self.assertEqual(tagged.stdout.count("latest release tag: 9.9.9"), 2)

    def test_bad_base_ref_exits_2(self):
        self.add_addon("Core")
        self.add_addon("Core_Module")
        self.commit_base()
        result = self.run_script("--base-ref", "nope")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("FAILED  "), 2)


if __name__ == "__main__":
    unittest.main()
