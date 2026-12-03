import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from voe_dl.abort import PartialFiles, prompt_partial_file_cleanup


class PartialFileTests(unittest.TestCase):
    def test_abort_deletes_only_new_files_for_reported_transfers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'resumed.mp4.part').touch()
            partials = PartialFiles(root)
            for name in ('episode.mp4.part', 'episode.mp4.ytdl', 'episode.mp4.part-Frag2.part',
                         'other.mp4.part', 'episode.mp4', 'episode.mp4.part-FragX.part'):
                (root / name).touch()
            for name in ('episode.mp4.part', 'resumed.mp4.part'):
                partials.record({'tmpfilename': str(root / name), 'fragment_index': 1})
            with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value='D'):
                prompt_partial_file_cleanup(partials)
            self.assertEqual({p.name for p in root.iterdir()}, {
                'resumed.mp4.part', 'other.mp4.part', 'episode.mp4', 'episode.mp4.part-FragX.part',
            })
