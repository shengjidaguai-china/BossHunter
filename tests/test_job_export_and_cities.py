import csv
import io
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from openpyxl import load_workbook

from bosshunter.cities import CityRefreshError, load_city_snapshot, refresh_city_cache, validate_city_snapshot
from bosshunter.db import get_db, insert_job, update_job_status
from bosshunter.job_export import InvalidJobSelectionError, build_csv, build_xlsx, export_jobs


def _job(job_id: str, *, city: str = "北京", company: str = "Example") -> dict:
	return {
		"id": job_id,
		"title": "Engineer",
		"company": company,
		"salary": "10-20K",
		"city": city,
		"experience": "1-3 years",
		"jd": "Build product features",
		"hr_name": "HR",
		"hr_title": "Recruiter",
		"hr_active": "active",
		"company_size": "100-499",
		"company_industry": "Software",
		"url": f"https://example.com/jobs/{job_id}",
	}


def _csv_ids(content: bytes) -> set[str]:
	rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
	id_column = rows[0].index("岗位 ID")
	return {row[id_column] for row in rows[1:]}


def test_bundled_city_snapshot_is_complete_and_offline(tmp_path):
	with patch("bosshunter.cities.httpx.get") as http_get:
		snapshot = load_city_snapshot(cache_path=tmp_path / "cities.cache.json")

	assert snapshot["source"] == "bundled"
	assert len(snapshot["cities"]) >= 300
	codes = {city["name"]: city["code"] for city in snapshot["cities"]}
	assert codes.items() >= {
		"北京": "101010100",
		"上海": "101020100",
		"广州": "101280100",
		"深圳": "101280600",
	}.items()
	http_get.assert_not_called()


def test_invalid_city_cache_falls_back_without_network(tmp_path):
	cache_path = tmp_path / "cities.cache.json"
	cache_path.write_text("<html>not-json</html>", encoding="utf-8")
	with patch("bosshunter.cities.httpx.get") as http_get:
		snapshot = load_city_snapshot(cache_path=cache_path)

	assert snapshot["source"] == "bundled"
	http_get.assert_not_called()


def test_html_city_refresh_does_not_overwrite_cache(tmp_path):
	cache_path = tmp_path / "cities.cache.json"
	original = load_city_snapshot(cache_path=cache_path)
	cache_path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
	response = SimpleNamespace(
		status_code=200,
		headers={"content-type": "text/html"},
		text="<html>blocked</html>",
	)

	with pytest.raises(CityRefreshError):
		refresh_city_cache(cache_path, fetcher=lambda *args, **kwargs: response)

	assert json.loads(cache_path.read_text(encoding="utf-8"))["schema"] == "bosshunter.cities.v1"


def test_city_refresh_and_old_cache_preserve_national_entry(tmp_path):
	bundled = load_city_snapshot(cache_path=tmp_path / "missing.json")
	without_national = [city for city in bundled["cities"] if city["name"] != "全国"]
	assert len(without_national) >= 300

	legacy_cache = tmp_path / "legacy.cache.json"
	legacy_cache.write_text(
		json.dumps({**bundled, "cities": without_national}, ensure_ascii=False),
		encoding="utf-8",
	)
	loaded_legacy = load_city_snapshot(cache_path=legacy_cache)
	assert {"name": "全国", "code": "100010000", "first_char": "Q", "hot": True} in loaded_legacy["cities"]

	refreshed_cache = tmp_path / "refreshed.cache.json"
	api_payload = {
		"code": 0,
		"zpData": {
			"cityGroup": [
				{
					"firstChar": "A",
					"cityList": [
						{"name": city["name"], "code": city["code"], "hot": city.get("hot", False)}
						for city in without_national
					],
				}
			]
		},
	}
	response = SimpleNamespace(
		status_code=200,
		headers={"content-type": "application/json"},
		text=json.dumps(api_payload, ensure_ascii=False),
		json=lambda: api_payload,
	)
	refreshed = refresh_city_cache(refreshed_cache, fetcher=lambda *args, **kwargs: response)
	persisted = json.loads(refreshed_cache.read_text(encoding="utf-8"))
	assert sum(1 for city in refreshed["cities"] if city["code"] == "100010000") == 1
	assert sum(1 for city in persisted["cities"] if city["code"] == "100010000") == 1
	assert any(city["name"] == "全国" and city["code"] == "100010000" for city in persisted["cities"])


