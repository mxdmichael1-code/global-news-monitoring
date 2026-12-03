import assert from "node:assert/strict";
import test from "node:test";

import {
  buildDiscoveryTopic,
  ReviewAgent,
  SourceQualityAgent,
} from "../lib/countrySearchAgents";
import type { SearchCandidateDocument } from "../lib/dashboardApi";

function target(countryName: string, mode: "full" | "standard" | "lightweight" = "standard") {
  return {
    countryId: countryName.toLowerCase().replace(/\s+/g, "-"),
    countryName,
    config: {
      enabled: true,
      mode,
      frequency: "every-12-hours",
      scope: "national" as const,
      regionIds: ["national"],
      customScopes: [],
      runPolicy: "recurring" as const,
      inDefaultMapping: true,
    },
  };
}

function review(countryName: string, candidates: SearchCandidateDocument[]) {
  return ReviewAgent.decide(
    target(countryName),
    SourceQualityAgent.assess(countryName, candidates),
  );
}

test("official authority cannot override a mismatched country", () => {
  const decision = review("Curaçao", [{
    id: "morocco",
    title: "Morocco launches private-sector investment program",
    url: "https://example.gov.cn/news/2026/morocco-investment",
  }]);

  assert.equal(decision.action, "monitor");
  assert.match(decision.reason, /another country/);
});

test("official but geographically ambiguous results do not trigger deep search", () => {
  const decision = review("Anguilla", [{
    id: "hkma",
    title: "香港金融管理局 - 新闻稿",
    url: "https://www.hkma.gov.hk/chi/news-and-media/press-releases/2026/08/",
  }]);

  assert.equal(decision.action, "monitor");
  assert.match(decision.reason, /country-specific evidence/);
});

test("country-domain and material-event evidence can authorize a follow-up", () => {
  const decision = review("Trinidad and Tobago", [{
    id: "bond",
    title: "Media Release: USD 1.0 Billion Sovereign Bond Successfully Issued",
    url: "https://www.finance.gov.tt/news/2026/08/sovereign-bond",
    publishedDate: new Date().toISOString(),
  }]);

  assert.equal(decision.action, "deepen");
  assert.match(decision.followUpQuery || "", /Trinidad and Tobago/);
});

test("generic official pages remain baseline monitoring", () => {
  const decision = review("Cayman Islands", [{
    id: "homepage",
    title: "Government",
    url: "https://www.gov.ky/",
  }]);

  assert.equal(decision.action, "monitor");
  assert.match(decision.reason, /not a concrete business or policy event/);
});

test("stale material events do not trigger a new deep search", () => {
  const decision = review("Canada", [{
    id: "stale",
    title: "Canada factory investment announced",
    url: "https://www.canada.ca/news/factory-investment",
    publishedDate: "2021-03-01",
  }]);

  assert.equal(decision.action, "monitor");
  assert.match(decision.reason, /stale/);
});

test("human direction is bounded and included in the discovery brief", () => {
  const topic = buildDiscoveryTopic(
    "Prioritize official regulators and material investment announcements.",
  );

  assert.match(topic, /Operator direction for this wave/);
  assert.match(topic, /official regulators/);
  assert.ok(topic.length <= 300);
});
