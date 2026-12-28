"""Hand-edited non-string ai.model must not survive config loading."""

import tempfile
import unittest
from pathlib import Path

from bosshunter.config import DEFAULTS, load_config


def _load(text: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.yaml"
        path.write_text(text, encoding="utf-8")
        return load_config(path)


class AiModelTypeTests(unittest.TestCase):
    def test_mapping_and_list_model_fall_back_to_default(self):
        for text in (
            "ai:\n  model:\n    name: foo\n",
            "ai:\n  model: [a, b]\n",
            "ai:\n  model: true\n",
        ):
            with self.subTest(text=text):
                cfg = _load(text)
                self.assertEqual(cfg["ai"]["model"], DEFAULTS["ai"]["model"])

    def test_numeric_model_is_coerced_to_string(self):
        cfg = _load("ai:\n  model: 123\n")
        self.assertEqual(cfg["ai"]["model"], "123")

    def test_string_model_and_preset_default_preserved(self):
        cfg = _load("ai:\n  model: my-model\n")
        self.assertEqual(cfg["ai"]["model"], "my-model")
        # A preset with an empty default keeps empty rather than inheriting.
        cfg = _load("ai:\n  service: codex_cli\n  model: [a]\n")
        self.assertEqual(cfg["ai"]["model"], "")


if __name__ == "__main__":
    unittest.main()
