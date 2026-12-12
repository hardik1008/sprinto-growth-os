"""Source categories and reliability weights (docs/07-scoring-rubrics.md §5)."""

from __future__ import annotations

from decimal import Decimal
from urllib.parse import urlsplit

import tldextract

_extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)

RELIABILITY: dict[str, Decimal] = {
    "official_page": Decimal("1.00"),
    "official_announcement": Decimal("1.00"),
    "official_careers": Decimal("0.95"),
    "regulatory_filing": Decimal("0.95"),
    "reputable_publication": Decimal("0.85"),
    "company_database": Decimal("0.75"),
    "unverified_web": Decimal("0.30"),
    "search_snippet": Decimal("0.30"),
    "inference": Decimal("0.25"),
}

CATEGORY_LABELS = {
    "official_page": "Official company page",
    "official_announcement": "Official announcement",
    "official_careers": "Official careers page",
    "regulatory_filing": "Regulatory or funding filing",
    "reputable_publication": "Reputable publication",
    "company_database": "Company database",
    "unverified_web": "Unverified web page",
    "search_snippet": "Search snippet",
}

# Editable in code review; a Settings UI for this list is planned (docs/09).
REPUTABLE_PUBLICATIONS = {
    "reuters.com", "bloomberg.com", "ft.com", "wsj.com", "techcrunch.com", "forbes.com", "cnbc.com",
    "theverge.com", "venturebeat.com", "businessinsider.com", "axios.com", "fortune.com", "sifted.eu",
    "economictimes.com", "indiatimes.com", "livemint.com", "business-standard.com", "thehindubusinessline.com",
    "moneycontrol.com", "inc42.com", "yourstory.com", "entrackr.com", "vccircle.com", "the-ken.com",
    "thehindu.com", "financialexpress.com", "businesstoday.in", "prnewswire.com", "businesswire.com",
    "globenewswire.com",
}
COMPANY_DATABASES = {
    "crunchbase.com", "tracxn.com", "linkedin.com", "g2.com", "capterra.com", "glassdoor.com", "glassdoor.co.in",
    "ambitionbox.com", "zoominfo.com", "owler.com", "pitchbook.com", "wellfound.com", "builtin.com", "cbinsights.com",
    "dealroom.co", "getlatka.com", "craft.co", "privatecircle.co", "venture-intelligence.com",
}
FILINGS = {"sec.gov", "mca.gov.in", "find-and-update.company-information.service.gov.uk", "opencorporates.com"}
ATS_HOSTS = {
    "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "smartrecruiters.com", "recruitee.com",
    "keka.com", "darwinbox.in", "zohorecruit.com", "zohorecruit.in", "bamboohr.com", "breezy.hr", "teamtailor.com",
    "freshteam.com", "jobvite.com", "workdayjobs.com", "myworkdayjobs.com",
}
CAREERS_WORDS = ("career", "jobs", "join-us", "joinus", "work-with-us", "hiring", "open-positions", "openings")
ANNOUNCE_WORDS = ("press", "news", "blog", "announcement", "newsroom", "media")


def registrable(url_or_host: str) -> str:
    host = urlsplit(url_or_host).hostname if "://" in url_or_host else url_or_host
    ext = _extract(host or "")
    return ext.top_domain_under_public_suffix if hasattr(ext, "top_domain_under_public_suffix") else ext.registered_domain


def classify(url: str, company_domain: str, *, linked_from_official: bool = False) -> str:
    """Category for a *fetched* page. Search-only results use `search_snippet`."""
    reg = registrable(url).lower()
    path = urlsplit(url).path.lower()
    host = (urlsplit(url).hostname or "").lower()
    if reg == company_domain.lower():
        if any(w in path or host.startswith(w) for w in CAREERS_WORDS):
            return "official_careers"
        if any(f"/{w}" in path for w in ANNOUNCE_WORDS):
            return "official_announcement"
        return "official_page"
    if reg in ATS_HOSTS:
        return "official_careers" if linked_from_official else "company_database"
    if reg in FILINGS or host.endswith(".gov") or host.endswith(".gov.in"):
        return "regulatory_filing"
    if reg in REPUTABLE_PUBLICATIONS:
        return "reputable_publication"
    if reg in COMPANY_DATABASES:
        return "company_database"
    return "unverified_web"
