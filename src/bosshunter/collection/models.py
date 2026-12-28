"""Data contracts shared by all job collection platforms."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
from typing import Any, Literal

from bosshunter.collection.text import clean_job_description


PlatformId = Literal["boss", "zhilian", "51job", "liepin", "yupao"]


# Negated experience-year requirements, e.g. 不要求3年经验 / 无需5年以上工作经验 /
# 3年经验不做要求. The years are explicitly not required, so they must not
# count as an experienced-hire signal.
_NEGATED_EXPERIENCE_YEARS_RE = re.compile(
    r"(?:不强制要求|不要求|未要求|没有要求|无需|不需要|不需)\s*(?:有|具备)?\s*"
    r"\d+\s*(?:[-–~至]\s*\d+\s*)?年(?:以上|及以上)?(?:工作)?经验"
    r"|\d+\s*(?:[-–~至]\s*\d+\s*)?年(?:以上|及以上)?(?:工作)?经验"
    r"\s*(?:不做要求|不作要求|非硬性要求|不是硬性要求|不强制)"
)
# Negated recruitment markers, e.g. 谢绝应届生 / 不接受毕业生 / 应届生勿投 / 非校招.
# Shared with the BOSS detail-page JS in platforms/boss.py so the two
# classifiers cannot drift; keep it valid in both Python and JS RegExp.
NEGATED_RECRUITMENT_MARKER_PATTERN = (
    r"(?<!不)(?:谢绝|拒绝|不接受|不招收|不招|不收|不面向|不考虑|不欢迎|暂不招|暂不接受|非|无)"
    r"\s*(?:任何|各类|一切)?\s*"
    r"(?:校园招聘|校招|应届毕业生|应届生|应届|毕业生|管培生|社会招聘|社招)"
    r"|(?:校园招聘|校招|应届毕业生|应届生|应届|毕业生|管培生|社会招聘|社招)"
    r"\s*(?:勿投递|勿投|勿扰|请勿投递|请勿投|不要投递|不要投|不予考虑|谢绝投递|谢绝)"
)
_NEGATED_RECRUITMENT_MARKER_RE = re.compile(NEGATED_RECRUITMENT_MARKER_PATTERN)


def classify_recruitment_type(title: str = "", experience: str = "", jd: str = "") -> str:
    """Classify explicit campus/social recruitment signals conservatively."""
    text = " ".join(str(value or "") for value in (title, experience, jd))
    # Drop negated markers first: 谢绝应届生，需3年经验 is not a campus job.
    text = _NEGATED_RECRUITMENT_MARKER_RE.sub("", text)
    if any(marker in text for marker in ("校招", "校园招聘", "应届", "毕业生", "管培生")):
        return "campus"
    if any(marker in text for marker in ("社招", "社会招聘")):
        return "experienced"
    # Drop negated year requirements first: 不要求3年经验 is not an
    # experienced-hire signal, but a separate positive requirement still is.
    text = _NEGATED_EXPERIENCE_YEARS_RE.sub("", text)
    if re.search(r"\d+\s*(?:[-–~至]\s*\d+\s*)?年(?:以上|及以上)?(?:工作)?经验", text):
        return "experienced"
    if re.fullmatch(r"\s*\d+\s*(?:[-–~至]\s*\d+\s*)?年(?:以上|及以上)?\s*", str(experience or "")):
        return "experienced"
    return "unknown"


@dataclass(frozen=True)
class PlatformCollectionRequest:
    platform: PlatformId
    keywords: list[str]
    cities: list[str]
    city_codes: dict[str, str]
    max_pages: int = 3
    sort: str = "default"
    filters: dict[str, Any] = field(default_factory=dict)
    city_yield_policy: dict[str, Any] | None = None
    keyword_start: dict[str, int] = field(default_factory=dict)


@dataclass
class JobCandidate:
    """A platform-neutral job candidate emitted by a collector."""

    platform: PlatformId
    source_job_id: str
    title: str
    company: str
    salary: str = ""
    city: str = ""
    city_code: str = ""
    experience: str = ""
    education: str = ""
    recruitment_type: str = "unknown"
    jd: str = ""
    hr_name: str = ""
    hr_title: str = ""
    hr_active: str = ""
    company_size: str = ""
    company_industry: str = ""
    url: str = ""
    source_keyword: str = ""
    employment_source: str = ""

    @property
    def storage_id(self) -> str:
        if self.platform != "boss":
            return f"{self.platform}:{self.source_job_id}"
        return self.source_job_id

    def as_job_record(self) -> dict[str, Any]:
        return {
            "id": self.storage_id,
            "title": self.title,
            "company": self.company,
            "salary": self.salary,
            "city": self.city,
            "source_city_code": self.city_code,
            "experience": self.experience,
            "education": self.education,
            "recruitment_type": (
                self.recruitment_type
                if self.recruitment_type in {"campus", "experienced"}
                else classify_recruitment_type(self.title, self.experience, self.jd)
            ),
            "jd": clean_job_description(self.jd),
            "hr_name": self.hr_name,
            "hr_title": self.hr_title,
            "hr_active": self.hr_active,
            "company_size": self.company_size,
            "company_industry": self.company_industry,
            "url": self.url,
            "source_platform": self.platform,
            "source_job_id": self.source_job_id,
            "source_keyword": self.source_keyword,
            "employment_source": self.employment_source,
        }


@dataclass
class CollectionProgress:
    run_id: str
    platform: PlatformId
    platform_index: int
    platform_total: int
    phase: str
    target: int | None
    seen: int = 0
    new: int = 0
    duplicate: int = 0
    filtered: int = 0
    parse_failed: int = 0
    save_failed: int = 0
    keyword: str = ""
    city: str = ""
    page: int = 0
    max_pages: int = 0
    reason_code: str = ""
    message: str = ""

    city_elapsed_ms: int = 0
    next_check_ms: int = 0
    last_window_new: int | None = None
    city_new_total: int = 0
    city_results: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def percent(self) -> int | None:
        if self.target is None or self.target <= 0:
            return None
        return min(100, int(self.new * 100 / self.target))


@dataclass
class PlatformCollectionResult:
    platform: PlatformId
    status: str
    reason_code: str = ""
    message: str = ""
    new_job_ids: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    error: str = ""
    city_results: dict[str, Any] = field(default_factory=dict)
