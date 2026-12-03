import copy
import concurrent.futures
import os
import random
import re
import time
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from yt_dlp import YoutubeDL

from voe_dl.abort import DownloadAbortedException, _global_stop_event
from voe_dl.http_client import USER_AGENTS, get_browser_headers, session
from voe_dl.logging_setup import logger
from voe_dl.naming import extract_episode_tag, generate_custom_filename
from voe_dl.progress import update_transfer
from voe_dl.quality import select_source
from voe_dl.sources import FALLBACK_SOURCE_METHODS, find_player_sources
from voe_dl.sources.iframe_fallback import find_iframe_url

# yt-dlp retries a dropped connection this many times before giving up
STREAM_RETRY_COUNT = 10


def _retry_backoff(retry_count):
    """Seconds to sleep before the next retry, capped at 30s."""
    return min(2 ** retry_count, 30)


STREAM_RETRY_SLEEP_FUNCTIONS = {'http': _retry_backoff, 'fragment': _retry_backoff}


def list_dl(doc, args):
    """
    Reads lines from the specified doc file and downloads them in parallel.
    Lines starting with '#' and empty lines are ignored.
    Supports graceful abort with Ctrl+C.
    """
    lines = []
    title = args.name

    with open(doc, 'r', encoding='utf-8') as f:
        for i, line in enumerate(f):
            line = line.strip()
            if i == 0 and line.startswith("#:"):
                title = line[2:].strip()
                continue
            if not line or line.startswith('#'):
                continue
            lines.append(line)

    # If --numbering is used without --name, use "Episode" as default
    if args.numbering and not title:
        title = "Episode"

    logger.info(f"Downloading {len(lines)} files in parallel with {args.workers} threads...")
    logger.info("Press Ctrl+C to abort all downloads")

    future_to_link = {}
    executor = None
    success_count = 0
    failed_count = 0

    try:
        # Execute parallel downloads
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=args.workers)
        futures = []
        for i, link in enumerate(lines, 1):
            if _global_stop_event.is_set():
                break

            episode = extract_episode_tag(link, i) if args.numbering else None
            filename = generate_custom_filename(title, episode) if title and episode else None
            thread_args = copy.copy(args)
            thread_args.name = filename if filename else args.name
            future = executor.submit(download, link, thread_args, _global_stop_event)
            futures.append(future)
            future_to_link[future] = link

        # Poll futures with timeout to allow KeyboardInterrupt
        completed = set()
        total = len(futures)

        while len(completed) < total and not _global_stop_event.is_set():
            # Use as_completed with very short timeout
            done, not_done = concurrent.futures.wait(
                [f for f in futures if f not in completed],
                timeout=0.1,
                return_when=concurrent.futures.FIRST_COMPLETED
            )

            # Process completed futures
            for future in done:
                try:
                    result = future.result(timeout=0)
                    completed.add(future)
                    if result:
                        success_count += 1
                        logger.info(f"Download {success_count} / {total} completed successfully.")
                        logger.debug(f"Link: '{future_to_link[future]}'")
                    else:
                        failed_count += 1
                        logger.error(f"Download failed (failed {failed_count}): {future_to_link[future]}")
                except concurrent.futures.CancelledError:
                    # Future was cancelled due to abort - this is expected
                    completed.add(future)
                except Exception as e:
                    completed.add(future)
                    failed_count += 1
                    logger.error(f"Error downloading file (failed {failed_count}): {e}")
                    logger.debug(f"Link: '{future_to_link[future]}'")

        # If abort was triggered, cancel all pending futures
        if _global_stop_event.is_set():
            logger.info("Cancelling pending downloads...")
            for future in futures:
                if future not in completed:
                    future.cancel()

    except KeyboardInterrupt:
        logger.info("\nKeyboardInterrupt - Aborting all downloads...")
        _global_stop_event.set()
    finally:
        if executor:
            # Queued workers check the stop event on entry. Wait for active file handles to close.
            executor.shutdown(wait=True)
    return success_count == len(lines) and not _global_stop_event.is_set()


