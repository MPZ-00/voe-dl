import os
import sys
import threading
from contextlib import contextmanager, redirect_stdout


@contextmanager
def output_mode(force_download):
    """Yield a link writer in pipe mode, or None for a normal download."""
    output = sys.stdout
    if output.isatty():
        yield None
        return
    if force_download:
        # A parent process reading the pipe should see progress while the transfer is running.
        if hasattr(output, 'reconfigure'):
            buffered = output.line_buffering
            output.reconfigure(line_buffering=True)
            try:
                yield None
            finally:
                output.reconfigure(line_buffering=buffered)
        else:
            yield None
        return

    lock = threading.Lock()

    def emit(link):
        with lock:
            output.write(link + "\n")
            output.flush()

    with open(os.devnull, 'w', encoding='utf-8') as quiet, redirect_stdout(quiet):
        yield emit
