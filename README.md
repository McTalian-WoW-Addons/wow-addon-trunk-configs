# wow-addon-trunk-configs

Shared [Trunk] plugin for McTalian's WoW addon repositories.

This plugin centralizes **linter versions, config files, and common ignore patterns** so each addon
repo doesn't need to maintain them independently. Simply source it in any addon's `.trunk/trunk.yaml`:

```yaml
plugins:
  sources:
    - id: trunk
      ref: v1.10.2
      uri: https://github.com/trunk-io/plugins
    - id: wbt-configs
      ref: v0.1.0
      uri: https://github.com/McTalian-WoW-Addons/wow-addon-trunk-configs
```

## What's included

- **Pinned linter versions** — actionlint, bandit, black, checkov, isort, markdownlint,
  osv-scanner, oxipng, pinact, prettier, ruff, shellcheck, shfmt, stylua, taplo,
  trufflehog, yamllint, and git-diff-check
- **Common ignore paths** — markdownlint in docs/instructions/prompts dirs, stylua in locale files
- **Exported configs** — `.markdownlint.yaml`, `.yamllint.yaml`, `stylua.toml`, `ruff.toml`,
  `.isort.cfg` — automatically available to all sourcing repos

Configs can be overridden per-repo by adding a file with the same name to `.trunk/configs/`.

## Locale tooling

Both tools expect the addon layout `<Addon>/locale/{index.xml,enUS.lua,<other>.lua}` with keys
grouped in `--#region <version>` / `--#endregion` blocks, newest first.

### `organize-translations` (pre-commit)

Sorts every region (untranslated stubs first, then translated, alphabetically) and mirrors the
regions and keys of `enUS.lua` into every other locale as commented-out stubs.

The placeholder region `--#region next` holds keys whose release version is not known yet. It is
always sorted first and mirrored into every locale file. Rename it to the release version
(e.g. `--#region 1.41.0`) before merging; the next run moves the translations over.

#### Which locale directories are organized

| Case                            | Organized                                                       |
| ------------------------------- | --------------------------------------------------------------- |
| `--locale-dir <dir>`            | only `<dir>`                                                    |
| Two or more addon locale dirs   | every one of them, with an `OK` / `FAILED` result per directory |
| Otherwise (e.g. a single addon) | one directory found by searching for `**/locale/index.xml`      |

An addon locale dir is `<Name>/locale/{index.xml,enUS.lua}` in a top-level folder that holds
`<Name>/<Name>.toc`. With several of them, an addon that has `enUS.lua` but no `index.xml` is
reported as `FAILED`; a failing directory does not stop the others, and the run exits non-zero.

### `check-locale-changes` (pre-push, and CI)

The pre-push action passes `--allow-next`, so a leftover `next` region is only a warning there and
can be pushed (and a PR opened) before the release version is known. CI should run the script
without the flag, where a leftover `next` fails.

Compares `enUS.lua` with a base ref (default `origin/main`; only the end state is judged, not
individual commits).

| Condition                                                                     | Result  |
| ----------------------------------------------------------------------------- | ------- |
| `--#region next` remains in `enUS.lua`                                        | fail    |
| Keys are new vs base and the top versioned region is not > latest `X.Y.Z` tag | fail    |
| Keys are new vs base and sit outside the top region                           | fail    |
| enUS value of an existing key changed and any other locale has it uncommented | fail    |
| enUS value changed and no locale translates it                                | warning |

#### Which locale directories are checked

The same rule as [for organizing](#which-locale-directories-are-organized): `--locale-dir <dir>`
checks only `<dir>`; with two or more addon locale dirs every one of them is checked against the same
base ref and flags, with an `OK` / `FAILED` result per directory; otherwise one directory is found
by searching for `**/locale/index.xml`. With several addons, one that has `enUS.lua` but no
`index.xml` is reported as `FAILED`; a failing directory does not stop the others, and the run exits
with the highest exit code of any directory.

The latest tag is the highest plain `X.Y.Z` / `vX.Y.Z` tag. The version comparison only applies
when the change adds keys, so a branch without new keys is not blocked by an already released top
region. Exit codes: `0` ok, `1` check failed, `2` usage error (e.g. base ref missing).

Run it by hand, optionally with another base ref:

```bash
uv run --no-project .trunk/plugins/wbt-configs/scripts/check_locale_changes/check_locale_changes.py --base-ref origin/main
```

In CI the base ref and tags must be available, so check out with full history and run the action:

```yaml
- uses: actions/checkout@<sha>
  with:
    fetch-depth: 0
- run: uv run --no-project .trunk/plugins/wbt-configs/scripts/check_locale_changes/check_locale_changes.py
```

CI invokes the script directly (without `--allow-next`) so a leftover `next` region fails. Other
flags: `--base-ref`, `--locale-dir`, `--latest-tag`, `--token-region`.

`--token-region` is for repos that write new keys under `--#region @project-version@` (the release
fills in the version). It skips the first three rules above (leftover `next`, top region
above the latest tag, new keys in the top region) and keeps the stale-translation rule. Regions
with a `v` prefix and plain ones are both fine. Default off.

## Development

Script tests (Python standard library `unittest`; `defusedxml` is needed for the organizer):

```bash
python3 -m unittest discover -s scripts/organize_translations/tests
python3 -m unittest discover -s scripts/check_locale_changes/tests
```

## Releasing

Tag the repo to publish a new version of the plugin:

```bash
git tag v0.1.0 && git push origin v0.1.0
```

Update the `ref` in each addon repo's `trunk.yaml` to pick up the latest configs.

[Trunk]: https://docs.trunk.io
