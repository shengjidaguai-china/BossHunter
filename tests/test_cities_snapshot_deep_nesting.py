"""Deeply nested city cache JSON must fall back to the bundled snapshot."""

from bosshunter.cities import load_city_snapshot


def test_deeply_nested_city_cache_falls_back_to_bundled(tmp_path):
	cache_path = tmp_path / "cities.cache.json"
	cache_path.write_text("[" * 20000 + "]" * 20000, encoding="utf-8")

	snapshot = load_city_snapshot(cache_path=cache_path)

	assert snapshot["source"] == "bundled"
	assert len(snapshot["cities"]) >= 300


def test_deeply_nested_object_city_cache_falls_back_to_bundled(tmp_path):
	cache_path = tmp_path / "cities.cache.json"
	cache_path.write_text('{"a":' * 20000 + "1" + "}" * 20000, encoding="utf-8")

	snapshot = load_city_snapshot(cache_path=cache_path)

	assert snapshot["source"] == "bundled"
