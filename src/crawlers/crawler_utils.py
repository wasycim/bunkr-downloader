"""Module for extracting media download links from item pages."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import aiohttp
from bs4 import BeautifulSoup

from src.config import DEFAULT_HEADERS
from src.misc.file_utils import remove_invalid_characters
from src.misc.general_utils import fetch_page
from src.misc.url_utils import get_url_based_filename

from .api_utils import get_api_response
from .date_utils import extract_item_dates, get_item_date

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

_PAGE_CRAWL_CONCURRENCY = 8


def has_cached_item_pages(cached_state: dict | None, identifier: str) -> bool:
    """Check whether the cached state contains item pages for the given album."""
    return (
        cached_state is not None
        and cached_state.get("album_id") == identifier
        and cached_state.get("item_pages")
    )


def _build_paginated_url(base_url: str, page: int) -> str:
    """Append or replace the 'page' query parameter on an album URL."""
    parsed = urlparse(base_url)
    query = parse_qs(parsed.query)
    query["page"] = [str(page)]
    return urlunparse(parsed._replace(query=urlencode(query, doseq=True)))


def extract_next_album_pages(initial_soup: BeautifulSoup, url: str) -> list[str] | None:
    """Extract pagination links for subsequent album pages from an HTML document."""
    pagination_nav = initial_soup.find("nav", {"class": "pagination"})

    # Return None if the album consists of only one page
    if pagination_nav is None:
        return None

    pagination_text = pagination_nav.get_text()
    page_ids = re.findall(r"\d+", pagination_text)
    if not page_ids:
        return None

    num_pages = max(int(page_id) for page_id in page_ids)
    if num_pages <= 1:
        return None

    # Discard the first ID since it has already been processed in the main code
    return [_build_paginated_url(url, page) for page in range(2, num_pages + 1)]


def extract_item_pages(soup: BeautifulSoup, host_page: str) -> list[str] | None:
    """Extract individual item page URLs from the parsed HTML content."""
    try:
        items = soup.find_all(
            "a",
            {
                "class": "after:absolute after:z-10 after:inset-0",
                "href": True,
            },
        )
        return [f"{host_page}{item.get('href')}" for item in items]

    except AttributeError:
        logging.exception("Error extracting item pages.")
        return None


async def extract_all_album_item_pages(
    initial_soup: BeautifulSoup,
    host_page: str,
    url: str,
    *,
    on_progress: Callable[[int, int, int], None] | None = None,
) -> tuple[list[str], dict[str, datetime | None]]:
    """Collect item page links (and their dates) from an album, incl. pagination."""
    if initial_soup is None:
        error_message = f"Failed to parse album landing page: {url}"
        raise RuntimeError(error_message)

    # Extract item pages from the initial soup
    item_pages = extract_item_pages(initial_soup, host_page)
    if item_pages is None:
        error_message = f"Unable to extract album items from {url}"
        raise RuntimeError(error_message)

    item_dates: dict[str, datetime | None] = dict(
        zip(item_pages, extract_item_dates(initial_soup), strict=False),
    )

    next_album_pages = extract_next_album_pages(initial_soup, url)
    if not next_album_pages:
        if on_progress:
            on_progress(1, 1, len(item_pages))
        return item_pages, item_dates

    total_pages = 1 + len(next_album_pages)
    completed_pages = 1
    total_found = len(item_pages)
    if on_progress:
        on_progress(completed_pages, total_pages, total_found)

    semaphore = asyncio.Semaphore(_PAGE_CRAWL_CONCURRENCY)
    page_results: dict[int, tuple[list[str], dict[str, datetime | None]]] = {}

    async def _crawl_page(idx: int, page_url: str) -> None:
        nonlocal completed_pages, total_found
        async with semaphore:
            page_soup = await fetch_page(page_url)

        if page_soup is None:
            logging.warning("Failed to load paginated album page: %s", page_url)
        else:
            pages = extract_item_pages(page_soup, host_page) or []
            dates = dict(zip(pages, extract_item_dates(page_soup), strict=False))
            page_results[idx] = (pages, dates)
            total_found += len(pages)

        completed_pages += 1
        if on_progress:
            on_progress(completed_pages, total_pages, total_found)

    await asyncio.gather(
        *(_crawl_page(idx, page_url) for idx, page_url in enumerate(next_album_pages)),
    )

    for idx in range(len(next_album_pages)):
        if idx in page_results:
            pages, dates = page_results[idx]
            item_pages.extend(pages)
            item_dates.update(dates)

    return item_pages, item_dates


async def get_item_download_link(
    session: aiohttp.ClientSession,
    item_url: str,
    soup: BeautifulSoup | None = None,
) -> str | None:
    """Retrieve a signed direct download URL for a Bunkr item page."""
    if soup is None:
        async with session.get(item_url, headers=DEFAULT_HEADERS) as response:
            html = await response.text()

        soup = BeautifulSoup(html, "html.parser")

    # Get the signed URL
    return await get_api_response(session, item_url, soup)


def decrypt_cf_email(cf_email_hex: str) -> str:
    """Decrypt a Cloudflare-protected email address."""
    raw_bytes = bytes.fromhex(cf_email_hex)
    key = raw_bytes[0]
    decrypted_bytes = bytes(byte ^ key for byte in raw_bytes[1:])
    return decrypted_bytes.decode("utf-8")


def get_item_filename(item_soup: BeautifulSoup | None, item_url: str = "") -> str:
    """Extract the filename from the provided HTML soup."""
    fallback_name = urlparse(item_url).path.rstrip("/").split("/")[-1] or "file"
    if item_soup is None:
        return fallback_name

    item_filename_container = item_soup.find(
        "h1",
        {"class": "text-subs font-semibold text-base sm:text-lg truncate"},
    ) or item_soup.find("h1")

    if item_filename_container is None:
        return fallback_name

    # Decrypt Cloudflare email protection if present
    cf_email_tag = item_filename_container.find(class_="__cf_email__")
    if cf_email_tag:
        cf_email_hex = cf_email_tag.get("data-cfemail")
        if cf_email_hex:
            decrypted_email = decrypt_cf_email(cf_email_hex)
            cf_email_tag.replace_with(decrypted_email)

    item_filename = item_filename_container.get_text().strip()
    if not item_filename:
        return fallback_name

    try:
        return item_filename.encode("latin1").decode("utf-8")

    except (UnicodeEncodeError, UnicodeDecodeError):
        return item_filename


async def get_download_info(
    item_url: str,
    item_soup: BeautifulSoup | None,
    *,
    clean_name: bool,
) -> tuple:
    """Gather download information (link, filename and date) for the item."""
    if item_soup is None:
        return None, get_item_filename(None, item_url), None

    async with aiohttp.ClientSession() as session:
        item_download_link = await get_item_download_link(
            session,
            item_url,
            soup=item_soup,
        )

    item_date = get_item_date(item_soup)
    item_filename = get_item_filename(item_soup, item_url)
    if clean_name:
        return item_download_link, item_filename, item_date

    url_based_filename = (
        get_url_based_filename(item_download_link) if item_download_link else None
    )
    formatted_item_filename = (
        _format_item_filename(item_filename, url_based_filename)
        if url_based_filename
        else item_filename
    )
    return item_download_link, formatted_item_filename, item_date


def _format_item_filename(original_filename: str, url_based_filename: str) -> str:
    """Combine two filenames while preserving the extension of the first.

    If the filenames are identical, returns the first filename. If the base of the first
    filename is found within the second, returns the second filename. Otherwise,
    combines both bases with a hyphen.
    """
    if original_filename == url_based_filename:
        return original_filename

    # Extract the base names (without extensions) and the extension
    original_base = Path(original_filename).stem
    extension = Path(original_filename).suffix
    url_base = Path(url_based_filename).stem

    has_matching_prefix = url_base.startswith((
        f"{original_base}-",
        f"{original_base}_",
    ))
    if url_base == original_base or has_matching_prefix:
        return url_based_filename

    # Combine the base names with a hyphen and append the extension
    valid_original_base = remove_invalid_characters(original_base)
    return f"{valid_original_base}-{url_base}{extension}"
