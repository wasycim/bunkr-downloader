"""Module that provides functionality for managing and displaying live updates.

It combines a progress table and a logger table into a real-time display, allowing
dynamic updates of both tables. The `LiveManager` class handles the integration and
refresh of the live view, plus permanent scrollback lines for batch progress.
"""

from __future__ import annotations

import datetime
import shutil
import time
from contextlib import nullcontext
from typing import TYPE_CHECKING

from rich.align import Align
from rich.console import Console, Group
from rich.live import Live
from rich.text import Text

from src.config import REFRESH_PER_SECOND
from src.enums import TASK_REASON_MAPPING, TaskResult
from src.version import get_version_string

from .log_manager import LoggerTable
from .progress_manager import ProgressManager
from .summary_manager import SummaryManager

if TYPE_CHECKING:
    from enum import IntEnum

    from rich.progress import TaskID


class _LiveView:
    """Dynamic Rich renderable so 10 FPS refreshes always reflect latest state."""

    def __init__(self, manager: LiveManager) -> None:
        self._manager = manager

    def __rich__(self) -> Group:
        return self._manager._render_live_view()  # noqa: SLF001


class LiveManager:
    """Manage a live display that combines a progress table and a logger table."""

    def __init__(
        self,
        progress_manager: ProgressManager,
        logger_table: LoggerTable,
        summary_manager: SummaryManager,
        *,
        disable_ui: bool = False,
    ) -> None:
        """Initialize the progress manager and logger, and set up the live view."""
        self.progress_manager = progress_manager
        self.logger_table = logger_table
        self.summary_manager = summary_manager
        self.disable_ui = disable_ui
        self.batch_total = 0
        self.batch_completed = 0
        self.start_time = time.time()
        self._plain_console = Console()
        self.live = (
            Live(_LiveView(self), refresh_per_second=REFRESH_PER_SECOND)
            if not self.disable_ui
            else nullcontext()
        )
        self.update_log(
            event="Baslatildi",
            details="Indirme oturumu baslatildi.",
        )

    def init_batch(self, total_albums: int) -> None:
        """Initialize batch-level tracking in the UI."""
        self.batch_total = total_albums
        self.batch_completed = 0
        self.progress_manager.init_batch(total_albums)

    def advance_batch(self, completed_albums: int) -> None:
        """Update batch-level completed album count in the UI."""
        self.batch_completed = completed_albums
        self.progress_manager.advance_batch(completed_albums, self.batch_total)

    def print_line(self, message: str) -> None:
        """Print a permanent line into CMD scrollback above the live dashboard."""
        if not self.disable_ui:
            self.live.console.print(message)
        else:
            self._plain_console.print(message)

    def start_crawl_task(self, label: str, total_pages: int) -> TaskID | None:
        """Show a page-crawling progress bar while resolving multi-page albums."""
        if self.disable_ui or total_pages <= 1:
            return None

        return self.progress_manager.start_crawl_task(label, total_pages)

    def update_crawl_task(
        self,
        task_id: TaskID | None,
        label: str,
        completed_pages: int,
        total_pages: int,
        items_found: int,
    ) -> None:
        """Update the page-crawling progress bar."""
        if task_id is None or self.disable_ui:
            return

        self.progress_manager.update_crawl_task(
            task_id,
            label,
            completed_pages,
            total_pages,
            items_found,
        )

    def finish_crawl_task(self, task_id: TaskID | None) -> None:
        """Remove the page-crawling progress bar once crawling completes."""
        if task_id is None or self.disable_ui:
            return

        self.progress_manager.finish_crawl_task(task_id)

    def add_overall_task(self, description: str, num_tasks: int) -> None:
        """Call ProgressManager to add an overall task."""
        self.progress_manager.add_overall_task(description, num_tasks)

    def add_task(self, current_task: int = 0, total: int = 100) -> int:
        """Call ProgressManager to add an individual task."""
        return self.progress_manager.add_task(current_task, total)

    def update_task(
        self,
        task_id: int,
        completed: int | None = None,
        advance: int = 0,
        *,
        visible: bool = True,
    ) -> None:
        """Call ProgressManager to update an individual task."""
        self.progress_manager.update_task(task_id, completed, advance, visible=visible)

    def update_log(self, *, event: str, details: str) -> None:
        """Log an event and refresh the live display."""
        self.logger_table.log(event, details, disable_ui=self.disable_ui)
        if not self.disable_ui:
            self.live.refresh()

    def update_summary(self, task_reason: IntEnum) -> None:
        """Update the task summary based on the given reason."""
        self.summary_manager.update_result(task_reason)

    def summary_snapshot(self) -> dict[TaskResult, int]:
        """Return a snapshot of current summary counts."""
        return self.summary_manager.snapshot()

    def summary_delta(self, before: dict[TaskResult, int]) -> dict[TaskResult, int]:
        """Return count increases since a previous summary snapshot."""
        return self.summary_manager.delta_since(before)

    def start(self) -> None:
        """Start the live display."""
        if not self.disable_ui:
            self.live.start()

    def stop(self) -> None:
        """Stop the live display, log the execution time and a summary of results."""
        execution_time = self._compute_execution_time()

        self.update_log(
            event="Tamamlandi",
            details="Tum indirme islemleri bitti.\n"
            f"Gecen sure: {execution_time}",
        )
        self._log_results_summary()

        if not self.disable_ui:
            self.live.stop()

    # Private methods
    def _render_live_view(self) -> Group:
        """Render the combined live view of the progress table and the logger table."""
        terminal_width, _ = shutil.get_terminal_size()
        completed_files = self.summary_manager.get_result_count(TaskResult.COMPLETED)
        skipped_files = self.summary_manager.get_result_count(TaskResult.SKIPPED)
        failed_files = self.summary_manager.get_result_count(TaskResult.FAILED)
        elapsed = self._compute_short_elapsed()

        batch_segment = (
            f" | Kuyruk: {self.batch_completed}/{self.batch_total}"
            if self.batch_total > 0
            else ""
        )
        footer_text = Text(
            f"{get_version_string()}{batch_segment} | Sure: {elapsed} | "
            f"Indirilen: {completed_files} | Atlanan: {skipped_files} | Hata: {failed_files}",
            style="dim",
        )
        footer = Align.left(footer_text)
        return Group(
            self.progress_manager.create_progress_table(),
            self.logger_table.render_log_panel(panel_width=terminal_width),
            footer,
        )

    def _compute_short_elapsed(self) -> str:
        """Format elapsed time compactly as HH:MM:SS."""
        seconds = int(time.time() - self.start_time)
        hours, rem = divmod(seconds, 3600)
        minutes, secs = divmod(rem, 60)
        return f"{hours:02}:{minutes:02}:{secs:02}"

    def _compute_execution_time(self) -> str:
        """Compute and format the execution time of the script."""
        execution_time = time.time() - self.start_time
        time_delta = datetime.timedelta(seconds=execution_time)

        hours = time_delta.seconds // 3600
        minutes = (time_delta.seconds % 3600) // 60
        seconds = time_delta.seconds % 60
        return f"{hours:02} sa {minutes:02} dk {seconds:02} sn"

    def _log_results_summary(self) -> None:
        """Log task results with the corresponding task reason."""
        result_labels = {
            TaskResult.COMPLETED: "Indirilen",
            TaskResult.FAILED: "Basarisiz",
            TaskResult.SKIPPED: "Atlanan",
        }
        reason_labels = {
            "ALREADY_DOWNLOADED": "Zaten indirilmis",
            "IGNORE_LIST": "Ignore listesi",
            "INCLUDE_LIST": "Include listesi",
            "DOMAIN_OFFLINE": "Sunucu cevrimdisi",
            "SERVICE_UNAVAILABLE": "Erisilemedi",
            "MAX_RETRIES_REACHED": "Maksimum deneme asildi",
            "DOWNLOAD_SUCCESS": "Basarili",
        }
        max_stat_len = max(len(label) for label in result_labels.values())
        details = []

        def log_reason(task_result: TaskResult, reason_class: type[IntEnum]) -> None:
            for reason in reason_class:
                num_results = self.summary_manager.get_result_count(task_result, reason)
                if num_results > 0:
                    reason_name = reason_labels.get(
                        reason.name,
                        reason.name.replace("_", " ").capitalize(),
                    )
                    details.append(f"- {reason_name}: {num_results}")

        for task_result in TaskResult:
            num_results = self.summary_manager.get_result_count(task_result)
            result_name = result_labels.get(task_result, task_result.name.capitalize())
            details.append(f"{result_name:<{max_stat_len}}: {num_results}")

            if task_result in TASK_REASON_MAPPING:
                reason_class = TASK_REASON_MAPPING[task_result]
                if len(reason_class) > 1:
                    log_reason(task_result, reason_class)

        self.update_log(event="Ozet", details="\n".join(details))


def initialize_managers(*, disable_ui: bool = False) -> LiveManager:
    """Initialize and return the managers for progress tracking and logging."""
    progress_manager = ProgressManager(task_name="Album", item_description="Dosya")
    logger_table = LoggerTable()
    summary_manager = SummaryManager()
    return LiveManager(
        progress_manager,
        logger_table,
        summary_manager,
        disable_ui=disable_ui,
    )
