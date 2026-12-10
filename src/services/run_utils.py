"""Utilities for processing URL batches with sequential and concurrent execution."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from rich.console import Console

from downloader import (
    execute_dry_run_for_url,
    initialize_managers,
    validate_and_download_detailed,
)
from src.config import KB
from src.managers.rate_limiter import RateLimiter
from src.models import AlbumResult, UrlEntry
from src.services.batch_utils import coerce_url_entries

if TYPE_CHECKING:
    from argparse import Namespace

    from src.managers.live_manager import LiveManager

_STATUS_BADGES = {
    "completed": "[bold green]TAMAMLANDI[/bold green]",
    "partial": "[bold yellow]KISMI[/bold yellow]",
    "failed": "[bold red]BASARISIZ[/bold red]",
    "unavailable": "[bold red]ERISILEMEDI[/bold red]",
    "invalid": "[bold red]GECERSIZ URL[/bold red]",
}


def _format_duration(seconds: float) -> str:
    """Format elapsed seconds as MM:SS."""
    total_sec = max(0, int(seconds))
    mins, secs = divmod(total_sec, 60)
    return f"{mins:02}:{secs:02}"


def _print_album_outcome(
    live_manager: LiveManager,
    result: AlbumResult,
    total: int,
    elapsed_sec: float,
) -> None:
    """Print a permanent one-line summary for a finished album in CMD scrollback."""
    badge = _STATUS_BADGES.get(result.status, result.status)
    label = (
        f"{result.album_name} ({result.identifier})"
        if result.album_name and result.identifier
        else (result.album_name or result.identifier or result.url)
    )
    duration = _format_duration(elapsed_sec)
    live_manager.print_line(
        f"[{result.index:02d}/{total:02d}] {badge} | {label} | "
        f"Indirilen: {result.completed} | Atlanan: {result.skipped} | "
        f"Hata: {result.failed} | Sure: {duration}",
    )


async def process_one_url(
    bunkr_status: dict[str, str],
    url: str | UrlEntry,
    live_manager: LiveManager,
    args: Namespace,
    rate_limiter: RateLimiter,
    *,
    index: int = 1,
    total: int = 1,
) -> AlbumResult:
    """Run validate_and_download_detailed for one URL with a last-resort safety net."""
    entry = url if isinstance(url, UrlEntry) else UrlEntry(url=url)
    try:
        return await validate_and_download_detailed(
            bunkr_status,
            entry.url,
            live_manager,
            args=args,
            rate_limiter=rate_limiter,
            category=entry.category,
            index=index,
            total=total,
        )

    except Exception as exc:
        logging.exception("Unexpected error while processing %s", entry.url)
        return AlbumResult(
            index=index,
            url=entry.url,
            category=entry.category,
            status="failed",
            error=str(exc),
        )


async def inspect_urls(
    urls: list[str | UrlEntry],
    bunkr_status: dict[str, str],
    args: Namespace,
) -> list[str]:
    """Execute a dry-run preview for a list of URLs without downloading anything."""
    entries = coerce_url_entries(urls)
    total = len(entries)
    console = Console()

    for idx, entry in enumerate(entries, start=1):
        display_prefix = f"[{idx}/{total}]" if total > 1 else None
        if total > 1:
            category_note = f" (Klasor: {entry.category})" if entry.category else ""
            console.print(
                f"\n[cyan]Onizleniyor {display_prefix}: {entry.url}{category_note}[/cyan]",
            )

        await execute_dry_run_for_url(
            bunkr_status,
            entry.url,
            args,
            console,
            category=entry.category,
        )

    return []


def build_rate_limiter(args: Namespace) -> RateLimiter:
    """Build a RateLimiter from CLI args (rate_limit in KB/s)."""
    rate_limit = getattr(args, "rate_limit", None)
    return RateLimiter(rate_limit * KB if rate_limit else None)


def build_live_manager(args: Namespace, *, force_disable: bool = False) -> LiveManager:
    """Initialize a LiveManager, optionally forcing UI disable."""
    return initialize_managers(
        disable_ui=force_disable or getattr(args, "disable_ui", False),
    )


async def run_sequential_detailed(
    urls: list[str | UrlEntry],
    bunkr_status: dict[str, str],
    args: Namespace,
    rate_limiter: RateLimiter,
) -> tuple[list[str], list[AlbumResult]]:
    """Process URLs sequentially and return (failed_urls, album_results)."""
    entries = coerce_url_entries(urls)
    total = len(entries)
    live_manager = build_live_manager(args)
    live_manager.init_batch(total)
    failed_urls: list[str] = []
    results: list[AlbumResult] = []

    with live_manager.live:
        for idx, entry in enumerate(entries, start=1):
            started_at = time.monotonic()
            if total > 1:
                live_manager.print_line(
                    f"[dim][{idx:02d}/{total:02d}] Baglaniliyor: {entry.url}[/dim]",
                )

            result = await process_one_url(
                bunkr_status,
                entry,
                live_manager,
                args,
                rate_limiter,
                index=idx,
                total=total,
            )
            results.append(result)
            if result.status != "completed":
                failed_urls.append(entry.url)

            live_manager.advance_batch(idx)
            _print_album_outcome(
                live_manager,
                result,
                total,
                time.monotonic() - started_at,
            )

        live_manager.stop()

    return failed_urls, results


async def run_sequential(
    urls: list[str | UrlEntry],
    bunkr_status: dict[str, str],
    args: Namespace,
    rate_limiter: RateLimiter,
) -> list[str]:
    """Process URLs sequentially and return those that failed."""
    failed_urls, _ = await run_sequential_detailed(
        urls, bunkr_status, args, rate_limiter,
    )
    return failed_urls


async def run_concurrent_detailed(
    urls: list[str | UrlEntry],
    bunkr_status: dict[str, str],
    args: Namespace,
    rate_limiter: RateLimiter,
) -> tuple[list[str], list[AlbumResult]]:
    """Process URLs concurrently and return (failed_urls, album_results)."""
    entries = coerce_url_entries(urls)
    total = len(entries)
    live_manager = build_live_manager(args, force_disable=True)
    live_manager.init_batch(total)

    if not args.disable_ui:
        live_manager.update_log(
            event="Es zamanli mod",
            details=(
                f"Ayni anda en fazla {args.max_concurrent_urls} URL isleniyor — "
                "ilerleme cubuklari yerine satir kaydi modu acik."
            ),
        )

    semaphore = asyncio.Semaphore(args.max_concurrent_urls or 1)
    completed_lock = asyncio.Lock()
    completed_count = 0

    async def _bounded(idx: int, entry: UrlEntry) -> AlbumResult:
        nonlocal completed_count
        async with semaphore:
            started_at = time.monotonic()
            result = await process_one_url(
                bunkr_status,
                entry,
                live_manager,
                args,
                rate_limiter,
                index=idx,
                total=total,
            )
            async with completed_lock:
                completed_count += 1
                live_manager.advance_batch(completed_count)
                _print_album_outcome(
                    live_manager,
                    result,
                    total,
                    time.monotonic() - started_at,
                )
            return result

    with live_manager.live:
        results = list(
            await asyncio.gather(
                *(_bounded(idx, entry) for idx, entry in enumerate(entries, start=1)),
            ),
        )
        live_manager.stop()

    failed_urls = [res.url for res in results if res.status != "completed"]
    return failed_urls, results


async def run_concurrent(
    urls: list[str | UrlEntry],
    bunkr_status: dict[str, str],
    args: Namespace,
    rate_limiter: RateLimiter,
) -> list[str]:
    """Process URLs concurrently and return those that failed."""
    failed_urls, _ = await run_concurrent_detailed(
        urls, bunkr_status, args, rate_limiter,
    )
    return failed_urls


async def run_batch(
    entries: list[UrlEntry],
    bunkr_status: dict[str, str],
    args: Namespace,
    rate_limiter: RateLimiter,
) -> tuple[list[str], list[AlbumResult]]:
    """Dispatch batch download sequentially or concurrently based on CLI flags."""
    max_concurrent = getattr(args, "max_concurrent_urls", 1) or 1
    if max_concurrent <= 1 or len(entries) <= 1:
        return await run_sequential_detailed(entries, bunkr_status, args, rate_limiter)

    return await run_concurrent_detailed(entries, bunkr_status, args, rate_limiter)


def log_failed_urls(failed_urls: list[str]) -> None:
    """Log a summary and list of failed URLs."""
    logging.warning("\n%d URL tamamlanamadi ve tekrar denenebilir:", len(failed_urls))
    for url in failed_urls:
        logging.warning(url)