def test_city_snapshot_rejects_duplicate_names_and_wrong_national_code(tmp_path):
	bundled = load_city_snapshot(cache_path=tmp_path / "missing.json")

	duplicate_name = {**bundled, "cities": [
		*bundled["cities"],
		{"name": "北京", "code": "101999900", "first_char": "B", "hot": False},
	]}
	with pytest.raises(ValueError, match="城市名称重复"):
		validate_city_snapshot(duplicate_name)

	wrong_national = {**bundled, "cities": [
		{**city, "code": "101999900"} if city["name"] == "全国" else city
		for city in bundled["cities"]
	]}
	with pytest.raises(ValueError, match="全国城市编码不正确"):
		validate_city_snapshot(wrong_national)

	national_code_on_other_city = {**bundled, "cities": [
		{**city, "code": "100010000"} if city["name"] == "杭州" else city
		for city in bundled["cities"] if city["name"] != "全国"
	]}
	with pytest.raises(ValueError, match="全国城市编码不正确"):
		validate_city_snapshot(national_code_on_other_city)

	# A cache with a duplicate name is rejected as a whole, so loading falls
	# back to the bundled snapshot instead of shadowing 北京's real code.
	cache_path = tmp_path / "cities.cache.json"
	cache_path.write_text(json.dumps(duplicate_name, ensure_ascii=False), encoding="utf-8")
	loaded = load_city_snapshot(cache_path=cache_path)
	assert loaded["source"] == "bundled"
	assert {city["name"]: city["code"] for city in loaded["cities"]}["北京"] == "101010100"


def test_export_scopes_use_exact_database_sets(tmp_path):
	db = get_db(tmp_path / "export.db")
	try:
		for index in range(8):
			job = _job(f"range-{index}", city="北京" if index < 4 else "上海")
			job["title"] = "Python 后端" if index in {0, 1, 2} else "Java 后端"
			insert_job(db, job)
			if index in {0, 1, 2}:
				update_job_status(db, job["id"], "ready")

		all_content, _, _ = export_jobs(db, format="csv", scope="all")
		filtered_content, _, _ = export_jobs(
			db,
			format="csv",
			scope="filtered",
			filters={"q": "Python", "city": "北京", "status": "ready"},
		)
		selected_content, _, _ = export_jobs(
			db,
			format="csv",
			scope="selected",
			job_ids=["range-1", "range-7"],
		)
	finally:
		db.close()

	assert _csv_ids(all_content) == {f"range-{index}" for index in range(8)}
	assert _csv_ids(filtered_content) == {"range-0", "range-1", "range-2"}
	assert _csv_ids(selected_content) == {"range-1", "range-7"}


def test_filtered_export_supports_multi_platform_salaries_and_safe_city_filters(tmp_path):
	db = get_db(tmp_path / "salary-city-export.db")
	try:
		samples = [
			("boss-k", "boss", "12-18K", "北京·朝阳区"),
			("zhilian-yuan", "zhilian", "8000-15000元", "北京·海淀区"),
			("job51-qian-wan", "51job", "8千-1.2万", "上海·浦东新区"),
			("job51-annual", "51job", "24-30万/年", "上海"),
			("yupao-wan", "yupao", "1.5-2万/月", "深圳"),
			("daily-k", "boss", "1.5k/天", "北京"),
			("daily-yuan", "zhilian", "200-300元/天", "北京"),
			("too-low", "zhilian", "5000-7000元", "北京"),
		]
		for job_id, platform, salary, city in samples:
			job = _job(job_id, city=city)
			job.update({"source_platform": platform, "salary": salary})
			insert_job(db, job)

		salary_content, _, _ = export_jobs(
			db,
			format="csv",
			scope="filtered",
			filters={"salary_min": 10, "salary_max": 18},
		)
		separator_city_content, _, _ = export_jobs(
			db,
			format="csv",
			scope="filtered",
			filters={"city": ["·"]},
		)
		wildcard_city_content, _, _ = export_jobs(
			db,
			format="csv",
			scope="filtered",
			filters={"city": ["%"]},
		)
	finally:
		db.close()

	assert _csv_ids(salary_content) == {"boss-k", "zhilian-yuan", "job51-qian-wan", "yupao-wan"}
	assert _csv_ids(separator_city_content) == set()
	assert _csv_ids(wildcard_city_content) == set()


