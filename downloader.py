"""Python-based downloader for Bunkr albums and files.

Usage:
    Run the script from the command line with a valid album or media URL:
        python3 downloader.py <album_or_media_url>
"""

from __future__ import annotations

import asyncio
import sys
import time
from typing import TYPE_CHECKING

from requests.exceptions import ConnectionError as RequestConnectionError
from requests.exceptions import RequestException, Timeout
from rich.console import Console

from src.config import KB
from src.crawlers.crawler_utils import (
    extract_all_album_item_pages,
    get_download_info,
    has_cached_item_pages,
)
from src.downloaders.album_downloader import AlbumDownloader, MediaDownloader
from src.enums import SkippedReason, TaskResult
from src.managers.live_manager import initialize_managers
from src.managers.rate_limiter import RateLimiter
from src.managers.state_manager import load_album_state, save_album_state
from src.misc.args_utils import parse_arguments
from src.misc.file_utils import (
    create_download_directory,
    format_directory_name,
    write_on_session_log,
)
from src.misc.general_utils import (
    check_disk_space,
    check_python_version,
    clear_terminal,
    fetch_page_with_url,
)
from src.misc.url_utils import (
    get_album_id,
    get_album_name,
    get_host_page,
    get_identifier,
    is_valid_bunkr_url,
    log_unavailable_url,
    normalize_url,
    resolve_url_type,
)
from src.models import (
    AlbumInfo,
    AlbumResult,
    DownloadInfo,
    RetryConfig,
    SessionInfo,
    UrlInfo,
)
from src.services.dry_run import execute_dry_run

if TYPE_CHECKING:
    from argparse import Namespace
    from collections.abc import Callable

    from src.managers.live_manager import LiveManager


async def resolve_album_items(
    url_info: UrlInfo,
    download_path: str,
    identifier: str,
    *,
    refresh: bool = False,
    on_crawl_progress: Callable[[int, int, int], None] | None = None,
) -> tuple[list[str], dict, dict]:
    """Resolve album item pages, reusing cached state when available."""
    if url_info.is_media:
        return [url_info.url], {}, {}

    cached_state = load_album_state(download_path)
    if not refresh and has_cached_item_pages(cached_state, identifier):
        return (
            cached_state["item_pages"],
            cached_state["items"],
            cached_state.get("item_dates", {}),
        )

    host_page = get_host_page(url_info.url)
    if on_crawl_progress is not None:
        item_pages, item_dates = await extract_all_album_item_pages(
            url_info.soup,
            host_page,
            url_info.url,
            on_progress=on_crawl_progress,
        )
    else:
        item_pages, item_dates = await extract_all_album_item_pages(
            url_info.soup,
            host_page,
            url_info.url,
        )
    cached_items = (
        cached_state.get("items", {})
        if cached_state and cached_state.get("album_id") == identifier
        else {}
    )
    return item_pages, cached_items, item_dates


async def get_item_pages_with_cache(
    url_info: UrlInfo,
    identifier: str,
    session_info: SessionInfo,
    live_manager: LiveManager,
    *,
    album_label: str | None = None,
) -> tuple[list[str], dict, dict]:
    """Resolve album item pages and persist newly discovered state."""
    refresh = bool(getattr(session_info.args, "refresh", False))
    crawl_task_id = None
    crawl_label = album_label or identifier

    def _on_crawl_progress(done_pages: int, total_pages: int, items_found: int) -> None:
        nonlocal crawl_task_id
        if total_pages <= 1:
            return

        if crawl_task_id is None:
            crawl_task_id = live_manager.start_crawl_task(crawl_label, total_pages)
            live_manager.update_log(
                event="Sayfa tarama",
                details=f"{crawl_label}: {total_pages} sayfa taraniyor...",
            )

        live_manager.update_crawl_task(
            crawl_task_id,
            crawl_label,
            done_pages,
            total_pages,
            items_found,
        )

    try:
        item_pages, cached_items, item_dates = await resolve_album_items(
            url_info,
            session_info.download_path,
            identifier,
            refresh=refresh,
            on_crawl_progress=_on_crawl_progress,
        )
    finally:
        live_manager.finish_crawl_task(crawl_task_id)

    if cached_items and not refresh:
        num_pages = len(item_pages)
        live_manager.update_log(
            event="Onbellek kullaniliyor",
            details=f"Onceki taramadan {num_pages} oge yeniden kullaniliyor.",
        )
        return item_pages, cached_items, item_dates

    save_album_state(
        session_info.download_path,
        identifier,
        item_pages,
        cached_items,
        item_dates,
    )
    return item_pages, cached_items, item_dates


