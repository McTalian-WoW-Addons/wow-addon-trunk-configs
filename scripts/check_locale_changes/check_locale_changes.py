r"""
check_locale_changes.py

Guards the locale (enUS.lua) changes of a branch against a base ref. Only the
end state is judged: the base ref's enUS.lua is compared with the working tree,
not commit by commit.

Fails (exit 1) when:
  1. A `--#region next` placeholder region remains in enUS.lua. It must be
     renamed to the release version before merging/releasing. With
     --allow-next (used by the pre-push action) this is only a warning.
  2. Keys are new compared to the base ref and:
       a. the top versioned region is not greater than the latest release tag, or
       b. the new keys are not all inside the top region.
  3. A key that exists in the base ref has a changed enUS value and any other
     locale has an uncommented (i.e. translated) entry for it. The translation
     is now stale; comment it out (or re-translate it) in the same change.

With --token-region (repos that write new keys under `--#region @project-version@`
and let the release fill in the version) rules 1 and 2 are skipped: the token
region is neither a leftover placeholder nor a version, and the new-key placement
is checked elsewhere (`wbt locale check`). Rule 3 still applies.

Warns (exit 0) when a key's enUS value changed and no locale translates it.

The "latest release tag" is the highest `X.Y.Z` / `vX.Y.Z` tag (pre-release
suffixes are ignored). Versions are only compared when the branch adds keys,
so a branch that does not add keys is never blocked by an already released top
region.

Which locale directories are checked when --locale-dir is omitted:
  - Two or more addon folders (a top-level <Name>/ holding <Name>/<Name>.toc)
    with <Name>/locale/{index.xml,enUS.lua}: every addon locale directory is
    checked and a per-directory result is reported.
  - Otherwise: a single directory, found by scanning for **/locale/index.xml.

Usage:
    uv run --no-project check_locale_changes.py \
        [--locale-dir MyAddon/locale] [--base-ref origin/main]
"""

import argparse
import glob
import os
import re
import subprocess  # nosec B404
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common")
)

from addon_locales import discover_addon_locale_dirs  # noqa: E402

PLACEHOLDER_REGION = "next"
REFERENCE_FILE = "enUS.lua"
IGNORED_FILES = {"main.lua", "init.lua", "load.lua"}
LOCALE_XML = "index.xml"

REGION_RE = re.compile(r"^--#region\s+(\S.*?)\s*$")
ENDREGION_RE = re.compile(r"^--#endregion")
ENTRY_RE = re.compile(r'^L\["(.+?)"\]\s*=\s*(.+?)\s*$')
VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def parse_args():
    parser = argparse.ArgumentParser(
        description="Check locale changes of this branch against a base ref."
    )
    parser.add_argument(
        "--locale-dir",
        default=None,
        help="Check only this locale directory (auto-detected if omitted)",
    )
    parser.add_argument(
        "--base-ref",
        default="origin/main",
        help="Git ref to compare against (default: origin/main)",
    )
    parser.add_argument(
        "--latest-tag",
        default=None,
        help="Override the latest release tag (default: highest X.Y.Z tag)",
    )
    parser.add_argument(
        "--allow-next",
        action="store_true",
        help="Only warn (instead of failing) when `--#region next` remains",
    )
    parser.add_argument(
        "--token-region",
        action="store_true",
        help="New keys live under `--#region @project-version@`: skip the `next` "
        "and new-key region rules (1 and 2), keep the stale-translation rule (3)",
    )
    return parser.parse_args()


def git(*args, cwd=None):
    result = subprocess.run(  # nosec B603 B607
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=False
    )
    return result


def detect_locale_dir():
    matches = glob.glob("**/locale/index.xml", recursive=True)
    if not matches:
        raise SystemExit(
            "Could not find locale/index.xml in any subdirectory. "
            "Specify --locale-dir explicitly."
        )
    return os.path.dirname(min(matches, key=len))


def parse_version(text):
    """Return (major, minor, patch) for a plain version/tag, else None."""
    match = VERSION_RE.match(text.strip())
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def latest_release_version(tags):
    versions = [v for v in (parse_version(t) for t in tags) if v]
    return max(versions) if versions else None


def parse_locale_text(text):
    """Parse locale file text.

    Returns (regions, entries):
        regions: list of region names in file order
        entries: list of (key, value, region, commented)
    Commented entries (`-- L["k"] = v`) are untranslated stubs.
    """
    regions = []
    entries = []
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        region = REGION_RE.match(line)
        if region:
            current = region.group(1)
            regions.append(current)
            continue
        if ENDREGION_RE.match(line):
            current = None
            continue
        commented = line.startswith("--")
        body = line[2:].strip() if commented else line
        entry = ENTRY_RE.match(body)
        if entry:
            entries.append((entry.group(1), entry.group(2), current, commented))
    return regions, entries


def active_values(entries):
    """key -> value for uncommented entries."""
    return {k: v for k, v, _r, commented in entries if not commented}


