import io
import json
import os
import shutil
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout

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
            ("04_Inline.cfg", 23, "location-off-map"),
            ("05_Off_Map.cfg", 19, "location-off-map"),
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

    def test_location_off_map_tags_and_skips(self):
        found = self.scenario("""\
            map_file=m.map
            [side]
                side=1
                no_leader=yes
                x=0
                y=1
            [/side]
            [event]
                name=prestart
                [item]
                    x=2
                    y=3
                [/item]
                [label]
                    x=3
                    y=1
                [/label]
                [unit]
                    type=Spearman
                    x=2
                    y=2
                [/unit]
                [unit]
                    type=Spearman
                    x=$spawn_x
                    y=99
                [/unit]
                [unit]
                    type=Spearman
                    x=1,2
                    y=99
                [/unit]
            [/event]
        """)
        self.assertEqual(
            found,
            [
                ("s.cfg", 7, "location-off-map"),
                ("s.cfg", 13, "location-off-map"),
                ("s.cfg", 17, "location-off-map"),
            ],
        )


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

    def test_clean_exit(self):
        code, out, _ = self.call("--data-dir", GAME_DATA, os.path.join(DATA, "good"))
        self.assertEqual((code, out), (0, ""))

    def test_findings_exit_and_text(self):
        code, out, _ = self.call("--data-dir", GAME_DATA, os.path.join(DATA, "broken"))
        self.assertEqual(code, 1)
        self.assertIn("error [side-order]", out)
        self.assertTrue(out.rstrip().endswith("6 errors, 9 warnings"))

    def test_errors_only_and_exit_zero(self):
        code, out, _ = self.call("--data-dir", GAME_DATA, "--errors-only", "--exit-zero",
                                 os.path.join(DATA, "broken"))
        self.assertEqual(code, 0)
        self.assertNotIn("warning [", out)

    def test_json(self):
        code, out, _ = self.call("--data-dir", GAME_DATA, "--format", "json",
                                 os.path.join(DATA, "broken"))
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(len(data), 15)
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

    def test_list_checks(self):
        code, out, _ = self.call("--list-checks")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.strip().splitlines()), len(CHECKS))


if __name__ == "__main__":
    unittest.main()
