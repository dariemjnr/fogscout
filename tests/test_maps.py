import unittest

from fogscout import maps, terrain


class MapTests(unittest.TestCase):
    def test_cells_and_starting_positions(self):
        game_map = maps.parse_map("Xu, Xu, Xu\nXu, 1 Kh, Xu\nXu, Gg^Vh, Xu\n")
        self.assertTrue(game_map.rectangular)
        self.assertEqual(game_map.problems, [])
        keep = game_map.starts["1"][0]
        self.assertEqual((keep.code, keep.x, keep.y, keep.line, keep.column), ("Kh", 1, 1, 2, 5))
        village = game_map.at(2, 1)
        self.assertEqual((village.base, village.overlay), ("Gg", "^Vh"))

    def test_several_labels_on_one_hex(self):
        game_map = maps.parse_map("Xu, Xu\nXu, 1 north Kh\n")
        self.assertEqual(sorted(game_map.starts), ["1", "north"])

    def test_not_rectangular(self):
        game_map = maps.parse_map("Gg, Gg, Gg\nGg, Gg\nGg, Gg, Gg\n")
        self.assertFalse(game_map.rectangular)
        problem = game_map.problems[0]
        self.assertEqual((problem.check, problem.line), ("map-not-rectangular", 2))

    def test_bad_codes(self):
        game_map = maps.parse_map("Gg, , Ggggg, Gg^Vh^Ff\n")
        checks = [(p.check, p.column) for p in game_map.problems]
        self.assertEqual(checks, [("bad-terrain-code", 4), ("bad-terrain-code", 7),
                                  ("bad-terrain-code", 14)])

    def test_unusual_characters_are_allowed(self):
        game_map = maps.parse_map("Ww^Bw|, Ww^Bw/, Ww^Bw\\, _off^_usr\n")
        self.assertEqual(game_map.problems, [])

    def test_blank_lines_and_legacy_header(self):
        text = "border_size=1\nusage=map\n\nGg, Gg\n\nGg, Gg\n"
        game_map = maps.parse_map(text)
        self.assertEqual(len(game_map.rows), 2)
        self.assertEqual(game_map.rows[1][0].line, 6)

    def test_first_line_offset(self):
        game_map = maps.parse_map("\nGg, Gg\nGg, Gg", first_line=10)
        self.assertEqual(game_map.rows[0][0].line, 11)

    def test_neighbours_follow_wesnoth_hex_layout(self):
        # 5 columns by 5 rows, labelled by position.
        rows = []
        for r in range(5):
            rows.append(", ".join("C%d%d" % (r, c) for c in range(5)))
        game_map = maps.parse_map("\n".join(rows))
        # File column 2 is game x 1 (0-based), an odd column: shifted down.
        odd = {c.code for c in game_map.neighbours(game_map.at(2, 2))}
        self.assertEqual(odd, {"C12", "C32", "C21", "C31", "C23", "C33"})
        # File column 1 is game x 0, an even column.
        even = {c.code for c in game_map.neighbours(game_map.at(2, 1))}
        self.assertEqual(even, {"C11", "C31", "C10", "C20", "C12", "C22"})


class TerrainTests(unittest.TestCase):
    def test_known_codes(self):
        terrain_set = terrain.TerrainSet(codes={"Gg", "^Vh", "Kh", "_off^_usr"},
                                         keeps={"Kh"}, castles={"Kh", "Ch"})
        self.assertTrue(terrain_set.known("Gg"))
        self.assertTrue(terrain_set.known("Gg^Vh"))
        self.assertTrue(terrain_set.known("_off^_usr"))
        self.assertFalse(terrain_set.known("Gx"))
        self.assertFalse(terrain_set.known("Gg^Vx"))
        self.assertTrue(terrain_set.is_keep("Kh"))
        self.assertTrue(terrain_set.is_castle("Ch"))
        self.assertFalse(terrain_set.is_keep("Ch"))

    def test_codes_built_by_macros(self):
        from fogscout import wml
        doc = wml.parse("#define JUNGLE ID\n[terrain_type]\n    string=^Vj{ID}\n[/terrain_type]\n#enddef\n")
        terrain_set = terrain.TerrainSet(codes={"Gg"})
        terrain_set.add_from(doc)
        self.assertTrue(terrain_set.known("Gg^VjA"))
        self.assertFalse(terrain_set.known("Gg^Vk"))

    def test_guesses_without_game_data(self):
        self.assertTrue(terrain.guess_is_keep("Kud"))
        self.assertTrue(terrain.guess_is_keep("Mm^Kov"))
        self.assertTrue(terrain.guess_is_castle("Ce"))
        self.assertFalse(terrain.guess_is_castle("Gg"))


if __name__ == "__main__":
    unittest.main()