def _find_script_redirect(soup, url):
    redirect_patterns = [
        "window.location.href = '",
        "window.location = '",
        "location.href = '",
        "window.location.replace('",
        "window.location.assign('",
        "window.location=\"",
        "window.location.href=\""
    ]

    # Check for redirects in any script tag
    script_tags = soup.find_all('script')
    for script in script_tags:
        if script.string:
            for pattern in redirect_patterns:
                if pattern in script.string:
                    L = len(pattern)
                    i0 = script.string.find(pattern)
                    closing_quote = "'" if pattern.endswith("'") else "\""
                    i1 = script.string.find(closing_quote, i0 + L)
                    if i1 > i0:
                        redirect_url = script.string[i0 + L:i1].strip()
                        return urljoin(url, redirect_url)
    return None


def download(url, args, stop_event=None, visited_urls=None, redirect_depth=0):
    display = getattr(args, 'progress_display', None)
    if display is None:
        return _download(url, args, stop_event, visited_urls, redirect_depth, None)
    label = getattr(args, 'name', None) or str(url).split('?')[0].rstrip('/').rsplit('/', 1)[-1]
    task = display.add_task(label, total=None, stage='Resolving')
    try:
        return _download(url, args, stop_event, visited_urls, redirect_depth, task)
    finally:
        display.remove_task(task)


