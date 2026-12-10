"""Module to analyze and extract details from URLs related to albums and video files.

The primary focus is on distinguishing between album URLs and individual file URLs, and
extracting relevant identifiers for albums or videos.
"""

from __future__ import annotations

import contextlib
import html
import logging
import re
import sys
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, unquote, urlencode, urlparse, urlunparse

from src.config import FALLBACK_DOMAIN, MEDIA_SLUG_REGEX, VALID_SLUG_REGEX
from src.enums import SkippedReason, UrlType
from src.models import URL_TYPE_MAPPING

if TYPE_CHECKING:
    from bs4 import BeautifulSoup

    from src.managers.live_manager import LiveManager


def get_host_page(url: str) -> str:
    """Extract the base host URL from a given URL."""
    url_netloc = urlparse(url).netloc
    return f"https://{url_netloc}"


def add_https_prefix(url: str) -> str:
    """Ensure the provided URL uses the 'https://' scheme."""
    cleaned = url.strip()
    if cleaned.startswith("https://"):
        return cleaned

    if cleaned.startswith("http://"):
        return f"https://{cleaned[7:]}"

    return f"https://{cleaned}"


def remove_page_param(url: str) -> str:
    """Return the URL without the 'page' query parameter, if present."""
    parsed_url = urlparse(url)
    query = parse_qs(parsed_url.query)
    query.pop("page", None)
    new_query = urlencode(query, doseq=True)
    return urlunparse(parsed_url._replace(query=new_query))


def normalize_url(url: str) -> str:
    """Normalize URL by ensuring HTTPS and removing pagination parameters."""
    return add_https_prefix(remove_page_param(url.strip()))


def replace_domain(url: str, domain: str) -> str:
    """Replace the domain of the given URL with the specified domain."""
    parsed_url = urlparse(url)
    return urlunparse(parsed_url._replace(netloc=domain))


def replace_domain_with_fallback(url: str) -> str:
    """Replace the domain of the given URL with the configured fallback domain."""
    return replace_domain(url, FALLBACK_DOMAIN)


def resolve_url_type(url: str) -> UrlType:
    """Determine whether the provided URL corresponds to an album or a single file."""
    parsed = urlparse(normalize_url(url))
    path_parts = [part for part in parsed.path.split("/") if part]
    if not parsed.netloc or len(path_parts) < 2:
        error_message = f"Invalid URL format for: {url}"
        raise ValueError(error_message)

    url_type = path_parts[-2]
    if url_type in URL_TYPE_MAPPING and path_parts[-1]:
        return URL_TYPE_MAPPING[url_type]

    error_message = f"Invalid URL format for: {url}. Unexpected URL type '{url_type}'"
    raise ValueError(error_message)


def is_valid_bunkr_url(url: str) -> bool:
    """Return True if the URL looks like a supported Bunkr album or media URL."""
    try:
        resolve_url_type(url)
    except ValueError:
        return False

    return True


def log_unavailable_url(live_manager: LiveManager, url: str) -> None:
    """Log the unavailability of the specified URL.

    This function is called when the page cannot be fetched or is unavailable.
    """
    live_manager.update_log(
        event="Service unavailable",
        details=f"The page {url} is currently unavailable. Verify the link and retry.",
    )
    live_manager.update_summary(SkippedReason.SERVICE_UNAVAILABLE)


def get_identifier(url: str, soup: BeautifulSoup | None = None) -> str:
    """Extract the identifier from the provided URL.

    This function determines if the given URL corresponds to an album. If it is, it
    returns the album ID. If not, it returns the last part of the URL (usually the
    individual item identifier).
    """
    decoded_url = unquote(url)

    try:
        url_type = resolve_url_type(decoded_url)
        return (
            get_album_id(decoded_url) if url_type is UrlType.ALBUM
            else get_media_slug(decoded_url, soup)
        )

    except (IndexError, ValueError):
        logging.warning("Error extracting the identifier from: %s", url)

    return url


def get_album_id(url: str) -> str:
    """Extract the album or video ID from the provided URL."""
    parsed = urlparse(url)
    path_parts = [part for part in parsed.path.split("/") if part]
    if not path_parts:
        error_message = f"Invalid URL format for: {url}"
        raise ValueError(error_message)

    return path_parts[-1]


def get_media_slug(url: str, soup: BeautifulSoup) -> str:
    """Extract the media slug from the URL or, if necessary, from the HTML content.

    Tries to obtain the media slug (e.g., 'filename.mp4') directly from the last
    segment of the URL. If this segment is empty or unreliable, it searches the HTML
    <script> tags for a match using MEDIA_SLUG_REGEX.
    """
    # Try extracting the slug directly from the URL
    media_slug = urlparse(url).path.rstrip("/").split("/")[-1]
    if re.fullmatch(VALID_SLUG_REGEX, media_slug):
        return media_slug

    # Fallback: try to find slug in script tags
    if soup is not None:
        for item in soup.find_all("script"):
            script_text = item.get_text()
            match = re.search(MEDIA_SLUG_REGEX, script_text)
            if match:
                return match.group(1)

    return media_slug


def _repair_text_encoding(raw_text: str) -> str:
    """Unescape HTML entities and repair UTF-8 text mis-decoded as Latin-1."""
    unescaped = html.unescape(raw_text).strip()
    fixed = unescaped
    with contextlib.suppress(UnicodeEncodeError, UnicodeDecodeError):
        fixed = unescaped.encode("latin1").decode("utf-8")

    return fixed if fixed != unescaped else unescaped


def get_album_name(soup: BeautifulSoup) -> str | None:
    """Extract the album name from the HTML of a page.

    Handles potential mojibake issues (UTF-8 decoded as Latin-1).
    If the album name cannot be found, returns None.
    """
    name_container = soup.find(
        "div",
        {"class": "text-subs font-semibold flex text-base sm:text-lg"},
    )
    heading = name_container.find("h1") if name_container else None
    if heading:
        name = _repair_text_encoding(heading.get_text(strip=True))
        if name:
            return name

    # Fallback: generic heading or meta/title tags when CSS layout varies.
    fallback_h1 = soup.find("h1")
    if fallback_h1:
        name = _repair_text_encoding(fallback_h1.get_text(strip=True))
        if name and name.lower() not in {"bunkr", "404", "not found"}:
            return name

    og_title = soup.find("meta", attrs={"property": "og:title"})
    if og_title and og_title.get("content"):
        name = _repair_text_encoding(og_title["content"])
        cleaned = re.sub(r"\s*\|\s*Bunkr.*$", "", name, flags=re.IGNORECASE).strip()
        if cleaned and cleaned.lower() != "bunkr":
            return cleaned

    return None


def get_item_type(item_page: str) -> str | None:
    """Extract the type of item (album or single file) from the item page URL."""
    try:
        return item_page.rstrip("/").split("/")[-2]

    except AttributeError:
        logging.warning("Error extracting the item type from %s", item_page)

    return None


def get_url_based_filename(item_download_link: str) -> str:
    """Extract the filename from a download link by removing any directory structure."""
    parsed_url = urlparse(item_download_link)
    # The download link path contains the filename, preceded by a '/'
    return parsed_url.path.rstrip("/").split("/")[-1]
