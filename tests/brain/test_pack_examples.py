"""The example domain packs (examples/packs): each loads into a fresh brain, and the restaurant pack is the one its
builder makes from the menu."""

import json
import os
import unittest

from neurons.pack import check

HERE = os.path.dirname(os.path.abspath(__file__))
PACKS = os.path.join(os.path.dirname(os.path.dirname(HERE)), "examples", "packs")


class ExamplePacksTest(unittest.TestCase):
    def test_the_example_packs_load_into_a_fresh_brain(self):
        for name in ("restaurant.json", "ecommerce.json"):
            with open(os.path.join(PACKS, name), encoding="utf-8") as fh:
                pack = json.load(fh)
            self.assertEqual(check(pack)["refusals"], [], name)

    def test_the_restaurant_pack_is_built_from_the_menu(self):
        from examples.packs.build_restaurant import MENU, build
        with open(MENU, encoding="utf-8") as fh:
            built = build(json.load(fh))
        with open(os.path.join(PACKS, "restaurant.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), built, "run python -m examples.packs.build_restaurant")


if __name__ == "__main__":
    unittest.main()
