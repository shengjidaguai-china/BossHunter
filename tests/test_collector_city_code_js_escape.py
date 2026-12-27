"""City codes spliced into the in-page API fetch JS must be URL-quoted.

The keyword was already quoted, but the 51job ``__AREA__`` and Zhilian
``__CITY_ID__`` placeholders received the raw code from config/session/
snapshot data inside a single-quoted JS string. A code containing a quote
could break out of the string and execute script in the logged-in page.
"""

import json

from bosshunter.collection.platforms.job51 import Job51Browser, Job51Collector
from bosshunter.collection.platforms.zhilian import ZhilianBrowser, ZhilianCollector

EVIL_CODE = "020000';globalThis.__pwned=1;//"


def _capture():
    scripts = []

    def evaluate(target_id, script, timeout=None):
        scripts.append(script)
        return json.dumps({"error": "stub"})

    return scripts, evaluate


def test_51job_fetch_quotes_city_code():
    scripts, evaluate = _capture()
    collector = Job51Collector(browser=Job51Browser(evaluate=evaluate), sleep=lambda _: None)
    collector._fetch_page("host", "kw", EVIL_CODE, 1)
    assert scripts
    assert "jobArea=020000';" not in scripts[0]
    assert "__pwned" not in scripts[0].replace("%27%3BglobalThis.__pwned%3D1%3B%2F%2F", "")


def test_51job_fetch_keeps_legit_city_code():
    scripts, evaluate = _capture()
    collector = Job51Collector(browser=Job51Browser(evaluate=evaluate), sleep=lambda _: None)
    collector._fetch_page("host", "kw", "020000", 1)
    assert "jobArea=020000&pageNum=1" in scripts[0]


def test_zhilian_fetch_quotes_city_code():
    scripts, evaluate = _capture()
    collector = ZhilianCollector(browser=ZhilianBrowser(evaluate=evaluate), sleep=lambda _: None)
    collector._fetch_page("host", "kw", EVIL_CODE, 0)
    assert scripts
    assert "cityId=020000';" not in scripts[0]
    assert "%27" in scripts[0]


def test_zhilian_fetch_keeps_legit_city_code():
    scripts, evaluate = _capture()
    collector = ZhilianCollector(browser=ZhilianBrowser(evaluate=evaluate), sleep=lambda _: None)
    collector._fetch_page("host", "kw", "530", 0)
    assert "cityId=530&start=0" in scripts[0]
