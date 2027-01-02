import io
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from fogscout import cli, events
from fogscout.checks import CHECKS, Options, check_paths

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
GAME_DATA = os.path.join(DATA, "gamedata")


def run(paths, data_dir=GAME_DATA, disabled=()):
    _project, findings = check_paths(paths, Options(data_dir=data_dir, disabled=set(disabled)))
    return findings


def summary(findings):
    return sorted((os.path.basename(f.path), f.line, f.check) for f in findings)


class SampleAddonTests(unittest.TestCase):
    def test_good_addon_is_clean(self):
        self.assertEqual(run([os.path.join(DATA, "good")]), [])

    def test_broken_addon(self):
        found = summary(run([os.path.join(DATA, "broken")]))
        self.assertEqual(found, [
            ("01_Mistakes.cfg", 13, "side-without-start"),
            ("01_Mistakes.cfg", 14, "side-order"),
            ("01_Mistakes.cfg", 20, "unknown-event"),
            ("01_Mistakes.cfg", 23, "unknown-event"),
            ("01_Mistakes.cfg", 26, "unknown-event"),
            ("01_Ragged.map", 3, "map-not-rectangular"),
            ("02_Lonely_Keep.map", 2, "keep-without-castle"),
            ("02_Lonely_Keep.map", 3, "unknown-terrain"),
            ("02_Lonely_Keep.map", 4, "bad-terrain-code"),
            ("02_Lonely_Keep.map", 4, "duplicate-start"),
            ("02_No_Map.cfg", 5, "missing-map-file"),
            ("03_Unclosed.cfg", 6, "wml-syntax"),
            ("04_Inline.cfg", 16, "side-without-start"),
        ])

    def test_every_check_is_exercised(self):
        found = {f.check for f in run([os.path.join(DATA, "broken")])}
        self.assertEqual(found, {c.name for c in CHECKS})

    def test_disable(self):
        found = run([os.path.join(DATA, "broken")], disabled={"unknown-event", "side-order"})
        self.assertNotIn("unknown-event", {f.check for f in found})
        self.assertNotIn("side-order", {f.check for f in found})

    def test_without_game_data_terrain_is_not_checked(self):
        os.environ.pop("WESNOTH_DATA_DIR", None)
        _project, findings = check_paths([os.path.join(DATA, "broken")], Options())
        checks = {f.check for f in findings}
        if _project.data_dir is None:
            self.assertNotIn("unknown-terrain", checks)
        # The keep check falls back to guessing from the code.
        self.assertIn("keep-without-castle", checks)


