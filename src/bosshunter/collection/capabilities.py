"""Server-side capability boundaries for platform-specific workflows."""

PLATFORM_CAPABILITIES: dict[str, frozenset[str]] = {
    "boss": frozenset({"collect", "score", "greet", "deliver", "monitor"}),
    # New platforms start read-only. Delivery and monitoring stay locked until
    # an authorized real-account acceptance test has verified the live DOM and
    # the maintainer explicitly enables those capabilities in a later change.
    "zhilian": frozenset({"collect", "score", "greet"}),
    "51job": frozenset({"collect", "score", "greet"}),
    "yupao": frozenset({"collect", "score", "greet"}),
    "liepin": frozenset({"collect", "score", "greet"}),
    "shixiseng": frozenset({"collect", "score"}),
}


def platform_supports(platform: str, capability: str) -> bool:
    return capability in PLATFORM_CAPABILITIES.get(str(platform), frozenset())


PLATFORM_LABELS = {
    "boss": "BOSS 直聘", "zhilian": "智联招聘", "51job": "前程无忧",
    "liepin": "猎聘", "yupao": "鱼泡直聘", "shixiseng": "实习僧",
}
