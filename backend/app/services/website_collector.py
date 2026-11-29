"""FE-08: Authorized hospital website data collection service.

Extracts hospital departments, doctors, services, facilities, FAQs, and timings
from authorized public hospital web pages into unverified KnowledgeDocument drafts.
Respects robots.txt, access restrictions, SSRF boundaries, deduplication, and
content validation. Staff approval is strictly required before publishing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
import ipaddress
import re
import socket
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import KnowledgeDocument
from app.schemas import AssistantLanguage
from app.services.knowledge import compute_content_checksum, create_draft_document

USER_AGENT = "VoiceCareBot/1.0 (+https://voicecare.local/bot)"
MAX_HTML_BYTES = 512 * 1024
MIN_SECTION_CHARS = 40
FETCH_TIMEOUT_SECONDS = 10.0

_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "departments": ("department", "cardiology", "orthopedic", "pediatric", "neurology", "opd"),
    "doctors": ("doctor", "physician", "specialist", "consultant", "dr.", "faculty"),
    "timings": ("timing", "hours", "schedule", "visiting", "open", "mon", "sun"),
    "facilities": ("facility", "facilities", "pharmacy", "icu", "ambulance", "parking", "cafeteria", "wheelchair"),
    "services": ("service", "diagnostic", "lab", "radiology", "x-ray", "mri", "emergency", "surgery"),
    "faqs": ("faq", "frequently asked", "question", "policy", "admission", "discharge"),
}


class WebsiteCollectionError(Exception):
    pass


class WebsiteValidationError(WebsiteCollectionError):
    pass


class WebsiteAccessRestrictedError(WebsiteCollectionError):
    pass


class WebsiteFetchError(WebsiteCollectionError):
    pass


@dataclass(frozen=True)
class ExtractedSection:
    category: str
    title: str
    body: str


@dataclass(frozen=True)
class WebsiteImportResult:
    source_url: str
    collected_at: datetime
    created_documents: list[KnowledgeDocument]
    skipped_duplicates: int


def _is_blocked_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_website_url(raw_url: str) -> str:
    """Validates URL scheme and blocks localhost/private-network SSRF targets."""
    cleaned = raw_url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        raise WebsiteValidationError("Provide a valid http:// or https:// hospital website URL.")

    hostname = parsed.hostname.lower()
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith((".local", ".internal")):
        raise WebsiteValidationError("Local or internal hostnames are not permitted.")

    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_blocked_ip(str(ip_literal)):
            raise WebsiteValidationError("Private or loopback IP addresses are not permitted.")
        return cleaned

    try:
        addr_infos = socket.getaddrinfo(hostname, None)
    except OSError:
        # DNS resolution may fail in offline/test environments; allow HTTP client layer to handle
        return cleaned

    for info in addr_infos:
        resolved_ip = info[4][0]
        if _is_blocked_ip(resolved_ip):
            raise WebsiteValidationError("Target hostname resolves to a restricted network address.")

    return cleaned


def _robots_url_for(target_url: str) -> str:
    parsed = urlparse(target_url)
    return f"{parsed.scheme}://{parsed.netloc}/robots.txt"


def check_robots_allowed(target_url: str, client: httpx.Client) -> None:
    """Checks robots.txt and blocks crawling when disallowed or access-restricted."""
    robots_url = _robots_url_for(target_url)
    try:
        resp = client.get(robots_url, headers={"User-Agent": USER_AGENT})
    except httpx.HTTPError:
        return

    if resp.status_code in {401, 403}:
        raise WebsiteAccessRestrictedError("Website restricts automated access via robots.txt.")
    if resp.status_code == 404 or resp.status_code >= 400:
        return

    parser = RobotFileParser()
    parser.parse(resp.text.splitlines())
    if not parser.can_fetch(USER_AGENT, target_url) and not parser.can_fetch("*", target_url):
        raise WebsiteAccessRestrictedError("Target URL is disallowed by the website's robots.txt.")


class _StructuredHtmlExtractor(HTMLParser):
    """Lightweight stdlib HTML extractor grouping text under headings."""

    _IGNORED_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "footer"})
    _HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4"})
    _BLOCK_TAGS = frozenset({"p", "li", "tr", "dd", "dt", "blockquote"})

    def __init__(self) -> None:
        super().__init__()
        self._ignore_depth = 0
        self._in_title = False
        self._current_heading_tag: str | None = None
        self._current_block_tag: str | None = None
        self._buffer: list[str] = []
        self.page_title = ""
        self._active_heading = ""
        self._sections: list[tuple[str, list[str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in self._IGNORED_TAGS:
            self._ignore_depth += 1
            return
        if self._ignore_depth > 0:
            return
        if lower == "title":
            self._in_title = True
            self._buffer = []
        elif lower in self._HEADING_TAGS:
            self._current_heading_tag = lower
            self._buffer = []
        elif lower in self._BLOCK_TAGS:
            self._current_block_tag = lower
            self._buffer = []

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in self._IGNORED_TAGS and self._ignore_depth > 0:
            self._ignore_depth -= 1
            return
        if self._ignore_depth > 0:
            return
        if lower == "title" and self._in_title:
            self.page_title = _clean_whitespace("".join(self._buffer))
            self._in_title = False
            self._buffer = []
        elif lower == self._current_heading_tag:
            heading = _clean_whitespace("".join(self._buffer))
            if heading:
                self._active_heading = heading
                self._sections.append((heading, []))
            self._current_heading_tag = None
            self._buffer = []
        elif lower == self._current_block_tag:
            text = _clean_whitespace("".join(self._buffer))
            if text:
                if not self._sections:
                    self._sections.append((self._active_heading or self.page_title or "Hospital Information", []))
                self._sections[-1][1].append(text)
            self._current_block_tag = None
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._ignore_depth > 0:
            return
        if self._in_title or self._current_heading_tag or self._current_block_tag:
            self._buffer.append(data)

    def sections(self) -> list[tuple[str, str]]:
        result: list[tuple[str, str]] = []
        for heading, blocks in self._sections:
            combined = "\n".join(dict.fromkeys(blocks))
            if len(combined) >= MIN_SECTION_CHARS:
                result.append((heading, combined))
        return result


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def classify_section_category(title: str, body: str) -> str:
    haystack = f"{title} {body}".lower()
    for category, keywords in _CATEGORY_KEYWORDS.items():
        if any(kw in haystack for kw in keywords):
            return category
    return "general"


def extract_sections_from_html(html: str) -> list[ExtractedSection]:
    parser = _StructuredHtmlExtractor()
    parser.feed(html)
    parser.close()
    extracted: list[ExtractedSection] = []
    for title, body in parser.sections():
        category = classify_section_category(title, body)
        extracted.append(ExtractedSection(category=category, title=title[:200], body=body))
    return extracted


def _format_source_label(source_url: str) -> str:
    parsed = urlparse(source_url)
    label = f"Website: {parsed.netloc}{parsed.path}".rstrip("/")
    return label[:120]


def _format_draft_raw_text(
    *,
    source_url: str,
    collected_at: datetime,
    section: ExtractedSection,
) -> str:
    return (
        f"Source URL: {source_url}\n"
        f"Collected At (UTC): {collected_at.isoformat()}\n"
        f"Verification Status: unverified_draft\n"
        f"Category: {section.category}\n\n"
        f"{section.title}\n{section.body}"
    )


def import_website_to_knowledge_drafts(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    url: str,
    locale: AssistantLanguage,
    http_client: httpx.Client | None = None,
    now: datetime | None = None,
) -> WebsiteImportResult:
    """Crawls an authorized hospital URL, validates content, deduplicates, and stores unapproved drafts."""
    validated_url = validate_public_website_url(url)
    collected_at = now or datetime.now(timezone.utc)

    owned_client = http_client is None
    client = http_client or httpx.Client(timeout=FETCH_TIMEOUT_SECONDS, follow_redirects=False)
    try:
        check_robots_allowed(validated_url, client)
        try:
            response = client.get(validated_url, headers={"User-Agent": USER_AGENT})
        except httpx.HTTPError as exc:
            raise WebsiteFetchError("Could not reach the specified hospital website.") from exc

        if response.status_code in {401, 403, 429}:
            raise WebsiteAccessRestrictedError(
                f"Website denied automated collection (HTTP {response.status_code})."
            )
        if response.status_code != 200:
            raise WebsiteFetchError(
                f"Website returned unexpected status HTTP {response.status_code}."
            )

        content_type = response.headers.get("content-type", "").lower()
        if "html" not in content_type:
            raise WebsiteValidationError("Only HTML hospital web pages can be imported.")

        if len(response.content) > MAX_HTML_BYTES:
            raise WebsiteValidationError("Target web page exceeds the 512 KB size limit.")

        sections = extract_sections_from_html(response.text)
        if not sections:
            raise WebsiteValidationError(
                "No valid hospital information sections were found on that page."
            )
    finally:
        if owned_client:
            client.close()

    existing_checksums = set(
        db.scalars(
            select(KnowledgeDocument.content_checksum).where(
                KnowledgeDocument.hospital_id == hospital_id,
            )
        ).all()
    )

    source_label = _format_source_label(validated_url)
    created_docs: list[KnowledgeDocument] = []
    skipped_duplicates = 0

    for section in sections:
        raw_text = _format_draft_raw_text(
            source_url=validated_url,
            collected_at=collected_at,
            section=section,
        )
        checksum = compute_content_checksum(raw_text)
        if checksum in existing_checksums:
            skipped_duplicates += 1
            continue

        doc = create_draft_document(
            db,
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            title=section.title,
            locale=locale,
            source_label=source_label,
            raw_text=raw_text,
        )
        existing_checksums.add(checksum)
        created_docs.append(doc)

    return WebsiteImportResult(
        source_url=validated_url,
        collected_at=collected_at,
        created_documents=created_docs,
        skipped_duplicates=skipped_duplicates,
    )