@pytest.mark.parametrize("format", ["csv", "xlsx"])
@pytest.mark.parametrize("filter_key", ["q", "query"])
@pytest.mark.parametrize("keyword,decoy", [
	("100%", "1000"),
	("data_engineer", "dataXengineer"),
	(r"path\%_", r"path\XY"),
])
def test_filtered_export_treats_keyword_as_literal(tmp_path, format, filter_key, keyword, decoy):
	db = get_db(tmp_path / "literal-export.db")
	try:
		insert_job(db, {**_job("match"), "title": f"prefix {keyword} suffix"})
		insert_job(db, {**_job("decoy"), "title": f"prefix {decoy} suffix"})
		content, _, _ = export_jobs(
			db, format=format, scope="filtered", filters={filter_key: keyword},
		)
	finally:
		db.close()

	if format == "csv":
		assert _csv_ids(content) == {"match"}
	else:
		workbook = load_workbook(io.BytesIO(content), read_only=True)
		try:
			rows = list(workbook.active.values)
			id_column = rows[0].index("岗位 ID")
			assert {row[id_column] for row in rows[1:]} == {"match"}
		finally:
			workbook.close()


def test_export_supports_51job_source_filter_and_label(tmp_path):
	db = get_db(tmp_path / "job51-export.db")
	try:
		job = _job("51job:sh-1", city="上海")
		job.update({
			"source_platform": "51job",
			"source_job_id": "sh-1",
			"source_city_code": "020000",
		})
		insert_job(db, job)
		content, _, _ = export_jobs(
			db,
			format="csv",
			scope="filtered",
			filters={"source_platform": "51job"},
		)
	finally:
		db.close()

	text = content.decode("utf-8-sig")
	assert "前程无忧" in text
	assert "020000" in text


def test_export_supports_liepin_source_filter_and_label(tmp_path):
	db = get_db(tmp_path / "liepin-export.db")
	try:
		job = _job("liepin:bj-1", city="北京")
		job.update({
			"source_platform": "liepin",
			"source_job_id": "bj-1",
			"source_city_code": "010",
		})
		insert_job(db, job)
		content, _, _ = export_jobs(
			db,
			format="csv",
			scope="filtered",
			filters={"source_platform": "liepin"},
		)
	finally:
		db.close()

	text = content.decode("utf-8-sig")
	assert "猎聘" in text
	assert "010" in text


def test_export_supports_multi_select_filters(tmp_path):
	db = get_db(tmp_path / "multi-filter-export.db")
	try:
		for job_id, platform, recruitment_type, education in (
			("boss-job", "boss", "experienced", "本科"),
			("zhilian-job", "zhilian", "campus", "硕士"),
			("other-job", "liepin", "experienced", "大专"),
		):
			job = _job(job_id)
			job.update({"source_platform": platform, "recruitment_type": recruitment_type, "education": education})
			insert_job(db, job)
		content, _, _ = export_jobs(
			db,
			format="csv",
			scope="filtered",
			filters={
				"source_platform": ["boss", "zhilian"],
				"recruitment_type": ["experienced", "campus"],
				"education": ["本科", "硕士"],
			},
		)
	finally:
		db.close()

	text = content.decode("utf-8-sig")
	assert "boss-job" in text
	assert "zhilian-job" in text
	assert "other-job" not in text


def test_selected_export_rejects_missing_ids(tmp_path):
	db = get_db(tmp_path / "missing.db")
	try:
		insert_job(db, _job("existing"))
		with pytest.raises(InvalidJobSelectionError) as error:
			export_jobs(db, format="csv", scope="selected", job_ids=["existing", "missing"])
	finally:
		db.close()

	assert error.value.invalid_ids == ["missing"]


def test_csv_has_bom_formula_protection_and_city_code():
	job = _job("csv-1", company="=2+2")
	job["salary"] = "-1"
	content = build_csv([job])

	assert content.startswith(b"\xef\xbb\xbf")
	text = content.decode("utf-8-sig")
	assert "'=2+2" in text
	assert "'-1" in text
	assert "101010100" in text


