"""Main module to read Bunkr URLs from a text file, and download them album by album.

Usage:
    Add URLs line-by-line to 'URLs.txt' (or pass a custom .txt file via -f/--urls-file)
    and run:
        python main.py
"""

from __future__ import annotations

import asyncio
import sys
from typing import TYPE_CHECKING

from rich.console import Console

from downloader import parse_arguments
from src.config import URLS_FILE
from src.misc.file_utils import (
    create_urls_file_backup,
    log_session_start,
    write_on_session_log,
)
from src.misc.general_utils import check_python_version, clear_terminal
from src.services.batch_utils import (
    coerce_url_entries,
    ensure_urls_file,
    mark_completed_urls_in_file,
    parse_urls_file,
    render_batch_summary,
    write_failed_urls_file,
)
from src.services.run_utils import (
    build_rate_limiter,
    inspect_urls,
    log_failed_urls,
    run_batch,
)

if TYPE_CHECKING:
    from argparse import Namespace

    from src.models import AlbumResult, UrlEntry


async def process_urls(
    urls: list[str | UrlEntry],
    args: Namespace,
) -> tuple[list[str], list[AlbumResult]]:
    """Validate and download items for a list of URLs or UrlEntry items."""
    entries = coerce_url_entries(urls)
    bunkr_status: dict[str, str] = {}

    if getattr(args, "dry_run", False):
        await inspect_urls(entries, bunkr_status, args)
        return [], []

    rate_limiter = build_rate_limiter(args)
    return await run_batch(entries, bunkr_status, args, rate_limiter)


async def main() -> None:
    """Run the script and process URLs sequentially album by album."""
    console = Console()
    clear_terminal()
    log_session_start()

    check_python_version()
    args = parse_arguments(batch=True)

    urls_file = getattr(args, "urls_file", None) or URLS_FILE
    try:
        existed = ensure_urls_file(urls_file)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        sys.exit(1)

    if not existed:
        console.print(
            f"[green]'{urls_file}' olusturuldu.[/green] "
            "Icine alt alta Bunkr URL'lerini ekleyip komutu tekrar calistirin.",
        )
        return

    entries, invalid_lines = parse_urls_file(urls_file)

    for line_num, raw_line in invalid_lines:
        msg = f"{urls_file} dosyasi {line_num}. satirdaki gecersiz URL atlandi: {raw_line}"
        console.print(f"[yellow]{msg}[/yellow]")
        write_on_session_log(msg)

    if not entries:
        console.print(
            f"[yellow]'{urls_file}' icinde indirilecek gecerli URL bulunamadi.[/yellow]\n"
            "Satir basina bir Bunkr URL'si ekleyin (ornek: https://bunkr.bz/a/ORkehm65).",
        )
        return

    create_urls_file_backup(urls_file)

    console.print(
        f"[cyan]'{urls_file}' dosyasindan {len(entries)} URL yuklendi. "
        "Sirasiyla indiriliyor...[/cyan]",
    )
    for idx, entry in enumerate(entries, start=1):
        cat_label = f" [{entry.category}]" if entry.category else ""
        console.print(f"  [dim]{idx:02d}.[/dim]{cat_label} {entry.url}")
    console.print()

    failed_urls, results = await process_urls(entries, args)

    if not getattr(args, "dry_run", False):
        render_batch_summary(results, console)
        failed_path = write_failed_urls_file(failed_urls)
        if failed_path:
            console.print(
                f"\n[yellow]Basarisiz veya eksik URL'ler '{failed_path}' dosyasina "
                "kaydedildi.[/yellow]",
            )

        if getattr(args, "mark_completed", False):
            completed_urls = {res.url for res in results if res.status == "completed"}
            marked = mark_completed_urls_in_file(urls_file, completed_urls)
            if marked:
                console.print(
                    f"[green]{marked} tamamlanan URL '{urls_file}' icinde [DONE] "
                    "olarak isaretlendi.[/green]",
                )

    if failed_urls:
        log_failed_urls(failed_urls)


if __name__ == "__main__":
    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        sys.exit(1)
