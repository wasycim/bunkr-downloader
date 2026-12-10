"""Batch URL file parsing, validation, state helpers, and summary reporting."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING

from rich.table import Table

from src.config import FAILED_URLS_FILE, URLS_FILE
from src.misc.file_utils import read_file, write_file
from src.misc.url_utils import is_valid_bunkr_url, normalize_url
from src.models import AlbumResult, UrlEntry

if TYPE_CHECKING:
    from rich.console import Console

DEFAULT_URLS_TEMPLATE = """\
# =====================================================================
# bunkr-final Toplu Indirme Listesi (URLs.txt)
# =====================================================================
# Asagiya indirmek istediginiz Bunkr album veya dosya linklerini alt alta yazin.
#
# Kullanim:
#   - Her satira bir URL yazin (bos satirlar ve # ile baslayan yorumlar yok sayilir).
#   - Sistem her albumu kendi baslik + ID klasorune sirayla ayiklayip indirir:
#       Downloads/<Album Adi> (<Album ID>)/
#   - Isterseniz [Klasor Adi] seklinde baslik acarak alt klasor olusturabilirsiniz:
#       Downloads/<Klasor Adi>/<Album Adi> (<Album ID>)/
#   - [] veya [default] yazarak tekrar ana Downloads klasorune donebilirsiniz.
#
# Ornekler (basindaki # isaretini kaldirip kendi linklerinizi ekleyin):
# [Favoriler]
# https://bunkr.bz/a/ORkehm65
#
# []
# https://bunkr.si/a/PUK068QE
# https://bunkr.fi/f/gBrv5f8tAGlGW
# =====================================================================
"""

_SECTION_RE = re.compile(r"^\[(.*)\]$")
_INLINE_COMMENT_RE = re.compile(r"\s+(?:#|//|;).*$")


def ensure_urls_file(urls_file: str | Path) -> bool:
    """Ensure the URLs file exists; auto-create default URLs.txt if missing.

    Returns:
        True if the file already existed and is ready to read, False if a fresh
        default template was just created.

    Raises:
        FileNotFoundError: If a non-default --urls-file path does not exist.

    """
    path = Path(urls_file)
    if path.is_file():
        return True

    default_path = Path(URLS_FILE)
    if path == default_path or path.resolve() == default_path.resolve():
        path.parent.mkdir(parents=True, exist_ok=True)
        write_file(str(path), DEFAULT_URLS_TEMPLATE)
        return False

    error_message = f"URLs file not found: {path}"
    raise FileNotFoundError(error_message)


def _strip_inline_comment(line: str) -> str:
    """Remove trailing whitespace-prefixed comments from a URL line."""
    return _INLINE_COMMENT_RE.sub("", line).strip()


def parse_urls_file(
    urls_file: str | Path,
) -> tuple[list[UrlEntry], list[tuple[int, str]]]:
    """Parse a .txt file of Bunkr URLs with optional [Category] headers.

    Preserves line order, deduplicates normalized URLs, ignores blank lines and
    comments, and collects invalid lines instead of aborting the batch.
    """
    entries: list[UrlEntry] = []
    invalid_lines: list[tuple[int, str]] = []
    seen_urls: set[str] = set()
    current_category: str | None = None

    for line_number, raw_line in enumerate(read_file(str(urls_file)), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith(("#", "//", ";")):
            continue

        section_match = _SECTION_RE.match(stripped)
        if section_match:
            header = section_match.group(1).strip()
            current_category = (
                None if not header or header.lower() == "default" else header
            )
            continue

        candidate = _strip_inline_comment(stripped)
        if not candidate:
            continue

        normalized = normalize_url(candidate)
        if not is_valid_bunkr_url(normalized):
            invalid_lines.append((line_number, raw_line.strip()))
            continue

        dedupe_key = normalized.rstrip("/")
        if dedupe_key in seen_urls:
            continue

        seen_urls.add(dedupe_key)
        entries.append(
            UrlEntry(
                url=normalized,
                category=current_category,
                line_number=line_number,
            ),
        )

    return entries, invalid_lines


def coerce_url_entries(urls: list[str | UrlEntry]) -> list[UrlEntry]:
    """Normalize a mixed list of raw URL strings or UrlEntry objects."""
    entries: list[UrlEntry] = []
    for item in urls:
        if isinstance(item, UrlEntry):
            entries.append(item)
        else:
            entries.append(UrlEntry(url=item))
    return entries


def write_failed_urls_file(
    failed_urls: list[str],
    output_path: str | Path = FAILED_URLS_FILE,
) -> Path | None:
    """Persist failed URLs to disk for quick retry, or clean up if none failed."""
    path = Path(output_path)
    if not failed_urls:
        if path.exists():
            try:
                path.unlink()
            except OSError:
                logging.warning("Could not remove stale %s", path)
        return None

    content = "\n".join([
        "# Failed URLs from the previous batch run. Retry with:",
        f"# python main.py -f {path.name}",
        *failed_urls,
        "",
    ])
    write_file(str(path), content)
    return path


def mark_completed_urls_in_file(
    urls_file: str | Path,
    completed_urls: set[str],
) -> int:
    """Comment out successfully completed URLs with '# [DONE]' in the URLs file."""
    if not completed_urls:
        return 0

    completed_keys = {url.rstrip("/") for url in completed_urls}
    lines = read_file(str(urls_file))
    updated_lines: list[str] = []
    marked_count = 0

    for raw_line in lines:
        stripped = raw_line.strip()
        if (
            not stripped
            or stripped.startswith(("#", "//", ";"))
            or _SECTION_RE.match(stripped)
        ):
            updated_lines.append(raw_line)
            continue

        candidate = _strip_inline_comment(stripped)
        normalized = normalize_url(candidate).rstrip("/") if candidate else ""
        if normalized in completed_keys:
            updated_lines.append(f"# [DONE] {raw_line}")
            marked_count += 1
        else:
            updated_lines.append(raw_line)

    if marked_count > 0:
        write_file(str(urls_file), "\n".join(updated_lines) + "\n")

    return marked_count


def render_batch_summary(results: list[AlbumResult], console: Console) -> None:
    """Print an album-by-album summary table at the end of a batch download."""
    if not results:
        return

    table = Table(title="Toplu Indirme Ozeti (Album Album)")
    table.add_column("#", justify="right", style="cyan")
    table.add_column("Album / ID", overflow="fold")
    table.add_column("Klasor", overflow="fold")
    table.add_column("Indirilen", justify="right", style="green")
    table.add_column("Atlanan", justify="right", style="yellow")
    table.add_column("Hata", justify="right", style="red")
    table.add_column("Durum")

    status_styles = {
        "completed": "[green]Tamamlandi[/green]",
        "partial": "[yellow]Kismi[/yellow]",
        "failed": "[red]Basarisiz[/red]",
        "unavailable": "[red]Erisilemedi[/red]",
        "invalid": "[red]Gecersiz URL[/red]",
    }

    for result in results:
        label = (
            f"{result.album_name} ({result.identifier})"
            if result.album_name and result.identifier
            else (result.album_name or result.identifier or result.url)
        )
        folder = result.download_path or "-"
        status_label = status_styles.get(result.status, result.status)
        table.add_row(
            str(result.index),
            label,
            folder,
            str(result.completed),
            str(result.skipped),
            str(result.failed),
            status_label,
        )

    console.print()
    console.print(table)
