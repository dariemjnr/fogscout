# fogscout

`fogscout` finds common mistakes in [Battle for Wesnoth](https://www.wesnoth.org/)
maps and scenarios before you start the game. Point it at an add-on folder
and it tells you which map won't load, which side will lose its leader to
the recall list and which event will never fire, with the file, line and
column of each one.

```console
$ fogscout My_Campaign
My_Campaign/maps/02_Lonely_Keep.map:3:13: error [unknown-terrain] terrain code 'Gx' is not defined by the game or this add-on; the game will refuse to load this map
My_Campaign/scenarios/01_Mistakes.cfg:14:9: error [side-order] this is [side] number 2 in the scenario but it says side=3; sides must be listed in order, and the game refuses to load the scenario ("Invalid side definition")
My_Campaign/scenarios/01_Mistakes.cfg:20:9: warning [unknown-event] the game never fires an event called 'prestrat' and nothing here fires it with [fire_event]; did you mean 'prestart'?
...

6 errors, 7 warnings
```

fogscout is written in Python with no dependencies, so it runs anywhere
Wesnoth's own tools do, and it is quick: it checks all of mainline's
campaigns and multiplayer maps in a few seconds.

fogscout is an independent project. It is not affiliated with or endorsed
by the Battle for Wesnoth project.

## What it checks

| Check | Severity | What it finds |
| --- | --- | --- |
| `wml-syntax` | error | A `.cfg` file whose tags don't balance or whose strings aren't closed |
| `map-not-rectangular` | error | Map rows with different numbers of hexes. The game refuses to load the map |
| `bad-terrain-code` | error | An empty hex, a code with two `^`, or a layer longer than four characters |
| `unknown-terrain` | error | A terrain code that neither the game nor the add-on defines. Needs the game's data |
| `duplicate-start` | warning | The same starting position on two hexes. The game keeps only one |
| `keep-without-castle` | warning | A starting keep with no castle next to it, so that leader can't recruit |
| `missing-map-file` | error | `map_file=` names a map that can't be found |
| `side-order` | error | A `[side]` whose `side=` doesn't match its place. The game stops with "Invalid side definition" |
| `side-without-start` | warning | A leader with no `x,y` and no matching starting position, who ends up on the recall list |
| `unknown-event` | warning | An `[event]` name that looks like a misspelled built-in event, such as `prestrat` or `turn2` |

`fogscout --list-checks` prints the same list.

Maps are checked both as `.map` files and as inline `map_data=` in a
scenario. The scenario checks look at the scenario's map, so a side is
matched against the starting positions it will really have.

fogscout tries hard not to cry wolf. It skips anything it can't know for
sure from the files alone: sides inside `#ifdef` blocks or written by a
macro, leaders placed by `x,y` or `location_id`, maps that are generated or
built by a macro, and event names that the add-on fires itself with
`[fire_event]`, Lua or a macro. Custom event names are fine. Only names that
are one small slip away from a built-in event are reported.

## How it relates to wmllint and the other Wesnoth tools

Wesnoth ships with tools for WML in `data/tools`, and fogscout is meant to
run beside them, not to replace them:

- **wmllint** upgrades old WML to the current syntax and checks many
  things about units, recruit lists, translation marks and references
  between scenarios.
- **wmlscope** cross-references macros and files, and finds macros and
  resources that are used but never defined.
- **wmlindent** formats WML.
- **The WML schema** checks unit and core config files against their
  expected keys.

None of them reads a scenario together with its map. fogscout's checks are
about that join: whether the map will load, whether every side has a place
to start, whether a starting keep has castle to recruit onto, and whether an
event name is one the game will ever fire. They are mistakes that the game
itself only shows when you load the scenario, often as a leader quietly
missing from the map.

## Install

fogscout needs Python 3.10 or newer. It isn't on PyPI yet, so install it from
GitHub:

```sh
pip install git+https://github.com/dariemjnr/fogscout.git
```

Or run it from a clone without installing anything:

```sh
git clone https://github.com/dariemjnr/fogscout.git
PYTHONPATH=fogscout/src python3 -m fogscout path/to/your/add-on
```

## Usage

```sh
fogscout                                   # the current folder
fogscout ~/.local/share/wesnoth/1.18/data/add-ons/My_Campaign
fogscout scenarios/03_Bridge.cfg maps/03_Bridge.map
fogscout --errors-only My_Campaign         # only what stops the game loading
fogscout --disable keep-without-castle,unknown-event My_Campaign
fogscout --format json My_Campaign
```

| Option | Meaning |
| --- | --- |
| `--data-dir DIR` | The game's `data` folder, used to check terrain codes and find mainline maps |
| `--disable CHECK` | Turn off a check. Give it more than once or as a comma-separated list |
| `--errors-only` | Report only problems that stop the game loading |
| `--format text\|json\|github` | Output format. `github` writes annotations for GitHub Actions |
| `--statistics` | Print a summary of how many findings each check produced, most findings first (ignored with --format json and github) |
| `--exit-zero` | Exit with status 0 even when something is found |
| `--list-checks` | List all checks without reading settings, then exit |

The exit status is 0 when nothing was found, 1 when something was found and
2 for a usage error, such as an unknown check name.

### Settings file

On Python 3.11 and newer you can put defaults in `pyproject.toml`:

```toml
[tool.fogscout]
disable = ["keep-without-castle", "unknown-event"]
data-dir = "../wesnoth/data"
errors-only = false
format = "json"
```

Or put the same keys in `.fogscout.toml` without the `[tool.fogscout]` line.
All four keys are optional. A relative `data-dir` starts at the folder that
contains the settings file. The formats are `text`, `json` and `github`.

fogscout searches from the current folder upwards and uses the first settings
it finds. In the same folder, `.fogscout.toml` wins. A `pyproject.toml` with
no fogscout settings doesn't stop the search.

Command-line options override the corresponding settings. For example,
`--disable side-order` replaces the whole list above, and `--no-errors-only`
brings warnings back. Unknown settings and check names give exit status 2.
Python 3.10 still works with command-line options. It prints a note when
it skips a settings file because it has no built-in TOML reader.

### The game's data

To know which terrain codes exist, fogscout reads them from your own copy of
the game, so it always matches the version you play. It looks in this order:

1. `--data-dir`
2. the `WESNOTH_DATA_DIR` environment variable
3. a `data` folder above the files you check, when you run it inside a
   Wesnoth source tree
4. the usual install places on Linux (including Flatpak and Steam), macOS and
   Windows

Without the game's data, everything still works except `unknown-terrain`,
and keeps and castles are recognised by their codes. fogscout prints a note
when that happens.

fogscout doesn't include any of Wesnoth's code or data.

### Turning off a finding

Put a comment on the line that fogscout reports, in a `.cfg` or `.map` file:

```
    [event]
        name=lastbreath # fogscout: ignore unknown-event
    [/event]
```

`# fogscout: ignore` with no check names turns off every check on that line,
and you can list several checks separated by commas.

## Using it in GitHub Actions

With `--format github`, each finding shows up as an annotation on the line in
the pull request:

```yaml
name: fogscout
on: [push, pull_request]
jobs:
  fogscout:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install git+https://github.com/dariemjnr/fogscout.git
      - run: fogscout --format github .
```

A runner has no copy of the game, so `unknown-terrain` is skipped there. To
turn it on, check out the game's data with a sparse checkout of
[wesnoth/wesnoth](https://github.com/wesnoth/wesnoth) and pass its `data`
folder with `--data-dir`. This project's own CI shows how.

## Using it with pre-commit

With [pre-commit](https://pre-commit.com/), add fogscout to your add-on's
`.pre-commit-config.yaml`:

```yaml
repos:
  - repo: https://github.com/dariemjnr/fogscout
    rev: v0.1.0
    hooks:
      - id: fogscout
```

The hook runs only when `.cfg` or `.map` files change. As in CI,
`unknown-terrain` needs `--data-dir` (via `args:`) or `WESNOTH_DATA_DIR`
pointing at your game's `data` folder.

## Results on mainline Wesnoth

fogscout's CI runs it over all of mainline's campaigns, multiplayer maps, AI
and test scenarios, and the results stay small. On Wesnoth 1.18.8 it reads
every file with no syntax errors in about six seconds, and reports 8
findings, none of them errors:

- one misspelled event name, `name=attacks` instead of `attack`, in an unused
  macro in *Legend of Wesmere*,
- seven starting keeps with no castle next to them, which are mostly on
  purpose, such as AI test arenas and scenarios where a side isn't meant to
  recruit. They are warnings for that reason.

The development branch gives the same kinds of findings, with two more keeps.

## Contributing

Bug reports with a small map or scenario that shows the problem are the most
helpful thing you can send, especially for false positives. See
[CONTRIBUTING.md](CONTRIBUTING.md) for how to run the tests and add a check.
Everyone taking part is expected to follow the
[Code of Conduct](CODE_OF_CONDUCT.md).

## License

fogscout is released under the [MIT License](LICENSE).

Battle for Wesnoth is free software under the GNU GPL, version 2 or later.
fogscout reads the game's data from your own installation at run time and
doesn't copy any of it.
