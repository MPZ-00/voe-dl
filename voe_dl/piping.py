import sys
import threading


def link_writer(force_download):
    """Return a synchronized stdout writer for link-only mode."""
    output = sys.stdout
    if output.isatty() or force_download:
        return None

    lock = threading.Lock()

    def emit(link):
        with lock:
            output.write(link + "\n")
            output.flush()

    return emit