async def handle_download_process(
    url_info: UrlInfo,
    session_info: SessionInfo,
    live_manager: LiveManager,
    max_retries: int,
    *,
    display_name: str | None = None,
) -> bool:
    """Handle the download process for a Bunkr album or a single item.

    Returns:
        True if the album/item ended with a permanent failure, False otherwise.

    """
    identifier = get_identifier(url_info.url, soup=url_info.soup)

    # Album download
    if url_info.is_album:
        item_pages, cached_items, item_dates = await get_item_pages_with_cache(
            url_info,
            identifier,
            session_info,
            live_manager,
            album_label=url_info.album_name or identifier,
        )
        album_info = AlbumInfo(
            album_id=identifier,
            item_pages=item_pages,
            item_dates=item_dates,
            display_name=display_name,
        )
        album_downloader = AlbumDownloader(
            session_info=session_info,
            album_info=album_info,
            live_manager=live_manager,
            cached_items=cached_items,
        )
        return await album_downloader.download_album(max_retries=max_retries)

    # Single item download
    download_link, filename, item_date = await get_download_info(
        url_info.url,
        url_info.soup,
        clean_name=session_info.args.clean_name,
    )
    live_manager.add_overall_task(display_name or identifier, num_tasks=1)
    task = live_manager.add_task()

    media_downloader = MediaDownloader(
        session_info=session_info,
        download_info=DownloadInfo(
            item_url=url_info.url,
            download_link=download_link,
            filename=filename,
            task=task,
            item_date=item_date,
        ),
        live_manager=live_manager,
        retry_config=RetryConfig(),
    )
    return media_downloader.download()


async def prepare_session(
    bunkr_status: dict[str, str],
    url: str,
    args: Namespace,
    rate_limiter: RateLimiter | None = None,
    *,
    category: str | None = None,
) -> tuple[UrlInfo, SessionInfo] | None:
    """Fetch a URL and prepare the session required for downloading."""
    validated_url = normalize_url(url)
    try:
        url_type = resolve_url_type(validated_url)
    except ValueError:
        return None

    soup, effective_url = await fetch_page_with_url(validated_url)
    if soup is None:
        return None

    if is_valid_bunkr_url(effective_url):
        validated_url = normalize_url(effective_url)
        url_type = resolve_url_type(validated_url)

    album_name = get_album_name(soup)
    url_info = UrlInfo(
        url=validated_url,
        url_type=url_type,
        soup=soup,
        album_name=album_name,
    )

    album_id = get_album_id(validated_url) if url_info.is_album else None
    directory_name = (
        None if args.no_album_folder else format_directory_name(album_name, album_id)
    )
    download_path = create_download_directory(
        directory_name,
        custom_path=args.custom_path,
        no_download_folder=args.no_download_folder,
        category=category,
    )

    session_info = SessionInfo(
        args=args,
        bunkr_status=bunkr_status,
        download_path=download_path,
        rate_limiter=rate_limiter,
        category=category,
    )
    return url_info, session_info


async def execute_dry_run_for_url(
    bunkr_status: dict[str, str],
    url: str,
    args: Namespace,
    console: Console,
    *,
    category: str | None = None,
    display_name: str | None = None,
) -> None:
    """Preview an album or single-item download without downloading anything.

    Mirrors the path-resolution logic of validate_and_download/handle_download_process,
    but intentionally runs outside the Live progress UI.
    """
    prepared_session = await prepare_session(
        bunkr_status,
        url,
        args,
        category=category,
    )
    if prepared_session is None:
        console.print(f"[red]Could not fetch {url}[/red]")
        return

    url_info, session_info = prepared_session
    identifier = get_identifier(url_info.url, soup=url_info.soup)
    refresh = bool(getattr(args, "refresh", False))

    item_pages, cached_items, item_dates = await resolve_album_items(
        url_info,
        session_info.download_path,
        identifier,
        refresh=refresh,
    )
    album_info = AlbumInfo(
        album_id=identifier,
        item_pages=item_pages,
        item_dates=item_dates,
        cached_items=cached_items,
        display_name=display_name or url_info.album_name,
    )
    await execute_dry_run(album_info, session_info, console)


def _format_batch_label(
    album_name: str | None,
    identifier: str,
    index: int,
    total: int,
) -> str:
    """Build a readable progress label for the current album or item."""
    base_label = album_name or identifier
    return f"[{index}/{total}] {base_label}" if total > 1 else base_label


