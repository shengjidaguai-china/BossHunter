"""Non-scalar city record fields must not leak Python reprs into snapshots."""

from bosshunter.cities import _city_record, _flatten_city_groups


def test_non_scalar_name_or_code_is_rejected_not_repr():
	assert _city_record({"name": {"x": 1}, "code": "101270100"}) is None
	assert _city_record({"name": ["成都"], "code": "101270100"}) is None
	assert _city_record({"name": True, "code": "101270100"}) is None
	assert _city_record({"name": "成都", "code": ["101270100"]}) is None


def test_non_scalar_first_char_falls_back_and_hot_string_false_is_not_hot():
	record = _city_record(
		{"name": "成都", "code": 101270100, "first_char": {"a": 1}, "firstChar": "c", "hot": "false"}
	)
	assert record == {"name": "成都", "code": "101270100", "first_char": "C", "hot": False}

	record = _city_record({"name": "成都", "code": "101270100", "first_char": ["C"], "hot": "0"})
	assert record["first_char"] == ""
	assert record["hot"] is False


def test_group_first_char_non_scalar_and_valid_values_preserved():
	records = _flatten_city_groups(
		{
			"zpData": {
				"cityGroup": [
					{
						"firstChar": {"x": 1},
						"cityList": [{"name": "成都", "code": "101270100", "hot": "true"}],
					},
					{
						"firstChar": "b",
						"cityList": [{"name": "北京", "code": "101010100", "hot": 1}],
					},
				]
			}
		}
	)
	assert records == [
		{"name": "成都", "code": "101270100", "first_char": "", "hot": True},
		{"name": "北京", "code": "101010100", "first_char": "B", "hot": True},
	]
	assert _city_record({"name": " 成都 ", "code": "101270100", "first_char": "c", "hot": True}) == {
		"name": "成都",
		"code": "101270100",
		"first_char": "C",
		"hot": True,
	}
