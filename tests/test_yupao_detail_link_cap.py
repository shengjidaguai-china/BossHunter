"""One Yupao search must not open an unbounded number of detail pages."""

import json
from threading import Event
from unittest.mock import patch

from bosshunter.collection.base import CollectorHooks
from bosshunter.collection.models import PlatformCollectionRequest
from bosshunter.collection.platforms.yupao import (
    MAX_DETAIL_LINKS_PER_SEARCH,
    YupaoCollector,
    job_id,
)

CONFIG = {
    "profile": {"allow_internship": True, "filter_unparsed_salary": False},
    "throttle": {"day_off_probability": 0, "send_windows": ["00:00-23:59"]},
}


class Pages:
    def __init__(self, link_count):
        self.opened = []
        self.links = [
            f"https://www.yupao.com/zhaogong/{1000 + i}/x.html"
            for i in range(link_count)
        ]

    def new_tab(self, url, background):
        return "tab"

    def navigate(self, tab, url):
        self.opened.append(url)
        return True

    def wait_for_load(self, tab, timeout):
        return True

    def evaluate(self, tab, script):
        url = self.opened[-1]
        if job_id(url):
            return json.dumps({
                "url": url, "title": "职位招聘", "heading": "职位", "company": "",
                "body": (
                    "职位\n1万/月\n职位详情\n做事\n职位总结\n公司名称：\n示例公司\n"
                    "法定代表人：\n某\n工作地址\n上海市浦东新区\n搜索\n"
                ),
            })
        return json.dumps({"url": url, "title": "搜索", "body": "搜索职位", "links": self.links})

    def close_tab(self, tab):
        pass


def _run(link_count):
    pages = Pages(link_count)
    saved = []
    hooks = CollectorHooks(
        Event(), lambda _: True, lambda job: saved.append(job) is None,
        lambda message: None, lambda **kwargs: None,
    )
    request = PlatformCollectionRequest("yupao", ["kw"], ["上海"], {"上海": "25"}, max_pages=1)
    with patch(
        "bosshunter.collection.platforms.yupao.SendWindowChecker.is_active",
        return_value=True,
    ):
        result = YupaoCollector(CONFIG, session=pages, delay=0).collect(request, hooks)
    return result, pages, saved


def test_oversized_listing_is_capped():
    result, pages, saved = _run(MAX_DETAIL_LINKS_PER_SEARCH + 200)
    assert result.status == "completed"
    assert len(pages.opened) - 1 == MAX_DETAIL_LINKS_PER_SEARCH
    assert len(saved) == MAX_DETAIL_LINKS_PER_SEARCH


def test_normal_listing_is_unchanged():
    result, pages, saved = _run(3)
    assert result.status == "completed"
    assert len(pages.opened) - 1 == 3
    assert len(saved) == 3