async def validate_and_download_detailed(
    bunkr_status: dict[str, str],
    url: str,
    live_manager: LiveManager,
    args: Namespace,
    rate_limiter: RateLimiter | None = None,
    *,
    category: str | None = None,
    index: int = 1,
    total: int = 1,
) -> AlbumResult:
    """Validate a URL, execute its download, and return structured album results."""
    if not args.disable_disk_check:
        check_disk_space(live_manager, custom_path=args.custom_path)

    normalized = normalize_url(url)
    if not is_valid_bunkr_url(normalized):
        error_msg = f"Invalid or unsupported URL: {url}"
        write_on_session_log(error_msg, reason=SkippedReason.SERVICE_UNAVAILABLE)
        live_manager.update_log(event="Invalid URL", details=error_msg)
        return AlbumResult(
            index=index,
            url=url,
            category=category,
            status="invalid",
            error=error_msg,
        )

    live_manager.update_log(
        event="Baglaniliyor" if total <= 1 else f"Baglaniliyor {index}/{total}",
        details=normalized,
    )

    prepared_session = await prepare_session(
        bunkr_status,
        url,
        args,
        rate_limiter,
        category=category,
    )
    if prepared_session is None:
        write_on_session_log(
            f"Request error for {url}",
            reason=SkippedReason.SERVICE_UNAVAILABLE,
        )
        log_unavailable_url(live_manager, normalized)
        return AlbumResult(
            index=index,
            url=url,
            category=category,
            status="unavailable",
            error=f"Service unavailable for {url}",
        )

    url_info, session_info = prepared_session
    identifier = get_identifier(url_info.url, soup=url_info.soup)
    display_name = _format_batch_label(url_info.album_name, identifier, index, total)

    live_manager.update_log(
        event="Album basladi" if total <= 1 else f"Album {index}/{total}",
        details=f"{url_info.album_name or identifier} -> {session_info.download_path}",
    )
    if total > 1:
        live_manager.print_line(
            f"[cyan][{index:02d}/{total:02d}][/cyan] "
            f"[bold]{url_info.album_name or identifier}[/bold] ({identifier}) "
            f"-> {session_info.download_path}",
        )

    snapshot_before = live_manager.summary_snapshot()

    try:
        has_failures = await handle_download_process(
            url_info,
            session_info,
            live_manager,
            args.max_retries,
            display_name=display_name,
        )

    except (RequestConnectionError, Timeout, RequestException, RuntimeError) as err:
        error_message = f"Error downloading from {url}: {err}"
        write_on_session_log(
            error_message,
            reason=SkippedReason.SERVICE_UNAVAILABLE,
        )
        live_manager.update_log(event="Download failed", details=error_message)
        return AlbumResult(
            index=index,
            url=url,
            category=category,
            album_name=url_info.album_name,
            identifier=identifier,
            download_path=session_info.download_path,
            status="failed",
            error=error_message,
        )

    delta = live_manager.summary_delta(snapshot_before)
    completed = delta.get(TaskResult.COMPLETED, 0)
    skipped = delta.get(TaskResult.SKIPPED, 0)
    failed_count = delta.get(TaskResult.FAILED, 0)

    if has_failures:
        status = "partial" if (completed + skipped) > 0 else "failed"
    else:
        status = "completed"

    return AlbumResult(
        index=index,
        url=url,
        category=category,
        album_name=url_info.album_name,
        identifier=identifier,
        download_path=session_info.download_path,
        total_items=completed + skipped + failed_count,
        completed=completed,
        skipped=skipped,
        failed=failed_count,
        status=status,
    )


async def validate_and_download(
    bunkr_status: dict[str, str],
    url: str,
    live_manager: LiveManager,
    args: Namespace,
    rate_limiter: RateLimiter | None = None,
) -> bool:
    """Validate a URL and initiate the download process.

    Returns:
        True if the URL should be kept for a future retry.
        False if the URL was successfully processed or intentionally skipped.

    """
    result = await validate_and_download_detailed(
        bunkr_status,
        url,
        live_manager,
        args,
        rate_limiter=rate_limiter,
    )
    return result.status != "completed"


async def main() -> None:
    """Initialize the download process."""
    clear_terminal()
    check_python_version()

    # Placeholder for integrating the Bunkr status endpoint when available
    bunkr_status: dict[str, str] = {}
    args = parse_arguments()

    if getattr(args, "dry_run", False):
        await execute_dry_run_for_url(bunkr_status, args.url, args, Console())
        return

    rate_limiter = RateLimiter(args.rate_limit * KB if args.rate_limit else None)
    live_manager = initialize_managers(disable_ui=args.disable_ui)

    try:
        with live_manager.live:
            await validate_and_download(
                bunkr_status,
                args.url,
                live_manager,
                args=args,
                rate_limiter=rate_limiter,
            )
            live_manager.stop()

    except KeyboardInterrupt:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
