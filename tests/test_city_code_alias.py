"""City-name aliases must resolve to the catalog code, not silently miss.

Platform job labels carry a district suffix (``北京·朝阳区``) and a few
catalog entries keep the 市 suffix in their canonical name (``北屯市``), so
lookup has to handle both directions of the 市 alias.
"""

from bosshunter.cities import get_city_code


def test_district_qualified_label_resolves_to_city_code(tmp_path):
	missing_cache = tmp_path / "missing.json"
	assert get_city_code("北京·朝阳区", cache_path=missing_cache) == "101010100"
	assert get_city_code("上海市·浦东新区", cache_path=missing_cache) == "101020100"
	assert get_city_code(" 成都·高新区 ", cache_path=missing_cache) == "101270100"


def test_canonical_shi_suffix_city_resolves_without_suffix(tmp_path):
	missing_cache = tmp_path / "missing.json"
	assert get_city_code("北屯市", cache_path=missing_cache) == "101132100"
	assert get_city_code("北屯", cache_path=missing_cache) == "101132100"


def test_exact_and_unknown_names_unchanged(tmp_path):
	missing_cache = tmp_path / "missing.json"
	assert get_city_code("北京", cache_path=missing_cache) == "101010100"
	assert get_city_code("北京市", cache_path=missing_cache) == "101010100"
	assert get_city_code("全国", cache_path=missing_cache) == "100010000"
	assert get_city_code("朝阳区", cache_path=missing_cache) is None
	assert get_city_code("不存在的城市", cache_path=missing_cache) is None
	assert get_city_code("·朝阳区", cache_path=missing_cache) is None
	assert get_city_code("", cache_path=missing_cache) is None
