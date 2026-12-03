import sys
from contextlib import contextmanager

from rich.console import Console
from rich.progress import (BarColumn, DownloadColumn, Progress, SpinnerColumn, TaskProgressColumn,
                           TextColumn, TimeRemainingColumn, TransferSpeedColumn)
from rich.table import Column


class _ForcedConsole(Console):
    @property
    def is_dumb_terminal(self):
        # An explicit --progress always also applies to a pipe with TERM=dumb.
        return False


@contextmanager
def download_progress(mode, downloading):
    if not downloading or mode == 'never':
        yield None
        return
    if mode == 'always':
        console = _ForcedConsole(stderr=True, force_terminal=True,
                                 legacy_windows=None if sys.stderr.isatty() else False)
    else:
        console = Console(stderr=True)
    if mode == 'auto' and not (sys.stdout.isatty() and console.is_interactive):
        yield None
        return

    columns = [
        SpinnerColumn("line" if console.options.ascii_only else "dots"), TextColumn("{task.fields[stage]}"),
        TextColumn("{task.description}", markup=False, table_column=Column(ratio=2, no_wrap=True)),
        BarColumn(bar_width=None, table_column=Column(ratio=1)), TaskProgressColumn(),
    ]
    if console.width >= 80:
        columns.extend([DownloadColumn(), TransferSpeedColumn()])
    columns.append(TimeRemainingColumn())
    with Progress(*columns, console=console, transient=True, expand=True, refresh_per_second=6,
                  redirect_stdout=sys.stdout.isatty()) as progress:
        yield progress


def update_transfer(progress, task, data):
    done = data.get('downloaded_bytes', 0)
    total = data.get('total_bytes') or data.get('total_bytes_estimate')
    finished = data.get('status') == 'finished'
    progress.update(task, completed=done, total=(total or done) if finished else total,
                    stage='Finishing' if finished else 'Downloading')
