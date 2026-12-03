import os
import subprocess
import sys
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class PipedCliTests(unittest.TestCase):
    def test_captured_download_and_link_only_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / 'downloads'
            output.mkdir()
            sentinel = root / 'unrelated.part'
            sentinel.touch()
            media = b'\x00\x00\x00\x18ftypisom' + bytes(512)
            (root / 'sample.mp4').write_bytes(media)
            handler = partial(QuietHandler, directory=tmp)
            server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
            self.addCleanup(server.server_close)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            base = f'http://127.0.0.1:{server.server_port}'
            link = base + '/sample.mp4'
            (root / 'watch.html').write_text(f'<title>sample</title><video src="{link}"></video>')
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
            command = [sys.executable, '-m', 'voe_dl', '-u', base + '/watch.html', '-d', str(output)]
            for flags in ([], ['--progress', 'always'], ['--force-download', '--dry-run'], ['--force-download']):
                with self.subTest(flags=flags):
                    run = subprocess.run(command + flags, cwd=tmp, env=env, capture_output=True, timeout=30)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    if '--force-download' not in flags:
                        self.assertEqual(run.stdout.splitlines(), [link.encode()])
                    self.assertNotIn(b'\x1b[', run.stdout + run.stderr)
                    if flags == ['--force-download']:
                        self.assertEqual((output / 'sample_SS.mp4').read_bytes(), media)
                        self.assertIn(b'Downloading MP4', run.stdout)
                    else:
                        self.assertEqual(list(output.iterdir()), [])
                    self.assertTrue(sentinel.exists())

            (root / 'second.html').write_text(f'<title>second</title><video src="{link}"></video>')
            batch = root / 'links.txt'
            batch.write_text(f'{base}/watch.html\n{base}/second.html\n')
            command = [sys.executable, '-m', 'voe_dl', '-l', str(batch), '-d', str(output)]
            run = subprocess.run(command + ['--force-download', '--progress', 'always'], cwd=tmp,
                                 env=env, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn(b'watch.html', run.stderr)
            self.assertIn(b'second.html', run.stderr)
            self.assertIn(b'Resolving', run.stderr)
            self.assertIn(b'\x1b[', run.stderr)
            self.assertNotIn(b'\x1b[', run.stdout)
            self.assertEqual((output / 'second_SS.mp4').read_bytes(), media)
