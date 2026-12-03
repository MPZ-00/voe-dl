import base64
import json
import shutil
import subprocess
from urllib.parse import urljoin, urlsplit


def _media_url(value, page_url):
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if not value.startswith(('https://', 'http://', '//')):
        try:
            decoded = base64.b64decode(value, validate=True).decode('utf-8')
            if decoded.startswith(('https://', 'http://', '//')):
                value = decoded
        except (ValueError, UnicodeError):
            pass
    url = urljoin(page_url, value)
    parts = urlsplit(url)
    return url if parts.scheme in ('http', 'https') and parts.hostname else None


def _video_pixels(ffprobe, url, headers, proxy):
    command = [ffprobe, '-v', 'error', '-protocol_whitelist', 'http,https,tcp,tls,crypto',
               '-user_agent', headers['User-Agent']]
    if headers.get('Referer'):
        command.extend(['-referer', headers['Referer']])
    if proxy:
        command.extend(['-http_proxy', proxy])
    command.extend(['-select_streams', 'v', '-show_entries', 'stream=width,height',
                    '-of', 'json', '-i', url])
    try:
        result = subprocess.run(command, capture_output=True, timeout=15, check=True,
                                stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        streams = json.loads(result.stdout).get('streams', [])
        return max((s.get('width', 0) * s.get('height', 0) for s in streams), default=0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def select_source(sources, page_url, best, headers, proxy):
    direct = _media_url(sources.get('mp4'), page_url)
    playlist = _media_url(sources.get('hls'), page_url)
    if not direct:
        return 'hls', playlist
    if not best or not playlist:
        return 'mp4', direct

    ffprobe = shutil.which('ffprobe')
    if ffprobe:
        direct_pixels = _video_pixels(ffprobe, direct, headers, proxy)
        playlist_pixels = _video_pixels(ffprobe, playlist, headers, proxy)
        if direct_pixels and direct_pixels >= playlist_pixels:
            return 'mp4', direct
    return 'hls', playlist
