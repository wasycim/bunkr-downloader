"""Utilities for fetching pages, managing directories, and clearing the terminal.

It includes functions to handle common tasks such as sending HTTP requests, parsing
HTML, creating download directories, and clearing the terminal, making it reusable
across projects.
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import random
import shutil
import subprocess
import sys
from http.client import RemoteDisconnected
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from requests import Response

from src.config import (
    DEFAULT_HEADERS,
    DOWNLOAD_HEADERS,
    FALLBACK_DOMAINS,
    FETCH_ERROR_MESSAGES,
    GB,
    MIN_DISK_SPACE,
)
from src.enums import HTTPStatus

from .url_utils import replace_domain

if TYPE_CHECKING:
    from src.managers.live_manager import LiveManager

_RETRYABLE_STATUS_CODES = frozenset({
    HTTPStatus.TOO_MANY_REQUESTS,
    HTTPStatus.INTERNAL_ERROR,
    HTTPStatus.BAD_GATEWAY,
    HTTPStatus.SERVICE_UNAVAILABLE,
    504,
    HTTPStatus.SERVER_DOWN,
    522,
    523,
    524,
})


def validate_download_link(download_link: str) -> bool:
    """Check if a download link is accessible."""
    try:
        response = requests.head(download_link, headers=DOWNLOAD_HEADERS, timeout=5)

    except requests.RequestException:
        return False

    return response.status_code != HTTPStatus.SERVER_DOWN


def _build_candidate_urls(url: str) -> list[str]:
    """Return the primary URL followed by fallback mirror URLs."""
    original_domain = urlparse(url).netloc
    candidates = [url]
    for domain in FALLBACK_DOMAINS:
        if domain != original_domain:
            candidates.append(replace_domain(url, domain))

    return candidates


def _get_page_once(url: str) -> Response:
    """Perform a single synchronous GET request with browser-like headers."""
    return requests.Session().get(url, headers=DEFAULT_HEADERS, timeout=(10, 20))


def _parse_html_response(response: Response, url: str) -> BeautifulSoup | None:
    """Process an HTTP response into BeautifulSoup or log known HTTP errors."""
    if response.status_code in FETCH_ERROR_MESSAGES:
        log_message = FETCH_ERROR_MESSAGES[response.status_code].format(url=url)
        logging.warning(log_message)
        return None

    return BeautifulSoup(response.content, "html.parser")


async def fetch_page_with_url(
    url: str,
    retries: int = 5,
) -> tuple[BeautifulSoup | None, str]:
    """Fetch HTML content with retries and fallback mirrors, returning (soup, url)."""
    candidate_urls = _build_candidate_urls(url)
    candidate_idx = 0
    active_url = candidate_urls[candidate_idx]

    for attempt in range(retries):
        try:
            response = await asyncio.to_thread(_get_page_once, active_url)
            status = response.status_code

            if status == HTTPStatus.FORBIDDEN and candidate_idx + 1 < len(candidate_urls):
                candidate_idx += 1
                active_url = candidate_urls[candidate_idx]
                continue

            if status in _RETRYABLE_STATUS_CODES:
                if candidate_idx + 1 < len(candidate_urls):
                    candidate_idx += 1
                    active_url = candidate_urls[candidate_idx]
                    continue

                if attempt < retries - 1:
                    delay = min(2 ** (attempt + 1), 16) + random.uniform(0.5, 1.5)  # noqa: S311
                    await asyncio.sleep(delay)
                    continue

                _parse_html_response(response, active_url)
                return None, active_url

            response.raise_for_status()
            return _parse_html_response(response, active_url), response.url or active_url

        except (RemoteDisconnected, requests.ConnectionError, requests.Timeout):
            if candidate_idx + 1 < len(candidate_urls):
                candidate_idx += 1
                active_url = candidate_urls[candidate_idx]
                continue

            if attempt < retries - 1:
                delay = min(2 ** (attempt + 1), 16) + random.uniform(0.5, 1.5)  # noqa: S311
                await asyncio.sleep(delay)

        except requests.RequestException:
            return None, active_url

    return None, active_url


async def fetch_page(url: str, retries: int = 5) -> BeautifulSoup | None:
    """Fetch the HTML content of a page at the given URL, with retry logic."""
    soup, _ = await fetch_page_with_url(url, retries=retries)
    return soup


def clear_terminal() -> None:
    """Clear the terminal screen based on the operating system."""
    commands = {
        "nt": "cls",       # Windows
        "posix": "clear",  # macOS and Linux
    }

    command = commands.get(os.name)
    if command:
        subprocess.run(command, shell=True, check=True)  # noqa: S603


def check_python_version(min_version: tuple[int, int] = (3, 11)) -> None:
    """Check if the current Python version meets the minimum requirement."""
    current_version = sys.version_info
    if current_version < min_version:
        logging.warning(
            "Python %s.%s is not supported. Python %s.%s or higher is required.",
            current_version.major,
            current_version.minor,
            min_version[0],
            min_version[1],
        )
        sys.exit(1)


def get_root_path() -> str:
    """Return the filesystem root for the current working directory."""
    cwd = Path.cwd()
    if platform.system() == "Windows":
        return os.path.splitdrive(cwd)[0] + "\\"

    # Use actual working directory
    return cwd


def _resolve_existing_disk_path(custom_path: str | None) -> Path:
    """Resolve an existing directory path for checking disk usage."""
    if custom_path is None:
        return Path(get_root_path())

    candidate = Path(custom_path).expanduser().resolve()
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent

    return candidate if candidate.exists() else Path(get_root_path())


def check_disk_space(live_manager: LiveManager, custom_path: str | None = None) -> None:
    """Check if the available disk space is greater than 'MIN_DISK_SPACE'."""
    target_path = _resolve_existing_disk_path(custom_path)
    _, _, free_space = shutil.disk_usage(target_path)

    if free_space < MIN_DISK_SPACE:
        free_gb = free_space / GB
        live_manager.update_log(
            event="Insufficient disk space",
            details=f"Only {free_gb:.2f} GB available on {target_path}. "
            "The program has been stopped to prevent data loss.",
        )
        sys.exit(1)