def check(
    base_text,
    head_text,
    other_locales,
    latest_version,
    allow_next=False,
    token_region=False,
):
    """Pure check. Returns (errors, warnings).

    other_locales: dict locale file name -> text of the non-enUS locale files.
    latest_version: (major, minor, patch) or None.
    """
    errors = []
    warnings = []

    head_regions, head_entries = parse_locale_text(head_text)
    head_values = active_values(head_entries)
    head_region_of = {k: r for k, _v, r, c in head_entries if not c}

    # 1. Placeholder region must not remain.
    if not token_region and PLACEHOLDER_REGION in head_regions:
        (warnings if allow_next else errors).append(
            f"`--#region {PLACEHOLDER_REGION}` remains in {REFERENCE_FILE}; "
            "rename it to the release version (e.g. `--#region 1.41.0`)."
        )

    if base_text is None:
        warnings.append(
            f"{REFERENCE_FILE} not found at base ref; skipping diff checks."
        )
        return errors, warnings

    _base_regions, base_entries = parse_locale_text(base_text)
    base_values = active_values(base_entries)

    new_keys = sorted(k for k in head_values if k not in base_values)
    changed_keys = sorted(
        k for k, v in head_values.items() if k in base_values and base_values[k] != v
    )

    # 2. New keys: top versioned region > latest tag; all new keys in top region.
    if new_keys and not token_region:
        top_region = head_regions[0] if head_regions else None
        top_version = parse_version(top_region) if top_region else None
        if top_version and latest_version and top_version <= latest_version:
            errors.append(
                f"Top versioned region {top_region} is not greater than the "
                f"latest release tag {'.'.join(map(str, latest_version))}; "
                "add new keys to a new, higher region."
            )
        elif not top_region:
            errors.append("New keys were added but there is no region to hold them.")
        outside = [k for k in new_keys if head_region_of.get(k) != top_region]
        for key in outside:
            errors.append(
                f'New key "{key}" is in region '
                f"{head_region_of.get(key)!r}, not the top region {top_region!r}."
            )

    # 3. Changed enUS values: stale translations fail, untranslated only warn.
    parsed_locales = {
        name: active_values(parse_locale_text(text)[1])
        for name, text in other_locales.items()
    }
    for key in changed_keys:
        translated_in = sorted(n for n, vals in parsed_locales.items() if key in vals)
        if translated_in:
            errors.append(
                f'enUS value of "{key}" changed but it has a translation in: '
                f"{', '.join(translated_in)}. Comment out the stale translation "
                "(or update it) in the same change."
            )
        else:
            warnings.append(
                f'enUS value of "{key}" changed (no translations to update).'
            )

    return errors, warnings


def check_locale_dir(locale_dir, args):
    """Check one locale directory against the base ref. Returns the exit code."""
    reference_path = os.path.join(locale_dir, REFERENCE_FILE)

    top = git("rev-parse", "--show-toplevel", cwd=locale_dir)
    if top.returncode != 0:
        print(f"Not inside a git repository: {top.stderr.strip()}", file=sys.stderr)
        return 2
    toplevel = top.stdout.strip()

    if (
        git(
            "rev-parse",
            "--verify",
            "--quiet",
            args.base_ref + "^{commit}",
            cwd=toplevel,
        ).returncode
        != 0
    ):
        print(
            f"Base ref '{args.base_ref}' not found. In CI, fetch it "
            "(actions/checkout with fetch-depth: 0).",
            file=sys.stderr,
        )
        return 2

    rel_path = os.path.relpath(os.path.abspath(reference_path), toplevel)
    base = git("show", f"{args.base_ref}:{rel_path.replace(os.sep, '/')}", cwd=toplevel)
    base_text = base.stdout if base.returncode == 0 else None

    with open(reference_path, "r", encoding="utf-8") as f:
        head_text = f.read()

    other_locales = {}
    for path in sorted(glob.glob(os.path.join(locale_dir, "*.lua"))):
        name = os.path.basename(path)
        if name == REFERENCE_FILE or name in IGNORED_FILES:
            continue
        with open(path, "r", encoding="utf-8") as f:
            other_locales[name] = f.read()

    if args.latest_tag:
        latest = parse_version(args.latest_tag)
    else:
        latest = latest_release_version(git("tag", cwd=toplevel).stdout.split())

    print(f"check_locale_changes: {rel_path} vs {args.base_ref}")
    print(f"  latest release tag: {'.'.join(map(str, latest)) if latest else 'none'}")

    errors, warnings = check(
        base_text,
        head_text,
        other_locales,
        latest,
        allow_next=args.allow_next,
        token_region=args.token_region,
    )
    for message in warnings:
        print(f"WARNING: {message}")
    for message in errors:
        print(f"ERROR: {message}")
    if errors:
        print(f"{len(errors)} error(s), {len(warnings)} warning(s).")
        return 1
    print(f"OK ({len(warnings)} warning(s)).")
    return 0


def check_locale_dirs(locale_dirs, args):
    """Check several locale directories and report a result for each.

    A failing directory does not stop the others. Returns the highest exit code.
    """
    results = []
    for locale_dir in locale_dirs:
        try:
            if not os.path.isfile(os.path.join(locale_dir, LOCALE_XML)):
                raise FileNotFoundError(f"no {LOCALE_XML}")
            code = check_locale_dir(locale_dir, args)
            reason = f"exit code {code}" if code else None
        except Exception as error:  # report it, then carry on with the rest
            print(f"ERROR: {locale_dir}: {error}")
            code, reason = 1, str(error)
        results.append((locale_dir, code, reason))
        print()

    print("Results:")
    for locale_dir, code, reason in results:
        print(
            f"  FAILED  {locale_dir}: {reason}" if code else f"  OK      {locale_dir}"
        )
    return max(code for _, code, _ in results)


def main():
    args = parse_args()

    if args.locale_dir:
        locale_dirs = [args.locale_dir]
    else:
        locale_dirs = discover_addon_locale_dirs(LOCALE_XML)

    if len(locale_dirs) > 1:
        # stderr (git failures) and stdout must stay in order per directory.
        sys.stdout.reconfigure(line_buffering=True)
        return check_locale_dirs(locale_dirs, args)

    return check_locale_dir(
        locale_dirs[0] if locale_dirs else detect_locale_dir(), args
    )


if __name__ == "__main__":
    sys.exit(main())
