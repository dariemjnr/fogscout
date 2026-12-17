## What this changes

<!-- What a user would see before and after this change. -->

Fixes #

## Why

<!-- The problem it solves, or the issue it comes from. -->

## How I tested it

<!-- The commands you ran, and the Wesnoth version you checked against when it matters. -->

## Checklist

- [ ] `PYTHONPATH=src python3 -m unittest discover -s tests` passes
- [ ] `ruff check src tests` is clean
- [ ] I added a case to `tests/data/broken`, and `tests/data/good` stays clean
- [ ] For a new or changed check: I ran it over mainline and say below how many findings it adds there and whether they are real
- [ ] I updated the table in `README.md` and `CHANGELOG.md`
