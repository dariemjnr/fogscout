# Contributing to fogscout

Thanks for helping. This guide covers how to test a change, add a check and
send a pull request.

Everyone who takes part, in issues, pull requests or anywhere else in the
project, is expected to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Reporting a bug

Open an issue with:

- the smallest map or scenario that shows the problem (paste it, or attach
  it as a file),
- the output of `fogscout --version` and the command you ran,
- what you expected and what happened instead,
- your Wesnoth version, if the problem is about terrain codes or mainline
  maps.

False positives are bugs. If fogscout reports something that the game
handles fine, please tell us.

## Running the tests

You need Python 3.10 or newer. There are no dependencies to install.

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
PYTHONPATH=src python3 -m fogscout --data-dir tests/data/gamedata tests/data/broken
ruff check src tests     # optional; CI runs it
```

CI runs the tests with Python 3.10 to 3.13 on Linux, and on macOS and
Windows. It also runs fogscout over mainline Wesnoth's data and shows the
findings, so you can see whether a change adds noise.

To try a change against mainline yourself:

```sh
git clone --depth 1 --filter=blob:none --sparse https://github.com/wesnoth/wesnoth.git
git -C wesnoth sparse-checkout set data
PYTHONPATH=src python3 -m fogscout --data-dir wesnoth/data \
    wesnoth/data/campaigns wesnoth/data/multiplayer
```

## Code layout

| Path | Purpose |
| --- | --- |
| `src/fogscout/wml.py` | A forgiving WML reader that keeps line and column numbers |
| `src/fogscout/maps.py` | Reading `.map` data and hex neighbours |
| `src/fogscout/terrain.py` | Finding the game's data and loading terrain types |
| `src/fogscout/events.py` | Built-in event names and spelling suggestions |
| `src/fogscout/checks.py` | The checks and the list of them |
| `src/fogscout/cli.py` | The command line and output formats |
| `tests/` | Tests; sample add-ons are in `tests/data/` |

## Ideas for a first change

Issues labelled "good first issue" are small, well-described changes
that are a good way to learn the code. Leave a comment on one before you
start, so two people don't work on the same thing.

## Adding a check

1. Add it to `CHECKS` in `checks.py` with a name, a severity and a one-line
   description. Use `error` only when the game refuses to load the file.
2. Write the check so that it stays quiet when it can't be sure, for example
   when a value comes from a variable or a macro.
3. Add a case to the broken sample add-on in `tests/data/broken`, and make
   sure the good one in `tests/data/good` stays clean.
4. Run it over mainline (see above) and say in the pull request how many
   findings it adds there and whether they are real.
5. Add it to the table in `README.md` and to `CHANGELOG.md`.

## Sending a pull request

- Keep it to one change, with tests.
- Describe what a user would see before and after.
- Say which Wesnoth version you checked against, when it matters.

## License

By contributing, you agree that your contribution is released under the
project's [MIT License](LICENSE).