class TempAddonTests(unittest.TestCase):
    """Small add-ons written on the fly, one mistake each."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addon = os.path.join(self.root, "My_Addon")
        os.makedirs(os.path.join(self.addon, "maps"))
        os.makedirs(os.path.join(self.addon, "scenarios"))
        self.write("_main.cfg", "[binary_path]\n    path=data/add-ons/My_Addon\n[/binary_path]\n")
        self.write("maps/m.map", "Xu, Xu, Xu, Xu\nXu, 1 Kh, Ch, Xu\nXu, Ch, 2 Kh, Xu\nXu, Xu, Xu, Xu\n")

    def tearDown(self):
        shutil.rmtree(self.root)

    def write(self, name, text):
        with open(os.path.join(self.addon, name), "w", encoding="utf-8") as handle:
            handle.write(textwrap.dedent(text))

    def scenario(self, body):
        self.write("scenarios/s.cfg", "[scenario]\n    id=s\n" + textwrap.dedent(body) + "[/scenario]\n")
        return summary(run([self.addon]))

    def test_userdata_map_path(self):
        self.assertEqual(self.scenario("    map_file=~add-ons/My_Addon/maps/m.map\n"), [])
        found = self.scenario("    map_file=~add-ons/My_Addon/maps/nope.map\n")
        self.assertEqual(found, [("s.cfg", 3, "missing-map-file")])

    def test_unknown_addon_in_userdata_path_is_not_guessed(self):
        self.assertEqual(self.scenario("    map_file=~add-ons/Someone_Else/maps/x.map\n"), [])

    def test_map_data_include(self):
        found = self.scenario("""\
            map_data="{~add-ons/My_Addon/maps/m.map}"
            [side]
                type=Spearman
            [/side]
            [side]
                type=Spearman
            [/side]
            [side]
                type=Spearman
            [/side]
        """)
        self.assertEqual(found, [("s.cfg", 10, "side-without-start")])

    def test_sides_from_macros_are_not_counted(self):
        found = self.scenario("""\
            map_file=m.map
            {PLAYER_SIDE 1}
            [side]
                side=2
                type=Spearman
            [/side]
        """)
        self.assertEqual(found, [])

    def test_leader_with_location(self):
        found = self.scenario("""\
            map_file=m.map
            [side]
            [/side]
            [side]
            [/side]
            [side]
                [leader]
                    type=Spearman
                    location_id=1
                [/leader]
            [/side]
        """)
        self.assertEqual(found, [])

    def test_merged_sides_are_not_counted(self):
        found = self.scenario("""\
            map_file=m.map
            [side]
                side=1
            [/side]
            [+side]
                gold=50
            [/side]
            [side]
                side=2
            [/side]
        """)
        self.assertEqual(found, [])

    def test_custom_event_fired_in_lua_or_macro_is_fine(self):
        self.write("lua.lua", 'wesnoth.game_events.fire("prestrat2")\n')
        found = self.scenario("""\
            map_file=m.map
            [event]
                name=prestrat2
            [/event]
            [event]
                name=sid turn
            [/event]
            {CALL_FUNCTION sid_turn ()}
        """)
        self.assertEqual(found, [])

    def test_event_fired_from_else_branch(self):
        found = self.scenario("""\
            map_file=m.map
            [event]
                name=attacks
            [/event]
        #ifdef EASY
        #else
            [event]
                name=turn 1
                [fire_event]
                    name=attacks
                [/fire_event]
            [/event]
        #endif
        """)
        self.assertEqual(found, [])

    def test_custom_terrain_defined_by_addon(self):
        self.write("terrain.cfg", "[terrain_type]\n    string=^Zz\n[/terrain_type]\n")
        self.write("maps/m.map", "Xu, Xu, Xu, Xu\nXu, 1 Kh, Ch, Xu\nXu, Ch^Zz, 2 Kh, Xu\nXu, Xu, Xu, Xu\n")
        self.assertEqual(self.scenario("    map_file=m.map\n"), [])

    def test_suppression_comment(self):
        found = self.scenario("""\
            map_file=m.map
            [event]
                name=strat # fogscout: ignore
            [/event]
        """)
        self.assertEqual(found, [])


class EventNameTests(unittest.TestCase):
    def test_builtin(self):
        for name in ("start", "new turn", "new_turn", "turn 12", "turn 3 end",
                     "side 2 turn", "side 2 turn 4", "side turn 4 refresh",
                     "menu item my_item", "attacker hits", "unit placed"):
            self.assertTrue(events.is_builtin(name), name)
        for name in ("Start", "turn", "side x turn", "start up", "attacks"):
            self.assertFalse(events.is_builtin(name), name)

    def test_suggestion(self):
        self.assertEqual(events.suggestion("prestrat", set()), "prestart")
        self.assertEqual(events.suggestion("Die", set()), "die")
        self.assertEqual(events.suggestion("turn2", set()), "turn_2")
        self.assertEqual(events.suggestion("side2turn3", set()), "side_2_turn_3")
        self.assertIsNone(events.suggestion("reinforcements_arrive", set()))


class CommandLineTests(unittest.TestCase):
    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(list(args))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def settings_dir(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(root.name)
        return Path(root.name)

    @unittest.skipUnless(sys.version_info >= (3, 11), "needs tomllib")
    def test_project_settings_from_below(self):
        root = self.settings_dir()
        shutil.copytree(GAME_DATA, root / "data")
        (root / "pyproject.toml").write_text(
            '[tool.fogscout]\nformat = "json"\ndata-dir = "data"\n'
            'disable = ["side-order"]\nerrors-only = true\n', encoding="utf-8")
        child = root / "child"
        child.mkdir()
        (child / "pyproject.toml").write_text('[project]\nname = "other"\n', encoding="utf-8")
        os.chdir(child)
        code, out, err = self.call(os.path.join(DATA, "broken"))
        self.assertEqual((code, err), (1, ""))
        findings = json.loads(out)
        self.assertTrue(all(f["severity"] == "error" for f in findings))
        self.assertNotIn("side-order", {f["check"] for f in findings})
        self.assertIn("unknown-terrain", {f["check"] for f in findings})

    @unittest.skipUnless(sys.version_info >= (3, 11), "needs tomllib")
    def test_standalone_settings_and_cli_overrides(self):
        root = self.settings_dir()
        (root / "pyproject.toml").write_text('[tool.fogscout]\nformat = "github"\n', encoding="utf-8")
        (root / ".fogscout.toml").write_text(
            'format = "json"\ndisable = ["side-order"]\nerrors-only = true\ndata-dir = "missing"\n',
            encoding="utf-8")
        broken = os.path.join(DATA, "broken")
        code, out, _ = self.call("--data-dir", GAME_DATA, broken)
        self.assertEqual(code, 1)
        self.assertNotIn("side-order", {f["check"] for f in json.loads(out)})
        code, out, _ = self.call("--data-dir", GAME_DATA, "--disable", "unknown-terrain",
                                 "--format", "text", "--no-errors-only", broken)
        self.assertEqual(code, 1)
        self.assertIn("[side-order]", out)
        self.assertNotIn("[unknown-terrain]", out)
        self.assertIn("warning [", out)

    @unittest.skipUnless(sys.version_info >= (3, 11), "needs tomllib")
    def test_bad_settings_are_usage_errors(self):
        root = self.settings_dir()
        for setting in ('typo = true', 'format = "xml"', 'errors-only = "false"', 'data-dir = 1',
                        'disable = ["typo"]', 'disable = "side-order"', 'disable = [2]', 'disable = ['):
            with self.subTest(setting=setting):
                (root / ".fogscout.toml").write_text(setting, encoding="utf-8")
                code, _, err = self.call("--disable", "side-order", DATA)
                self.assertEqual(code, 2)
                self.assertIn(".fogscout.toml", err)

    def test_settings_without_tomllib(self):
        root = self.settings_dir()
        (root / ".fogscout.toml").write_text('format = "json"\n', encoding="utf-8")
        with mock.patch.object(cli, "tomllib", None):
            code, out, err = self.call("--data-dir", GAME_DATA, os.path.join(DATA, "good"))
        self.assertEqual((code, out), (0, ""))
        self.assertIn("3.11", err)

    def test_clean_exit(self):
        code, out, _ = self.call("--data-dir", GAME_DATA, os.path.join(DATA, "good"))
        self.assertEqual((code, out), (0, ""))

    def test_findings_exit_and_text(self):
        code, out, _ = self.call("--data-dir", GAME_DATA, os.path.join(DATA, "broken"))
        self.assertEqual(code, 1)
        self.assertIn("error [side-order]", out)
        self.assertTrue(out.rstrip().endswith("6 errors, 7 warnings"))

    def test_errors_only_and_exit_zero(self):
        code, out, _ = self.call("--data-dir", GAME_DATA, "--errors-only", "--exit-zero",
                                 os.path.join(DATA, "broken"))
        self.assertEqual(code, 0)
        self.assertNotIn("warning [", out)

    def test_statistics(self):
        code, out, _ = self.call("--data-dir", GAME_DATA, "--statistics",
                                 os.path.join(DATA, "broken"))
        self.assertEqual(code, 1)
        self.assertLess(out.index("Statistics:"), out.rindex("warning"))
        summary = out.split("Statistics:\n", 1)[1].split("\n\n", 1)[0]
        self.assertEqual(summary.splitlines(), [
            "  unknown-event: 3",
            "  side-without-start: 2",
            "  bad-terrain-code: 1",
            "  duplicate-start: 1",
            "  keep-without-castle: 1",
            "  map-not-rectangular: 1",
            "  missing-map-file: 1",
            "  side-order: 1",
            "  unknown-terrain: 1",
            "  wml-syntax: 1",
        ])

    def test_statistics_help_says_ignored_for_json_and_github(self):
        code, out, _ = self.call("--help")
        self.assertEqual(code, 0)
        self.assertIn("most findings first (ignored with --format json and github)",
                      " ".join(out.split()))

    def test_statistics_skipped_when_clean(self):
        code, out, _ = self.call("--data-dir", GAME_DATA, "--statistics",
                                 os.path.join(DATA, "good"))
        self.assertEqual(code, 0)
        self.assertNotIn("Statistics:", out)

    def test_statistics_does_not_affect_json(self):
        broken = os.path.join(DATA, "broken")
        code, out, _ = self.call("--data-dir", GAME_DATA, "--format", "json",
                                 broken)
        code_with, out_with, _ = self.call(
            "--data-dir", GAME_DATA, "--format", "json", "--statistics", broken)
        self.assertEqual(code_with, code)
        self.assertEqual(out_with, out)

    def test_json(self):
        code, out, _ = self.call("--data-dir", GAME_DATA, "--format", "json",
                                 os.path.join(DATA, "broken"))
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(len(data), 13)
        self.assertEqual(set(data[0]), {"path", "line", "column", "severity", "check", "message"})

    def test_github(self):
        _code, out, _ = self.call("--data-dir", GAME_DATA, "--format", "github",
                                  os.path.join(DATA, "broken"))
        self.assertIn("::error file=", out)
        self.assertIn("title=fogscout side-order::", out)

    def test_usage_errors(self):
        self.assertEqual(self.call("--disable", "no-such-check", DATA)[0], 2)
        self.assertEqual(self.call(os.path.join(DATA, "nowhere"))[0], 2)
        self.assertEqual(self.call("--data-dir", DATA, DATA)[0], 2)

    def test_list_checks_ignores_broken_settings(self):
        for name, text in ((".fogscout.toml", 'disable = ["typo"]'),
                           ("pyproject.toml", "[tool.fogscout]\ndisable = [")):
            with self.subTest(name=name):
                root = self.settings_dir()
                (root / name).write_text(text, encoding="utf-8")
                (root / "child").mkdir()
                os.chdir(root / "child")
                code, out, err = self.call("--list-checks")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual([line.split()[0] for line in out.splitlines()], [c.name for c in CHECKS])

    def test_list_checks(self):
        code, out, _ = self.call("--list-checks")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.strip().splitlines()), len(CHECKS))


if __name__ == "__main__":
    unittest.main()
