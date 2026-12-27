import tempfile
from pathlib import Path

from bosshunter.collection.base import CollectorHooks
from bosshunter.collection.models import JobCandidate, PlatformCollectionResult
from bosshunter.collection.orchestrator import CollectionOrchestrator
from bosshunter.collection.registry import CollectorRegistry
from bosshunter.db import (
    get_db,
    get_jobs_ready_to_send,
    insert_job,
    update_job_greeting,
    update_job_status,
)


def _job(job_id, platform, *, company="示例科技有限公司", title="Python 工程师", city="成都"):
    return {
        "id": job_id,
        "title": title,
        "company": company,
        "city": city,
        "source_platform": platform,
        "source_job_id": job_id,
        "url": f"https://example.test/{platform}/{job_id}",
    }


def _ready(db, job_id):
    update_job_status(db, job_id, "ready")
    update_job_greeting(db, job_id, "您好，我对这个岗位很感兴趣。")


def test_ready_to_send_excludes_cross_platform_duplicate_of_delivered_job():
    with tempfile.TemporaryDirectory() as tmp:
        db = get_db(Path(tmp) / "jobs.db")
        try:
            # Already delivered on Zhilian (manual send recorded as 'sent').
            insert_job(db, _job("zhilian:1", "zhilian", company="ＡＢＣ 科技有限公司", title="Python工程师"))
            update_job_status(db, "zhilian:1", "sent")
            # Same company/title/city on BOSS, differing only in width/case/spacing.
            insert_job(db, _job("boss-1", "boss", company="abc科技有限公司", title="python 工程师"))
            _ready(db, "boss-1")
            # Same company/title but a different city is a distinct posting.
            insert_job(db, _job("boss-2", "boss", company="abc科技有限公司", title="python 工程师", city="重庆"))
            _ready(db, "boss-2")
            # Not yet delivered on the other platform: must not block sending.
            insert_job(db, _job("liepin:1", "liepin", company="另一家公司", title="Java 工程师"))
            update_job_status(db, "liepin:1", "scored")
            insert_job(db, _job("boss-3", "boss", company="另一家公司", title="Java工程师"))
            _ready(db, "boss-3")

            ids = [job["id"] for job in get_jobs_ready_to_send(db)]
        finally:
            db.close()

    assert "boss-1" not in ids
    assert "boss-2" in ids
    assert "boss-3" in ids


class _FakeCollector:
    platform = "zhilian"

    def __init__(self, candidates):
        self.candidates = candidates

    def collect(self, _request, hooks: CollectorHooks):
        for candidate in self.candidates:
            if hooks.on_list_candidate(candidate):
                hooks.on_candidate(candidate)
        return PlatformCollectionResult(self.platform, "completed", "search_exhausted", "无更多结果")


def _candidate(source_id, *, city="成都"):
    return JobCandidate(
        platform="zhilian",
        source_job_id=source_id,
        title="Python工程师",
        company="示例科技有限公司",
        city=city,
        city_code="801",
        jd="负责岗位相关工作",
        url=f"https://example.test/zhilian/{source_id}",
    )


def test_collection_counts_cross_platform_delivered_duplicate_without_inserting():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "jobs.db"
        db = get_db(db_path)
        try:
            insert_job(db, _job("boss-1", "boss"))
            update_job_status(db, "boss-1", "sent")
        finally:
            db.close()

        registry = CollectorRegistry(
            {"zhilian": lambda: _FakeCollector([_candidate("dup"), _candidate("other-city", city="重庆")])}
        )
        options = {
            "platform_order": ["zhilian"],
            "auto_score": False,
            "platforms": {
                "zhilian": {
                    "keywords": ["Python"],
                    "cities": ["成都"],
                    "city_codes": {"成都": "801"},
                    "max_pages": 1,
                    "sort": "default",
                }
            },
        }
        result = CollectionOrchestrator({}, db_path=db_path, registry=registry).run(options)

        db = get_db(db_path)
        try:
            ids = [row["id"] for row in db.execute("SELECT id FROM jobs ORDER BY id").fetchall()]
        finally:
            db.close()

    assert result["platforms"]["zhilian"]["duplicate"] == 1
    assert result["platforms"]["zhilian"]["new"] == 1
    assert ids == ["boss-1", "zhilian:other-city"]