def _download(url, args, stop_event, visited_urls, redirect_depth, task):
    # Check if abort was requested before starting
    if stop_event and stop_event.is_set():
        logger.info(f"Download aborted before starting: {url}")
        return False

    URL = str(url)
    if visited_urls is None:
        visited_urls = set()
    if URL in visited_urls:
        logger.error(f"Redirect loop detected, already visited: {URL}")
        return False
    if redirect_depth > 10:
        logger.error(f"Too many redirects while resolving: {URL}")
        return False
    visited_urls.add(URL)
    custom_name = args.name if hasattr(args, 'name') else None
    dry_run = args.dry_run if hasattr(args, 'dry_run') else False

    # Add a small random delay to mimic human behavior
    for _ in range(10):  # Split sleep into smaller chunks for responsiveness
        if stop_event and stop_event.is_set():
            logger.info(f"Download aborted during initial delay: {url}")
            return
        time.sleep(random.uniform(0.1, 0.3))

    # Get browser-like headers
    headers = get_browser_headers(URL)

    try:
        # Check abort before making request
        if stop_event and stop_event.is_set():
            logger.info(f"Download aborted: {url}")
            return False

        # Use the session for persistent cookies
        html_page = session.get(URL, headers=headers, timeout=30)
        if html_page.status_code == 404:
            parts = urlsplit(URL)
            if parts.hostname in ("voe.sx", "www.voe.sx"):
                match = re.fullmatch(r"(/(?:e/)?[a-z0-9]{12})/[^/]+/?", parts.path)
                if match:
                    short_url = parts._replace(path=match.group(1), fragment="").geturl()
                    logger.debug("Filename URL returned 404. Retrying with the VOE file ID.")
                    return _download(short_url, args, stop_event, visited_urls, redirect_depth + 1, task)
        html_page.raise_for_status()  # Raise exception for 4XX/5XX responses

        # Check abort after request
        if stop_event and stop_event.is_set():
            logger.info(f"Download aborted after page fetch: {url}")
            return

        # Handle cloudflare or other protection
        if html_page.status_code == 403 or "captcha" in html_page.text.lower():
            logger.warning(f"Access denied or captcha detected for {URL}. Trying with different headers...")
            # Try again with different headers after a delay
            for _ in range(10):
                if stop_event and stop_event.is_set():
                    logger.info(f"Download aborted during retry delay: {url}")
                    return
                time.sleep(random.uniform(0.3, 0.5))
            headers = get_browser_headers(URL)
            headers["User-Agent"] = random.choice(USER_AGENTS)  # Force different UA
            html_page = session.get(URL, headers=headers, timeout=30)
            html_page.raise_for_status()

        soup = BeautifulSoup(html_page.content, 'html.parser')

        page_url = html_page.url or URL
        best = getattr(args, 'quality', 'auto') == 'best'
        source_json = find_player_sources(soup, html_page.text, page_url, include_alternatives=best)
        if not source_json:
            redirect_url = _find_script_redirect(soup, page_url)
            if redirect_url:
                logger.debug(f"Detected redirect to: {redirect_url}")
                return _download(redirect_url, args, stop_event, visited_urls, redirect_depth + 1, task)

        # Try multiple methods to find the title
        name = None
        for meta_tag in ['og:title', 'twitter:title', 'title']:
            name_find = soup.find('meta', attrs={"property": meta_tag}) or soup.find('meta', attrs={"name": meta_tag})
            if name_find and name_find.get("content"):
                name = name_find["content"]
                break

        # If meta tags fail, try the title tag
        if not name and soup.title and soup.title.string:
            name = soup.title.string

        if name:
            # Clean the filename to avoid issues
            name = re.sub(r'[\\/*?:"<>|]', "_", name)
            name = name.replace(" ", "_")
            logger.debug("Name of file: " + name)
        else:
            logger.info("Could not find the name of the file. Using default name.")
            name = URL.split("/")[-1]  # Use the last part of the URL as the default file name
            if not name or name == "":
                name = f"download_{int(time.time())}"
            logger.debug("Using default file name: " + name)

        # Enhanced source detection - try each method in turn until one succeeds
        if not source_json:
            for find_sources in FALLBACK_SOURCE_METHODS:
                source_json = find_sources(soup, html_page.text, page_url)
                if source_json:
                    break

        # If we still don't have sources, try to find any iframe that might contain the video
        if not source_json:
            iframe_url = find_iframe_url(soup, page_url)
            if iframe_url:
                logger.debug(f"Found iframe, following to: {iframe_url}")
                return _download(iframe_url, args, stop_event, visited_urls, redirect_depth + 1, task)

        if not source_json:
            logger.error("Could not find sources in the page. The site structure might have changed.")
            logger.debug("Dumping page content for debugging...")
            with open(f"debug_page_{int(time.time())}.html", "w", encoding="utf-8") as f:
                f.write(html_page.text)
            logger.debug(f"Page content saved for debugging")
            return False

        # Process the found sources
        try:
            if isinstance(source_json, str):
                logger.debug(f"source_json is a string. Wrapping it in a dictionary.")
                source_json = {"mp4": source_json}

            if not isinstance(source_json, dict):
                logger.error(f"Unexpected source_json format: {type(source_json)}")
                logger.debug(f"source_json content: {source_json}")
                return

            kind, link = select_source(source_json, page_url, best, headers, getattr(args, 'proxy', None))
            if not link:
                logger.error(f"No downloadable source among {list(source_json)}")
                return False

            basename, ext = os.path.splitext(name)
            ext = ext or ".mp4"
            name = f"{basename}_SS{ext}" if not custom_name else f"{custom_name}{ext}"
            emit_link = getattr(args, "emit_link", None)
            if emit_link is not None:
                emit_link(link)
                return True
            if stop_event and stop_event.is_set():
                return False
            if dry_run:
                logger.info(f"Would download: {link} to {name}")
                return True

            partials = getattr(args, 'partials', None)

            if task is not None:
                args.progress_display.update(task, description=name, stage='Downloading')

            def progress_hook(progress):
                if stop_event and stop_event.is_set():
                    if partials is not None:
                        partials.record(progress)
                    raise DownloadAbortedException("Download aborted by user")
                if task is not None:
                    update_transfer(args.progress_display, task, progress)

            logger.info(f"Downloading {kind.upper()} to {name}")
            ydl_opts = {
                'outtmpl': os.path.join(args.output_dir, name),
                'quiet': True,
                'noprogress': True,
                'logger': logger,
                'no_warnings': False,
                'http_headers': headers,
                'progress_hooks': [progress_hook],
                'proxy': args.proxy,
                'retries': STREAM_RETRY_COUNT,
                'fragment_retries': STREAM_RETRY_COUNT,
                'skip_unavailable_fragments': False,
                'retry_sleep_functions': STREAM_RETRY_SLEEP_FUNCTIONS,
            }
            with YoutubeDL(ydl_opts) as ydl:
                success = ydl.download([link]) == 0
            if success:
                logger.info(f"Saved {os.path.join(args.output_dir, name)}")
            return success
        except KeyError as e:
            logger.debug(f"KeyError: {e}")
            logger.info("Could not find downloadable URL. The site might have changed.")
            logger.debug(f"Available keys in source_json: {list(source_json.keys())}")
            return False

    except requests.exceptions.RequestException as e:
        logger.error(f"Request error: {e}")
        return False
    except Exception as e:
        logger.error(f"Download error: {e}")
        return False
