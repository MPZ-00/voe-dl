import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from test_player_resolution import player_page
from voe_dl.quality import select_source
from voe_dl.sources import find_player_sources


class QualityTests(unittest.TestCase):
    def test_best_compares_available_sources(self):
        config = {'direct_access_allowed': True, 'direct_access_url': 'https://cdn.example/file.mp4',
                  'source': 'https://cdn.example/master.m3u8'}
        html = player_page(config)
        sources = find_player_sources(BeautifulSoup(html, 'html.parser'), html, '', include_alternatives=True)
        for direct, playlist, expected in [(480, 1080, 'hls'), (1080, 720, 'mp4'), (0, 0, 'hls')]:
            with self.subTest(direct=direct, playlist=playlist), patch('shutil.which', return_value='ffprobe'), \
                    patch('voe_dl.quality._video_pixels', side_effect=[direct**2, playlist**2]):
                self.assertEqual(select_source(sources, '', True, {}, None), (expected, sources[expected]))
        with patch('shutil.which', return_value=None):
            self.assertEqual(select_source(sources, '', True, {}, None), ('hls', sources['hls']))

    def test_disabled_direct_access_is_never_probed(self):
        html = player_page({'direct_access_allowed': False, 'direct_access_url': 'https://cdn.example/file.mp4',
                            'source': '//cdn.example/master.m3u8'})
        sources = find_player_sources(BeautifulSoup(html, 'html.parser'), html, '', include_alternatives=True)
        with patch('voe_dl.quality._video_pixels') as probe:
            self.assertEqual(select_source(sources, 'https://player.example/', True, {}, None),
                             ('hls', 'https://cdn.example/master.m3u8'))
            probe.assert_not_called()
