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

    def test_numeric_platform_key_normalized_consistently(self):
        # A numeric key (e.g. an unquoted YAML mapping key) registered via
        # __init__ must be reachable by the string form the collection
        # order normalization produces, and vice versa via register().
        registry = CollectorRegistry({123: lambda: _StubCollector("init")})

        self.assertEqual(registry.platforms(), ("123",))
        self.assertEqual(registry.get("123").tag, "init")
        self.assertEqual(registry.get(123).tag, "init")

        registry.register(456, lambda: _StubCollector("registered"))

        self.assertEqual(registry.get(456).tag, "registered")
        self.assertEqual(registry.get("456").tag, "registered")

    def test_platform_whitespace_normalized_consistently(self):
        registry = CollectorRegistry({" boss ": lambda: _StubCollector("a")})

        self.assertEqual(registry.platforms(), ("boss",))
        self.assertEqual(registry.get("boss").tag, "a")
        self.assertEqual(registry.get(" boss ").tag, "a")

        registry.register(" zhilian ", lambda: _StubCollector("b"))

        self.assertEqual(registry.get("zhilian").tag, "b")

    def test_duplicate_platform_after_normalization_collapses(self):
        registry = CollectorRegistry({
            "boss": lambda: _StubCollector("first"),
            " boss ": lambda: _StubCollector("second"),
        })

        self.assertEqual(registry.platforms(), ("boss",))
        self.assertEqual(registry.get("boss").tag, "second")

    def test_get_unhashable_platform_raises_value_error(self):
        registry = CollectorRegistry({"boss": lambda: _StubCollector("a")})

        with self.assertRaises(ValueError):
            registry.get(["boss"])

    def test_platforms_returns_tuple(self):
        registry = CollectorRegistry({"a": lambda: _StubCollector(), "b": lambda: _StubCollector()})
        platforms = registry.platforms()

        self.assertIsInstance(platforms, tuple)
        self.assertEqual(len(platforms), 2)


if __name__ == "__main__":
    unittest.main()