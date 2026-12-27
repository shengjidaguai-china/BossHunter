import unittest

from bosshunter.collection.registry import CollectorRegistry


class _StubCollector:
    def __init__(self, tag: str = "default"):
        self.tag = tag


class CollectorRegistryTests(unittest.TestCase):
    def test_init_with_factories(self):
        registry = CollectorRegistry({"alpha": lambda: _StubCollector("a")})

        self.assertIn("alpha", registry.platforms())

    def test_init_without_factories_defaults_to_empty(self):
        registry = CollectorRegistry()

        self.assertEqual(registry.platforms(), ())

    def test_register_adds_platform(self):
        registry = CollectorRegistry()
        registry.register("beta", lambda: _StubCollector("b"))

        self.assertIn("beta", registry.platforms())

    def test_get_returns_collector_instance(self):
        registry = CollectorRegistry({"alpha": lambda: _StubCollector("a")})
        collector = registry.get("alpha")

        self.assertIsInstance(collector, _StubCollector)
        self.assertEqual(collector.tag, "a")

    def test_get_unregistered_platform_raises_value_error(self):
        registry = CollectorRegistry()

        with self.assertRaises(ValueError) as ctx:
            registry.get("nonexistent")

        self.assertIn("nonexistent", str(ctx.exception))

    def test_get_does_not_mask_factory_keyerror_as_unregistered_platform(self):
        # A KeyError raised inside the factory (e.g. missing config key) must
        # propagate, not be misreported as "platform not registered".
        def broken_factory():
            raise KeyError("yupao")

        registry = CollectorRegistry({"yupao": broken_factory})

        with self.assertRaises(KeyError) as ctx:
            registry.get("yupao")

        self.assertIn("yupao", str(ctx.exception))

    def test_get_factory_error_propagates_original_exception_type(self):
        def broken_factory():
            raise RuntimeError("config invalid")

        registry = CollectorRegistry({"broken": broken_factory})

        with self.assertRaises(RuntimeError) as ctx:
            registry.get("broken")

        self.assertIn("config invalid", str(ctx.exception))

    def test_platforms_returns_tuple(self):
        registry = CollectorRegistry({"a": lambda: _StubCollector(), "b": lambda: _StubCollector()})
        platforms = registry.platforms()

        self.assertIsInstance(platforms, tuple)
        self.assertEqual(len(platforms), 2)


if __name__ == "__main__":
    unittest.main()