"""Deterministic source and business-topic classification tests."""

from app.services.source_intelligence import (
    infer_business_topics,
    infer_public_source_profile,
)


def test_source_profile_recognizes_government_media_company_and_association():
    assert infer_public_source_profile(
        "Ministry update", "https://www.gov.cy/en/press-release/123"
    ).source_type == "government"
    assert infer_public_source_profile(
        "Reuters", "https://www.reuters.com/world/example"
    ).source_type == "media"
    assert infer_public_source_profile(
        "Example Holdings", "https://example.com/investors/news/earnings"
    ).source_type == "company"
    assert infer_public_source_profile(
        "Battery Association", "https://battery-association.example/news"
    ).source_type == "industry_association"


def test_business_topics_are_stable_and_multi_label_when_supported():
    topics = infer_business_topics(
        "Regulator approves battery factory investment",
        "The policy supports a new supply-chain plant and joint venture.",
    )
    assert topics == [
        "Policy & Regulation",
        "Investment & Deals",
        "Trade & Supply Chain",
    ]


def test_business_topics_have_explicit_general_fallback():
    assert infer_business_topics("Local business bulletin") == [
        "General Business News"
    ]
