import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from requests import Response

from voe_dl import cli, downloader


class ExitStatusTests(unittest.TestCase):
    def test_invalid_url_exits_nonzero(self):
        run = subprocess.run([sys.executable, '-m', 'voe_dl', '-u', 'abc'], capture_output=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn(b'Request error', run.stderr)

    def test_partial_batch_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            links = Path(tmp) / 'links.txt'
            links.write_text('ok\nfailed\n')
            with patch.object(sys, 'argv', ['voe-dl', '-l', str(links)]), \
                    patch.object(downloader, 'download', side_effect=lambda url, *_: url == 'ok'):
                self.assertEqual(cli.main(), 1)

    def test_backend_status(self):
        page = Response()
        page.status_code = 200
        page._content = b'<video src="https://cdn.example/video.mp4"></video>'
        args = SimpleNamespace(proxy=None, output_dir='.')
        with patch.object(downloader.session, 'get', return_value=page), \
                patch.object(downloader.time, 'sleep'), \
                patch.object(downloader, 'YoutubeDL') as ydl:
            backend = ydl.return_value.__enter__.return_value
            for code in (1, 0):
                backend.download.return_value = code
                self.assertEqual(downloader.download('https://voe.sx/example', args), code == 0)
            self.assertFalse(ydl.call_args.args[0]['skip_unavailable_fragments'])

    def test_interrupted_run_and_invalid_arguments(self):
        with patch.object(sys, 'argv', ['voe-dl', '-u', 'ignored']), \
                patch.object(cli, 'download', side_effect=KeyboardInterrupt):
            self.assertEqual(cli.main(), 130)
        with patch.object(sys, 'argv', ['voe-dl', '-l', 'unused.txt', '-w', '0']):
            self.assertEqual(cli.main(), 2)