def test_xlsx_keeps_formula_like_values_as_text():
	job = _job("xlsx-formula", company="=2+2")
	job["jd"] = "+cmd|' /C calc'!A0"
	job["salary"] = "-1"
	workbook = load_workbook(io.BytesIO(build_xlsx([job])), read_only=False)
	try:
		sheet = workbook.active
		columns = {cell.value: cell.column for cell in sheet[1]}
		for column, value in (("公司", "=2+2"), ("JD", "+cmd|' /C calc'!A0"), ("薪资", "-1")):
			cell = sheet.cell(2, columns[column])
			assert cell.value == value
			assert cell.data_type == "s"
	finally:
		workbook.close()


def test_xlsx_contains_clickable_job_url():
	job = _job("xlsx-1", city="上海")
	workbook = load_workbook(io.BytesIO(build_xlsx([job])), read_only=False)
	try:
		sheet = workbook.active
		url_column = next(cell.column for cell in sheet[1] if cell.value == "岗位链接")
		url_cell = sheet.cell(2, url_column)
		assert url_cell.value == "https://example.com/jobs/xlsx-1"
		assert url_cell.hyperlink.target == "https://example.com/jobs/xlsx-1"
	finally:
		workbook.close()


@pytest.mark.parametrize("dangerous", ["\tfoo", "\rfoo", "  =1+1", "\t=1+1", "\r+cmd"])
def test_csv_and_xlsx_protect_tab_cr_and_leading_space_formula_prefixes(dangerous):
	job = _job("formula-edge", company=dangerous)
	csv_text = build_csv([job]).decode("utf-8-sig")
	assert f"'{dangerous}" in csv_text

	workbook = load_workbook(io.BytesIO(build_xlsx([job])), read_only=False)
	try:
		sheet = workbook.active
		columns = {cell.value: cell.column for cell in sheet[1]}
		cell = sheet.cell(2, columns["公司"])
		assert cell.data_type == "s"
	finally:
		workbook.close()


def test_export_education_filter_treats_like_wildcards_literally(tmp_path):
	db = get_db(tmp_path / "education-like.db")
	try:
		for job_id, education in (
			("plain", "本科"),
			("percent", "100%本科"),
			("underscore", "本科_硕士"),
			("other", "大专"),
		):
			job = _job(job_id)
			job["education"] = education
			insert_job(db, job)

		def exported_ids(value):
			content, _, _ = export_jobs(
				db, format="csv", scope="filtered", filters={"education": [value]}
			)
			return _csv_ids(content)

		assert exported_ids("%") == {"percent"}
		assert exported_ids("_") == {"underscore"}
		assert exported_ids("本科") == {"plain", "percent", "underscore"}
	finally:
		db.close()


@pytest.mark.parametrize("filter_key", ["min_score", "salary_min", "salary_max"])
def test_filtered_export_rejects_huge_integer_numeric_filters(tmp_path, filter_key):
	db = get_db(tmp_path / "huge-filter-export.db")
	try:
		with pytest.raises(ValueError):
            export_jobs(db,format="csv",scope="filtered",filters={filter_key:10**400})
      finally:
        db.close()

    def test_filtered_export_rejects_unknown_filter_keys(tmp_path):
        db = get_db(tmp_path / "unknown-filter.db")
        try:
          insert_job(db, _job("only-job"))
          # A misspelled key must not silently widen a filtered export to the
          # whole pool (HR names, greetings, resume paths included).
          with pytest.raises(ValueError, match="不支持的筛选条件"):
            export_jobs(db, format="csv", scope="filtered", filters={"statsu": "ready"})
          with pytest.raises(ValueError, match="不支持的筛选条件"):
            export_jobs(
              db,
              format="csv",
              scope="filtered",
              filters={"city": "北京", "bogus": 1},
            )
          # Every key the dashboard sends stays accepted.
          content, _, _ = export_jobs(
            db,
            format="csv",
            scope="filtered",
            filters={
              "q": "",
              "min_score": "",
              "salary_min": "",
              "salary_max": "",
              "status": [],
              "created_within": "",
              "hr_active_within": "",
              "source_platform": [],
              "city": [],
              "education": [],
              "recruitment_type": [],
            },
          )
        finally:
              db.close()

	    assert _csv_ids(content) == {"only-job"}
