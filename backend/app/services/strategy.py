"""Pure retrieval-routing policy shared by qualification and persistence.

根据 robots、公开可访问性、可提取性与 API 可用性选择唯一路径。
"""

from dataclasses import dataclass

from app.schemas import AccessStatus, RetrievalMethod, RobotsStatus, SourceStatus


@dataclass(frozen=True)
class StrategyDecision:
    """Retrieval method plus persisted source status and audit reason."""

    method: RetrievalMethod
    status: SourceStatus
    reason: str


def decide_retrieval_strategy(
    robots_status: RobotsStatus,
    access_status: AccessStatus,
    content_extraction_possible: bool,
    search_usable: bool,
) -> StrategyDecision:
    """Choose crawler, search API, or inactive using fail-closed rules.

    只有同时通过所有直接访问检查才允许爬虫；否则降级到 API 或停用。
    """

    # A missing robots.txt communicates no crawl rules. Unknown/error states are
    # deliberately not treated the same way and can never select the crawler.
    robots_permit_public_retrieval = robots_status in {
        RobotsStatus.allowed,
        RobotsStatus.not_found,
    }

    if (
        robots_permit_public_retrieval
        and access_status == AccessStatus.public
        and content_extraction_possible
    ):
        suffix = (
            "robots.txt permits retrieval"
            if robots_status == RobotsStatus.allowed
            else "robots.txt is not published and no crawl rule was found"
        )
        return StrategyDecision(
            method=RetrievalMethod.crawler,
            status=SourceStatus.verified,
            reason="Public content is extractable and %s" % suffix,
        )

    if search_usable:
        blockers = []
        if robots_status == RobotsStatus.blocked:
            blockers.append("robots.txt blocks the source path")
        elif robots_status == RobotsStatus.unknown:
            blockers.append("robots.txt could not be verified")
        if access_status == AccessStatus.restricted:
            blockers.append("direct access is restricted")
        elif access_status == AccessStatus.unavailable:
            blockers.append("direct access is unavailable")
        elif not content_extraction_possible:
            blockers.append("bounded public content extraction was not possible")
        return StrategyDecision(
            method=RetrievalMethod.search_api,
            status=SourceStatus.verified,
            reason=("; ".join(blockers) or "Search API is the usable discovery path"),
        )

    return StrategyDecision(
        method=RetrievalMethod.inactive,
        status=SourceStatus.inactive,
        reason="No compliant public retrieval path or usable search API result is available",
    )
