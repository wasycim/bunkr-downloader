"""Provide a `ProgressManager` class for tracking and displaying the progress of tasks.

It uses the Rich library to create dynamic, formatted progress bars and tables for
monitoring task completion.
"""

from __future__ import annotations

import shutil
import threading

from rich.panel import Panel
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeRemainingColumn,
)
from rich.table import Column, Table

from src.config import PROGRESS_COLUMNS_SEPARATOR, PROGRESS_MANAGER_COLORS
from src.models import ProgressConfig


class ProgressManager:
    """Manage and track the progress of batch queues, albums, and individual files.

    Displays individual progress bars for active files/crawls alongside an overall
    queue & album progress panel.
    """

    def __init__(self, task_name: str, item_description: str) -> None:
        """Initialize a progress tracking system for a specific task."""
        self.config = ProgressConfig(task_name, item_description)
        self.overall_progress = self._create_progress_bar(show_counts=True)
        self.task_progress = self._create_progress_bar(show_time=True)
        self.num_tasks = 0

        self.batch_task_id: TaskID | None = None
        self.current_overall_task_id: TaskID | None = None
        self._buffered_overall_task_ids: set[TaskID] = set()
        self._completed_task_ids: set[TaskID] = set()
        self._lock = threading.Lock()

    def get_panel_width(self, min_panel_width: int = 30) -> int:
        """Return the half-terminal panel width."""
        terminal_width, _ = shutil.get_terminal_size()
        return max(min_panel_width, terminal_width // 2)

    def init_batch(self, total_albums: int) -> None:
        """Create a persistent batch queue progress bar at the top of Overall Progress."""
        if total_albums <= 0:
            return

        with self._lock:
            if self.batch_task_id is None:
                self.batch_task_id = self.overall_progress.add_task(
                    f"[bold cyan]Kuyruk (0/{total_albums} Album)",
                    total=total_albums,
                    completed=0,
                )
            else:
                self.overall_progress.update(
                    self.batch_task_id,
                    description=f"[bold cyan]Kuyruk (0/{total_albums} Album)",
                    total=total_albums,
                    completed=0,
                )

    def advance_batch(self, completed_albums: int, total_albums: int) -> None:
        """Update the persistent batch queue progress bar."""
        if self.batch_task_id is None:
            return

        with self._lock:
            self.overall_progress.update(
                self.batch_task_id,
                description=f"[bold cyan]Kuyruk ({completed_albums}/{total_albums} Album)",
                completed=completed_albums,
            )

    def add_overall_task(self, description: str, num_tasks: int) -> None:
        """Add an overall progress task with a given description and total tasks."""
        with self._lock:
            self._prune_completed_tasks()
            self.num_tasks = num_tasks
            overall_description = self._adjust_description(description)
            self.current_overall_task_id = self.overall_progress.add_task(
                f"[{self.config.color}]{overall_description}",
                total=num_tasks,
                completed=0,
            )

    def start_crawl_task(self, label: str, total_pages: int) -> TaskID:
        """Add a visible page-crawling progress bar in the Album Progress panel."""
        with self._lock:
            short_label = self._adjust_description(label, max_length=20)
            return self.task_progress.add_task(
                f"[yellow]Taraniyor: {short_label} (1/{total_pages} sayfa)",
                total=max(total_pages, 1),
                completed=1,
            )

    def update_crawl_task(
        self,
        task_id: TaskID,
        label: str,
        completed_pages: int,
        total_pages: int,
        items_found: int,
    ) -> None:
        """Update the page-crawling progress bar."""
        with self._lock:
            short_label = self._adjust_description(label, max_length=18)
            self.task_progress.update(
                task_id,
                description=(
                    f"[yellow]Taraniyor: {short_label} "
                    f"({completed_pages}/{total_pages}, {items_found} dosya)"
                ),
                completed=completed_pages,
            )

    def finish_crawl_task(self, task_id: TaskID) -> None:
        """Remove a finished page-crawling progress bar cleanly."""
        with self._lock:
            if self._get_task(self.task_progress, task_id) is not None:
                self.task_progress.remove_task(task_id)

    def add_task(self, current_task: int = 0, total: int = 100) -> int:
        """Add an individual task to the task progress bar."""
        with self._lock:
            task_description = (
                f"[{self.config.color}]{self.config.item_description} "
                f"{current_task + 1}/{self.num_tasks}"
            )
            return self.task_progress.add_task(task_description, total=total)

    def update_task(
        self,
        task_id: int,
        completed: int | None = None,
        advance: int = 0,
        *,
        visible: bool = True,
    ) -> None:
        """Update the progress of an individual task and the overall progress."""
        with self._lock:
            if self._get_task(self.task_progress, task_id) is None:
                return

            self.task_progress.update(
                task_id,
                completed=completed if completed is not None else None,
                advance=advance if completed is None else None,
                visible=visible,
            )
            self._update_overall_task(task_id)

    def create_progress_table(self, min_panel_width: int = 30) -> Table:
        """Create a formatted progress table for tracking the download."""
        panel_width = self.get_panel_width(min_panel_width=min_panel_width)
        progress_table = Table.grid(expand=True)
        progress_table.add_row(
            Panel(
                self.overall_progress,
                title=f"[bold {self.config.color}]Genel Ilerleme",
                border_style=PROGRESS_MANAGER_COLORS["overall_border_color"],
                padding=(0, 1),
                width=panel_width,
            ),
            Panel(
                self.task_progress,
                title=f"[bold {self.config.color}]{self.config.task_name} Ilerlemesi",
                border_style=PROGRESS_MANAGER_COLORS["task_border_color"],
                padding=(0, 1),
                width=panel_width,
            ),
        )
        return progress_table

    # Private methods
    def _update_overall_task(self, task_id: int) -> None:
        """Advance the overall progress bar and clean up finished tasks."""
        overall_task_id = self.current_overall_task_id
        if overall_task_id is None:
            return

        current_overall_task = self._get_overall_task(overall_task_id)
        if current_overall_task is None:
            self.current_overall_task_id = None
            return

        task = self._get_task(self.task_progress, task_id)
        if task is not None and task.finished and task_id not in self._completed_task_ids:
            self._completed_task_ids.add(task_id)
            self.overall_progress.advance(overall_task_id)
            self.task_progress.update(task_id, visible=False)
            if len(self._completed_task_ids) >= 50:
                self._prune_completed_tasks()
            current_overall_task = self._get_overall_task(overall_task_id)

        if (
            current_overall_task is not None
            and current_overall_task.finished
            and overall_task_id not in self._buffered_overall_task_ids
            and overall_task_id != self.batch_task_id
        ):
            self._buffered_overall_task_ids.add(overall_task_id)
            self.config.overall_buffer.append(current_overall_task)

        self._cleanup_completed_overall_tasks()

    def _prune_completed_tasks(self) -> None:
        """Remove finished hidden file tasks to keep UI rendering fast."""
        for task in list(self.task_progress.tasks):
            if task.finished and not task.visible:
                self.task_progress.remove_task(task.id)
                self._completed_task_ids.discard(task.id)

    def _get_task(self, progress: Progress, task_id: TaskID):  # noqa: ANN202
        """Look up a task by id in the given Progress bar, returning None if missing."""
        return next(
            (task for task in progress.tasks if task.id == task_id),
            None,
        )

    def _get_overall_task(self, task_id: TaskID):  # noqa: ANN202
        """Look up an overall task by id, returning None if it no longer exists."""
        return self._get_task(self.overall_progress, task_id)

    def _cleanup_completed_overall_tasks(self) -> None:
        """Remove the oldest completed overall album task from the buffer."""
        if len(self.config.overall_buffer) == self.config.overall_buffer.maxlen:
            completed_overall_id = self.config.overall_buffer.popleft().id
            if completed_overall_id != self.batch_task_id:
                if self._get_overall_task(completed_overall_id) is not None:
                    self.overall_progress.remove_task(completed_overall_id)
                self._buffered_overall_task_ids.discard(completed_overall_id)

            if completed_overall_id == self.current_overall_task_id:
                self.current_overall_task_id = None

    # Static methods
    @staticmethod
    def _adjust_description(description: str, max_length: int = 24) -> str:
        """Truncate a string to a specified maximum length adding an ellipsis."""
        return (
            description[:max_length] + "..."
            if len(description) > max_length
            else description
        )

    @staticmethod
    def _create_progress_bar(
        columns: list[Column] | None = None,
        *,
        show_time: bool = False,
        show_counts: bool = False,
    ) -> Progress:
        """Create and return a progress bar for tracking download progress."""
        if columns is None:
            columns = [
                SpinnerColumn(),
                BarColumn(bar_width=None),
            ]
            if show_counts:
                columns.append(
                    TextColumn("[cyan]{task.completed:.0f}/{task.total:.0f}[/cyan]"),
                )
            columns.append(TextColumn("[progress.percentage]{task.percentage:>3.0f}%"))

        if show_time:
            columns += [PROGRESS_COLUMNS_SEPARATOR, TimeRemainingColumn()]

        return Progress("{task.description}", *columns, expand=True)
