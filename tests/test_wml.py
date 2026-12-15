import unittest

from fogscout import wml


class ParseTests(unittest.TestCase):
    def test_tags_and_attributes(self):
        doc = wml.parse(
            '[scenario]\n    id=one\n    name= _ "One"\n'
            "    [side]\n        side=1\n    [/side]\n[/scenario]\n"
        )
        scenario = doc.root.children[0]
        self.assertEqual(scenario.tag, "scenario")
        self.assertEqual(scenario.text("id"), "one")
        self.assertEqual(scenario.text("name"), "One")
        side = scenario.child_list("side")[0]
        self.assertEqual(side.text("side"), "1")
        self.assertEqual(side.get("side").line, 5)
        self.assertEqual(side.parent, scenario)

    def test_multiline_string_keeps_line_numbers(self):
        doc = wml.parse('[a]\n    text="one\ntwo\nthree"\n    after=1\n[/a]\n')
        node = doc.root.children[0]
        self.assertEqual(node.text("text"), "one\ntwo\nthree")
        self.assertEqual(node.get("after").line, 5)

    def test_doubled_quotes_and_concatenation(self):
        doc = wml.parse('[a]\n    text= _ "He said ""hi""" + " to " +\n        "me"\n[/a]\n')
        self.assertEqual(doc.root.children[0].text("text"), 'He said "hi" to me')

    def test_unquoted_plus_is_part_of_the_value(self):
        doc = wml.parse("[a]\n    increase=+10%\n[/a]\n")
        self.assertEqual(doc.root.children[0].text("increase"), "+10%")

    def test_comma_keys(self):
        doc = wml.parse("[unit]\n    x,y=4,5\n[/unit]\n")
        node = doc.root.children[0]
        self.assertEqual((node.text("x"), node.text("y")), ("4", "5"))

    def test_comments_and_raw_strings(self):
        doc = wml.parse(
            '[lua]\n    code=<< -- a [tag] and a "quote" and a # sign\n'
            "    >> # comment [x]\n[/lua]\n"
        )
        node = doc.root.children[0]
        self.assertIn('"quote"', node.text("code"))
        self.assertEqual(node.children, [])

    def test_macros_are_recorded_not_expanded(self):
        doc = wml.parse(
            "[scenario]\n    {DEFAULT_SCHEDULE}\n    turns={TURNS 20 18 16}\n"
            "    {MACRO_WITH_ARG (\n        [event]\n        [/event]\n    )}\n[/scenario]\n"
        )
        scenario = doc.root.children[0]
        self.assertEqual([m[0] for m in scenario.macros][0], "{DEFAULT_SCHEDULE}")
        self.assertEqual(len(scenario.macros), 2)
        self.assertTrue(scenario.get("turns").dynamic)
        self.assertEqual(scenario.children, [])

    def test_variables_make_values_dynamic(self):
        doc = wml.parse("[event]\n    name=$event_name\n[/event]\n")
        self.assertTrue(doc.root.children[0].get("name").dynamic)

    def test_define_bodies_are_separate_and_lenient(self):
        doc = wml.parse("#define OPEN_EVENT NAME\n    [event]\n        name={NAME}\n#enddef\n[a]\n[/a]\n")
        self.assertEqual([c.tag for c in doc.root.children], ["a"])
        body = doc.macros["OPEN_EVENT"]
        self.assertEqual(body.children[0].tag, "event")
        self.assertEqual(body.children[0].line, 2)
        self.assertEqual(doc.root.children[0].line, 5)

    def test_enddef_on_the_same_line(self):
        doc = wml.parse("#define TURNS\n30#enddef\n[a]\n[/a]\n")
        self.assertIn("TURNS", doc.macros)
        self.assertEqual(doc.root.children[0].line, 3)

    def test_only_the_first_branch_of_ifdef_is_read(self):
        doc = wml.parse(
            "[s]\n#ifdef EASY\n    [side]\n        gold=100\n#else\n"
            "    [side]\n        gold=50\n#endif\n    [/side]\n[/s]\n"
        )
        sides = doc.root.children[0].child_list("side")
        self.assertEqual(len(sides), 1)
        self.assertEqual(sides[0].text("gold"), "100")
        self.assertTrue(sides[0].conditional)
        self.assertIn("gold=50", doc.skipped[0][1])

    def test_unbalanced_tags_raise(self):
        with self.assertRaises(wml.WMLError) as caught:
            wml.parse("[scenario]\n    [side]\n[/scenario]\n")
        self.assertEqual(caught.exception.line, 3)
        with self.assertRaises(wml.WMLError) as caught:
            wml.parse("[scenario]\n")
        self.assertEqual(caught.exception.line, 1)
        with self.assertRaises(wml.WMLError):
            wml.parse("[/side]\n")

    def test_unclosed_string_raises(self):
        with self.assertRaises(wml.WMLError) as caught:
            wml.parse('[a]\n    text="never closed\n[/a]\n')
        self.assertEqual(caught.exception.line, 2)

    def test_suppression_comments(self):
        doc = wml.parse(
            "[a]\n    x=1 # fogscout: ignore side-order, unknown-event\n"
            "    y=2 # fogscout: ignore\n[/a]\n"
        )
        self.assertEqual(doc.suppressed[2], {"side-order", "unknown-event"})
        self.assertEqual(doc.suppressed[3], {"*"})

    def test_byte_order_mark_and_textdomain(self):
        doc = wml.parse("﻿#textdomain wesnoth-test\n[a]\n[/a]\n")
        self.assertEqual(doc.textdomain, "wesnoth-test")


if __name__ == "__main__":
    unittest.main()
