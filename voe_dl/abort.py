import os
import sys
import threading
from pathlib import Path

# Global stop event for handling Ctrl+C across all threads
_global_stop_event = threading.Event()


class DownloadAbortedException(Exception):
    """Raised when a download is aborted by user (Ctrl+C)"""
    pass


def signal_handler(signum, frame):
    """Handle Ctrl+C signal"""
    print("\n[!] Ctrl+C detected - Aborting all downloads...")
    _global_stop_event.set()
    # Don't call sys.exit() here, let the main thread handle cleanup


class PartialFiles:
    """Track temporary files reported by yt-dlp during one CLI invocation."""

    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.preexisting = {path.name for path in self.directory.iterdir()}
        self.files = {}
        self.lock = threading.Lock()

    def record(self, progress):
        tmp = progress.get('tmpfilename')
        if not tmp or not tmp.endswith('.part'):
            return
        path = Path(tmp).absolute()
        if path.parent != self.directory or path.name in self.preexisting:
            return

        candidates = [path]
        index = progress.get('fragment_index')
        if isinstance(index, int):
            candidates.append(path.with_suffix('.ytdl'))
            # yt-dlp increments the index when a fragment finishes.
            for number in (index, index + 1):
                fragment = f"{tmp}-Frag{number}"
                candidates.extend((Path(fragment).absolute(), Path(fragment + '.part').absolute()))
        with self.lock:
            for candidate in candidates:
                if candidate.name not in self.preexisting and candidate.is_file() and not candidate.is_symlink():
                    try:
                        self.files[candidate] = candidate.stat()
                    except FileNotFoundError:
                        pass

    def remaining(self):
        files = []
        for path, recorded in self.files.items():
            try:
                if os.path.samestat(path.lstat(), recorded):
                    files.append(path)
            except FileNotFoundError:
                pass
        return files


def prompt_partial_file_cleanup(partials):
    if partials is None or not sys.stdin.isatty():
        return
    files = partials.remaining()
    if not files:
        return
    print(f"\n[?] Keep {len(files)} temporary download file(s) for resume?")
    try:
        if input("[K]eep / [D]elete (default K): ").strip().upper() == 'D':
            for path in files:
                try:
                    path.unlink(missing_ok=True)
                except OSError as error:
                    print(f"[!] Could not remove {path}: {error}", file=sys.stderr)
    except (EOFError, KeyboardInterrupt):
        pass
