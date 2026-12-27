import tempfile
import unittest
from pathlib import Path

from bosshunter.config import load_config


def _load(collection_yaml: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.yaml"
        path.write_text(f"collection:\n{collection_yaml}", encoding="utf-8")
        return load_config(path)["collection"]


class DeliveryCooldownConfigTests(unittest.TestCase):
    def test_nonfinite_cooldown_falls_back_to_defaults(self):
        # YAML .inf/.nan are legal literals in a hand-edited config. Downstream
        # the web cooldown does float(value) + random.uniform + Event.wait:
        # inf crashes wait() with OverflowError and nan silently skips the
        # safety cooldown, so loading must fall back to the defaults.
        for literal in (".inf", "-.inf", ".nan"):
            with self.subTest(literal=literal):
                collection = _load(
                    f"  delivery_cooldown_min_minutes: {literal}\n"
                    f"  delivery_cooldown_max_minutes: {literal}\n"
                )
                self.assertEqual(collection["delivery_cooldown_min_minutes"], 5)
                self.assertEqual(collection["delivery_cooldown_max_minutes"], 15)

    def test_malformed_cooldown_falls_back_to_defaults(self):
        # A huge integer overflows float() downstream (OverflowError, not
        # caught there); booleans/containers/null/non-numeric strings are not
        # minute counts either.
        huge = "1" + "0" * 400
        for literal in (huge, "true", "false", "null", "abc", "'inf'", "'nan'", "[5]", "{minutes: 5}"):
            with self.subTest(literal=literal):
                collection = _load(
                    f"  delivery_cooldown_min_minutes: {literal}\n"
                    f"  delivery_cooldown_max_minutes: {literal}\n"
                )
                self.assertEqual(collection["delivery_cooldown_min_minutes"], 5)
                self.assertEqual(collection["delivery_cooldown_max_minutes"], 15)

    def test_valid_cooldown_values_are_preserved(self):
        collection = _load(
            "  delivery_cooldown_min_minutes: 0\n"
            "  delivery_cooldown_max_minutes: 7.5\n"
        )
        self.assertEqual(collection["delivery_cooldown_min_minutes"], 0)
        self.assertEqual(collection["delivery_cooldown_max_minutes"], 7.5)

        # Numeric strings were accepted downstream via float(); keep them working.
        collection = _load(
            "  delivery_cooldown_min_minutes: '3'\n"
            "  delivery_cooldown_max_minutes: ' 12.5 '\n"
        )
        self.assertEqual(collection["delivery_cooldown_min_minutes"], 3)
        self.assertEqual(collection["delivery_cooldown_max_minutes"], 12.5)

    def test_out_of_range_cooldown_is_clamped_to_schema_bounds(self):
        # config_schema.json declares 0-240 minutes; a finite hand-edited
        # value outside that must not park delivery for days.
        collection = _load(
            "  delivery_cooldown_min_minutes: -3\n"
            "  delivery_cooldown_max_minutes: 99999\n"
        )
        self.assertEqual(collection["delivery_cooldown_min_minutes"], 0)
        self.assertEqual(collection["delivery_cooldown_max_minutes"], 240)


if __name__ == "__main__":
    unittest.main()
