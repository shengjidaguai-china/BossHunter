import pytest

from bosshunter.db import get_db, insert_job
from bosshunter.job_export import export_jobs


def _job(job_id: str) -> dict:
	return {
		"id": job_id,
		"title": "Engineer",
		"company": "Example",
		"salary": "10-20K",
		"city": "北京",
		"experience": "1-3 years",
		"jd": "Build product features",
		"hr_name": "HR",
		"hr_title": "Recruiter",
		"hr_active": "active",
		"company_size": "100-499",
		"company_industry": "Software",
		"url": f"https://example.com/jobs/{job_id}",
	}


@pytest.mark.parametrize(
	"filters",
	[
		{"salary_min": float("nan")},
		{"salary_max": float("nan")},
		{"salary_min": float("inf")},
		{"salary_max": float("-inf")},
		{"salary_min": "nan"},
		{"salary_min": -1},
		{"salary_max": -1},
		{"salary_min": True},
		{"min_score": True},
		{"min_score": float("nan")},
	],
)
def test_filtered_export_rejects_non_finite_or_negative_numeric_filters(tmp_path, filters):
	# The job-list endpoint rejects NaN/Infinity/negative bounds; the export
	# endpoint takes filters from a JSON body (which accepts NaN/Infinity
	# literals), so a NaN salary bound used to silently match every job.
	db = get_db(tmp_path / "numeric-filter-export.db")
	insert_job(db, _job("job-1"))

	with pytest.raises(ValueError):
		export_jobs(db, format="csv", scope="filtered", filters=filters)
