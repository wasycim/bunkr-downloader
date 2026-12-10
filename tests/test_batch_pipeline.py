"""Automated unit and integration tests for BunkrDownloader batch pipeline."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bs4 import BeautifulSoup

from downloader import resolve_album_items
from main import process_urls
from src.config import apply_config_file_defaults
from src.crawlers.crawler_utils import extract_all_album_item_pages
from src.enums import CompletedReason, SkippedReason, TaskResult, UrlType
from src.managers.live_manager import initialize_managers
from src.misc.args_utils import parse_arguments
from src.misc.file_utils import (
    create_download_directory,
    create_urls_file_backup,
    get_media_category,
    resolve_item_file_path,
    sanitize_directory_name,
)
from src.misc.url_utils import (
    add_https_prefix,
    get_album_name,
    get_identifier,
    is_valid_bunkr_url,
    resolve_url_type,
)
from src.models import UrlInfo
from src.services.batch_utils import (
    ensure_urls_file,
    mark_completed_urls_in_file,
    parse_urls_file,
    write_failed_urls_file,
)


class BatchParserAndUtilsTests(unittest.TestCase):
    """Test URL file parsing, folder sanitization, config, and CLI parsing."""

    def test_parse_urls_file_handles_categories_comments_dedupe_and_invalid(self) -> None:
        """Verify TXT parsing ignores comments, tracks [Category], and deduplicates."""
        content = (
            "\ufeff# Header comment\n"
            "\n"
            "[Favoriler]\n"
            "https://bunkr.bz/a/ORkehm65  # inline note\n"
            "http://bunkr.bz/a/ORkehm65/?page=2\n"
            "bunkr.si/a/PUK068QE\n"
            "\n"
            "[]\n"
            "https://bunkr.fi/f/gBrv5f8tAGlGW\n"
            "not a valid bunkr url\n"
            "https://example.com/nope\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            txt_path = Path(tmpdir) / "urls.txt"
            txt_path.write_text(content, encoding="utf-8")

            entries, invalid = parse_urls_file(txt_path)

        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0].url, "https://bunkr.bz/a/ORkehm65")
        self.assertEqual(entries[0].category, "Favoriler")
        self.assertEqual(entries[1].url, "https://bunkr.si/a/PUK068QE")
        self.assertEqual(entries[1].category, "Favoriler")
        self.assertEqual(entries[2].url, "https://bunkr.fi/f/gBrv5f8tAGlGW")
        self.assertIsNone(entries[2].category)

        self.assertEqual(len(invalid), 2)
        self.assertEqual(invalid[0][1], "not a valid bunkr url")

    def test_ensure_urls_file_missing_custom_raises(self) -> None:
        """Ensure missing custom URLs file raises FileNotFoundError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = Path(tmpdir) / "missing.txt"
            with self.assertRaises(FileNotFoundError):
                ensure_urls_file(missing)

    def test_mark_completed_and_failed_urls_files(self) -> None:
        """Verify completed marking and failed_urls.txt lifecycle."""
        with tempfile.TemporaryDirectory() as tmpdir:
            urls_path = Path(tmpdir) / "URLs.txt"
            urls_path.write_text(
                "[Set1]\nhttps://bunkr.bz/a/AAA111\nhttps://bunkr.bz/a/BBB222\n",
                encoding="utf-8",
            )
            marked = mark_completed_urls_in_file(
                urls_path,
                {"https://bunkr.bz/a/AAA111"},
            )
            self.assertEqual(marked, 1)
            updated = urls_path.read_text(encoding="utf-8")
            self.assertIn("# [DONE] https://bunkr.bz/a/AAA111", updated)
            self.assertIn("https://bunkr.bz/a/BBB222", updated)

            failed_file = Path(tmpdir) / "failed_urls.txt"
            write_failed_urls_file(["https://bunkr.bz/a/BBB222"], failed_file)
            self.assertTrue(failed_file.is_file())
            self.assertIn("https://bunkr.bz/a/BBB222", failed_file.read_text(encoding="utf-8"))

            write_failed_urls_file([], failed_file)
            self.assertFalse(failed_file.exists())

    def test_url_utils_fixes(self) -> None:
        """Verify scheme fixing, non-exiting validation, and identifier resolution."""
        self.assertEqual(
            add_https_prefix("http://bunkr.bz/a/ORkehm65"),
            "https://bunkr.bz/a/ORkehm65",
        )
        self.assertEqual(
            resolve_url_type("https://bunkr.bz/a/ORkehm65?foo=bar"),
            UrlType.ALBUM,
        )
        self.assertEqual(
            resolve_url_type("https://bunkr.fi/f/gBrv5f8tAGlGW"),
            UrlType.MEDIA,
        )
        with self.assertRaises(ValueError):
            resolve_url_type("https://bunkr.bz/invalid")

        self.assertFalse(is_valid_bunkr_url("https://bunkr.bz/invalid"))
        self.assertEqual(
            get_identifier("https://bunkr.fi/f/my%20video.mp4"),
            "my video.mp4",
        )

    def test_get_album_name_fallbacks(self) -> None:
        """Verify primary and fallback album title extraction."""
        primary_html = (
            '<div class="text-subs font-semibold flex text-base sm:text-lg">'
            "<h1>Türkçe Albüm &amp; Test</h1></div>"
        )
        soup1 = BeautifulSoup(primary_html, "html.parser")
        self.assertEqual(get_album_name(soup1), "Türkçe Albüm & Test")

        fallback_html = (
            '<html><head><meta property="og:title" content="Sample Set | Bunkr"></head>'
            "<body></body></html>"
        )
        soup2 = BeautifulSoup(fallback_html, "html.parser")
        self.assertEqual(get_album_name(soup2), "Sample Set")

    def test_directory_and_media_sorting_paths(self) -> None:
        """Verify folder creation, category nesting, and sort_by_type routing."""
        if os.name == "nt":
            self.assertEqual(sanitize_directory_name("Test:Name... "), "Test_Name")
            self.assertEqual(sanitize_directory_name("CON"), "_CON")

        self.assertEqual(get_media_category("clip.MP4"), "Videos")
        self.assertEqual(get_media_category("photo.webp"), "Images")
        self.assertEqual(get_media_category("pack.zip"), "Archives")
        self.assertEqual(get_media_category("notes.txt"), "Other")

        with tempfile.TemporaryDirectory() as tmpdir:
            album_dir = create_download_directory(
                "Album One (ID1)",
                custom_path=tmpdir,
                category="Kategori:1",
            )
            self.assertTrue(Path(album_dir).is_dir())
            self.assertIn("Kategori_1", album_dir)
            sorted_path = resolve_item_file_path(
                album_dir,
                "video.mp4",
                sort_by_type=True,
            )
            self.assertEqual(sorted_path, Path(album_dir) / "Videos" / "video.mp4")

    def test_backup_missing_urls_file_does_not_crash(self) -> None:
        """Backup helper returns None cleanly when file does not exist."""
        with tempfile.TemporaryDirectory() as tmpdir:
            self.assertIsNone(create_urls_file_backup(Path(tmpdir) / "nope.txt"))

    def test_config_and_batch_args_precedence(self) -> None:
        """Verify bunkr.toml defaults apply and CLI flags override TOML."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = Path(tmpdir) / "custom.toml"
            cfg.write_text(
                'urls_file = "from_toml.txt"\n'
                "clean_name = true\n"
                "sort_by_type = true\n"
                "max_retries = 8\n",
                encoding="utf-8",
            )
            with patch.object(
                sys,
                "argv",
                ["main.py", "--config", str(cfg), "--max-retries", "2"],
            ):
                args = parse_arguments(batch=True)

            self.assertEqual(args.urls_file, "from_toml.txt")
            self.assertTrue(args.clean_name)
            self.assertTrue(args.sort_by_type)
            self.assertEqual(args.max_retries, 2)

            # Positional file overrides TOML urls_file too
            with patch.object(
                sys,
                "argv",
                ["main.py", "override.txt", "--config", str(cfg)],
            ):
                args2 = parse_arguments(batch=True)
            self.assertEqual(args2.urls_file, "override.txt")
            apply_config_file_defaults(args2)


class BatchExecutionIntegrationTests(unittest.IsolatedAsyncioTestCase):
    """Integration tests mocking network I/O to verify sequential album downloads."""

    async def test_progress_manager_does_not_double_advance_and_prunes(self) -> None:
        """Ensure repeated 100% updates advance overall bar only once."""
        live_manager = initialize_managers(disable_ui=True)
        live_manager.add_overall_task("Album A", 2)
        t1 = live_manager.add_task(0)
        t2 = live_manager.add_task(1)

        live_manager.update_task(t1, completed=100, visible=False)
        live_manager.update_task(t1, completed=100, visible=False)
        live_manager.update_task(t2, completed=100, visible=False)

        overall_id = live_manager.progress_manager.current_overall_task_id
        overall_task = live_manager.progress_manager._get_overall_task(overall_id)  # noqa: SLF001
        self.assertEqual(overall_task.completed, 2)

        live_manager.add_overall_task("Album B", 1)
        self.assertEqual(len(live_manager.progress_manager.task_progress.tasks), 0)

    async def test_summary_snapshot_delta(self) -> None:
        """Verify SummaryManager snapshot and delta track per-album counts."""
        live_manager = initialize_managers(disable_ui=True)
        before = live_manager.summary_snapshot()
        live_manager.update_summary(CompletedReason.DOWNLOAD_SUCCESS)
        live_manager.update_summary(SkippedReason.ALREADY_DOWNLOADED)
        delta = live_manager.summary_delta(before)
        self.assertEqual(delta[TaskResult.COMPLETED], 1)
        self.assertEqual(delta[TaskResult.SKIPPED], 1)
        self.assertEqual(delta[TaskResult.FAILED], 0)

    async def test_sequential_batch_creates_album_folders_and_sorts(self) -> None:
        """Verify process_urls runs sequentially, creates album folders, and persists state."""
        album1_html = """
        <html><body>
          <div class="text-subs font-semibold flex text-base sm:text-lg">
            <h1>İlk Albüm</h1>
          </div>
          <a class="after:absolute after:z-10 after:inset-0" href="/f/item1"></a>
          <a class="after:absolute after:z-10 after:inset-0" href="/f/item2"></a>
        </body></html>
        """
        album2_html = """
        <html><body>
          <div class="text-subs font-semibold flex text-base sm:text-lg">
            <h1>İkinci Albüm</h1>
          </div>
          <a class="after:absolute after:z-10 after:inset-0" href="/f/item3"></a>
        </body></html>
        """
        item_soups = {
            "https://bunkr.bz/f/item1": BeautifulSoup(
                '<h1 class="text-subs font-semibold text-base sm:text-lg truncate">clip.mp4</h1>',
                "html.parser",
            ),
            "https://bunkr.bz/f/item2": BeautifulSoup(
                '<h1 class="text-subs font-semibold text-base sm:text-lg truncate">pic.jpg</h1>',
                "html.parser",
            ),
            "https://bunkr.bz/f/item3": BeautifulSoup(
                '<h1 class="text-subs font-semibold text-base sm:text-lg truncate">doc.zip</h1>',
                "html.parser",
            ),
        }

        async def fake_fetch_with_url(url: str, retries: int = 5):
            if "ALB1" in url:
                return BeautifulSoup(album1_html, "html.parser"), url
            if "ALB2" in url:
                return BeautifulSoup(album2_html, "html.parser"), url
            return item_soups.get(url), url

        async def fake_fetch(url: str, retries: int = 5):
            soup, _ = await fake_fetch_with_url(url, retries=retries)
            return soup

        async def fake_download_info(item_url: str, item_soup, *, clean_name: bool):
            name = item_soup.find("h1").get_text(strip=True)
            return f"https://cdn.example/{name}", name, None

        def fake_media_download(self) -> bool:
            target = resolve_item_file_path(
                self.session_info.download_path,
                self.download_info.filename,
                sort_by_type=bool(getattr(self.session_info.args, "sort_by_type", False)),
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"ok")
            self.live_manager.update_task(self.download_info.task, completed=100, visible=False)
            self.live_manager.update_summary(CompletedReason.DOWNLOAD_SUCCESS)
            return False

        with tempfile.TemporaryDirectory() as tmpdir:
            urls_txt = Path(tmpdir) / "URLs.txt"
            urls_txt.write_text(
                "[Grup A]\nhttps://bunkr.bz/a/ALB1\n\n[]\nhttps://bunkr.bz/a/ALB2\n",
                encoding="utf-8",
            )
            entries, _ = parse_urls_file(urls_txt)
            args = SimpleNamespace(
                custom_path=tmpdir,
                no_download_folder=False,
                no_album_folder=False,
                disable_ui=True,
                disable_disk_check=True,
                disable_server_check=True,
                clean_name=True,
                sort_by_type=True,
                refresh=False,
                max_retries=1,
                connections=1,
                rate_limit=None,
                dry_run=False,
                max_concurrent_urls=1,
                ignore=None,
                include=None,
            )

            with (
                patch("downloader.fetch_page_with_url", side_effect=fake_fetch_with_url),
                patch("src.downloaders.album_downloader.fetch_page", side_effect=fake_fetch),
                patch("src.downloaders.album_downloader.get_download_info", side_effect=fake_download_info),
                patch("src.downloaders.media_downloader.MediaDownloader.download", new=fake_media_download),
            ):
                failed_urls, results = await process_urls(entries, args)

            self.assertEqual(failed_urls, [])
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0].status, "completed")
            self.assertEqual(results[0].completed, 2)
            self.assertEqual(results[1].status, "completed")
            self.assertEqual(results[1].completed, 1)

            alb1_dir = Path(tmpdir) / "Downloads" / "Grup A" / "İlk Albüm (ALB1)"
            alb2_dir = Path(tmpdir) / "Downloads" / "İkinci Albüm (ALB2)"
            self.assertTrue((alb1_dir / "Videos" / "clip.mp4").is_file())
            self.assertTrue((alb1_dir / "Images" / "pic.jpg").is_file())
            self.assertTrue((alb2_dir / "Archives" / "doc.zip").is_file())
            self.assertTrue((alb1_dir / ".bunkr_state.json").is_file())

            # Re-run to verify cached state skips without re-downloading
            with (
                patch("downloader.fetch_page_with_url", side_effect=fake_fetch_with_url),
                patch("src.downloaders.album_downloader.fetch_page", side_effect=fake_fetch),
            ):
                failed_urls_2, results_2 = await process_urls(entries, args)

            self.assertEqual(failed_urls_2, [])
            self.assertEqual(results_2[0].skipped, 2)
            self.assertEqual(results_2[1].skipped, 1)

            # Verify resolve_album_items refresh=True preserves cached_items
            soup_alb1 = BeautifulSoup(album1_html, "html.parser")
            url_info = UrlInfo(url="https://bunkr.bz/a/ALB1", url_type=UrlType.ALBUM, soup=soup_alb1)
            pages, cached, _ = await resolve_album_items(
                url_info,
                str(alb1_dir),
                "ALB1",
                refresh=True,
            )
            self.assertEqual(len(pages), 2)
            self.assertEqual(len(cached), 2)

    async def test_failed_item_fetch_does_not_abort_album_or_batch(self) -> None:
        """Ensure one unfetchable item marks that item failed without aborting the batch."""
        album_html = """
        <html><body>
          <div class="text-subs font-semibold flex text-base sm:text-lg">
            <h1>Partial Album</h1>
          </div>
          <a class="after:absolute after:z-10 after:inset-0" href="/f/ok_item"></a>
          <a class="after:absolute after:z-10 after:inset-0" href="/f/dead_item"></a>
        </body></html>
        """
        next_album_html = """
        <html><body>
          <div class="text-subs font-semibold flex text-base sm:text-lg">
            <h1>Next Album</h1>
          </div>
          <a class="after:absolute after:z-10 after:inset-0" href="/f/next_ok"></a>
        </body></html>
        """

        async def fake_fetch_with_url(url: str, retries: int = 5):
            if "PART1" in url:
                return BeautifulSoup(album_html, "html.parser"), url
            if "NEXT2" in url:
                return BeautifulSoup(next_album_html, "html.parser"), url
            if "ok_item" in url or "next_ok" in url:
                return BeautifulSoup(
                    '<h1 class="text-subs font-semibold text-base sm:text-lg truncate">good.mp4</h1>',
                    "html.parser",
                ), url
            return None, url

        async def fake_fetch(url: str, retries: int = 5):
            soup, _ = await fake_fetch_with_url(url, retries=retries)
            return soup

        async def fake_download_info(item_url: str, item_soup, *, clean_name: bool):
            name = item_soup.find("h1").get_text(strip=True)
            return f"https://cdn.example/{name}", name, None

        def fake_media_download(self) -> bool:
            target = resolve_item_file_path(
                self.session_info.download_path,
                self.download_info.filename,
                sort_by_type=False,
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"ok")
            self.live_manager.update_task(self.download_info.task, completed=100, visible=False)
            self.live_manager.update_summary(CompletedReason.DOWNLOAD_SUCCESS)
            return False

        with tempfile.TemporaryDirectory() as tmpdir:
            urls_txt = Path(tmpdir) / "URLs.txt"
            urls_txt.write_text(
                "https://bunkr.bz/a/PART1\nhttps://bunkr.bz/a/NEXT2\n",
                encoding="utf-8",
            )
            entries, _ = parse_urls_file(urls_txt)
            args = SimpleNamespace(
                custom_path=tmpdir,
                no_download_folder=False,
                no_album_folder=False,
                disable_ui=True,
                disable_disk_check=True,
                disable_server_check=True,
                clean_name=True,
                sort_by_type=False,
                refresh=False,
                max_retries=1,
                connections=1,
                rate_limit=None,
                dry_run=False,
                max_concurrent_urls=1,
                ignore=None,
                include=None,
            )

            with (
                patch("downloader.fetch_page_with_url", side_effect=fake_fetch_with_url),
                patch("src.downloaders.album_downloader.fetch_page", side_effect=fake_fetch),
                patch("src.downloaders.album_downloader.asyncio.sleep", new=AsyncMock()),
                patch("src.downloaders.album_downloader.get_download_info", side_effect=fake_download_info),
                patch("src.downloaders.media_downloader.MediaDownloader.download", new=fake_media_download),
            ):
                failed_urls, results = await process_urls(entries, args)

            self.assertEqual(failed_urls, ["https://bunkr.bz/a/PART1"])
            self.assertEqual(results[0].status, "partial")
            self.assertEqual(results[0].completed, 1)
            self.assertEqual(results[0].failed, 1)
            self.assertEqual(results[1].status, "completed")
            self.assertEqual(results[1].completed, 1)
            self.assertTrue(
                (Path(tmpdir) / "Downloads" / "Next Album (NEXT2)" / "good.mp4").is_file(),
            )

    async def test_concurrent_pagination_crawl_progress_and_resilience(self) -> None:
        """Verify multi-page crawling runs concurrently, reports progress, and tolerates a missing page."""
        page1 = BeautifulSoup(
            '<nav class="pagination">1 2 3</nav>'
            '<a class="after:absolute after:z-10 after:inset-0" href="/f/a1"></a>',
            "html.parser",
        )
        page2 = BeautifulSoup(
            '<a class="after:absolute after:z-10 after:inset-0" href="/f/a2"></a>',
            "html.parser",
        )
        progress_events: list[tuple[int, int, int]] = []

        async def fake_fetch(url: str, retries: int = 5):
            if "page=2" in url:
                return page2
            return None

        with patch("src.crawlers.crawler_utils.fetch_page", side_effect=fake_fetch):
            pages, _ = await extract_all_album_item_pages(
                page1,
                "https://bunkr.bz",
                "https://bunkr.bz/a/TEST",
                on_progress=lambda done, total, count: progress_events.append(
                    (done, total, count),
                ),
            )

        self.assertEqual(pages, ["https://bunkr.bz/f/a1", "https://bunkr.bz/f/a2"])
        self.assertGreaterEqual(len(progress_events), 2)
        self.assertEqual(progress_events[-1][0], 3)
        self.assertEqual(progress_events[-1][1], 3)

    async def test_batch_progress_keeps_queue_bar_across_many_albums(self) -> None:
        """Ensure batch queue bar stays intact across >6 albums and crawl tasks clean up."""
        lm = initialize_managers(disable_ui=True)
        lm.init_batch(8)
        for i in range(1, 9):
            lm.add_overall_task(f"[{i}/8] Album {i}", 1)
            t = lm.add_task(0)
            lm.update_task(t, completed=100, visible=False)
            lm.advance_batch(i)

        batch_task_id = lm.progress_manager.batch_task_id
        self.assertIsNotNone(batch_task_id)
        batch_task = lm.progress_manager._get_overall_task(batch_task_id)  # noqa: SLF001
        self.assertIsNotNone(batch_task)
        self.assertEqual(batch_task.completed, 8)
        self.assertEqual(batch_task.total, 8)


if __name__ == "__main__":
    unittest.main()
