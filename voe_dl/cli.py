import argparse
import os
import pathlib
import signal

from voe_dl.abort import PartialFiles, _global_stop_event, prompt_partial_file_cleanup, signal_handler
from voe_dl.downloader import download, list_dl
from voe_dl.http_client import session
from voe_dl.logging_setup import cli_logging, logger
from voe_dl.piping import link_writer
from voe_dl.progress import download_progress


def get_version_history():
    return (
        "\nVersion History:\n"
        "- Version v1.9.0 (Modularized codebase: split dl.py into the voe_dl package, one file per source-detection method; added -p/--proxy and -d/--output-dir support, ported from @BlockyBlockling)\n"
        "- Version v1.8.1 (Piped output: print only the resolved link when stdout is piped, ported from @Czer0xx)\n"
        "- Version v1.8.0 (CLI improvements, custom filename generation, episode tagging, dry-run mode)\n"
        "- Version v1.7.1 (Improved bait detection)\n"
        "- Version v1.7.0 (Method 8 for source detection by @Domkeykong)\n"
        "- Version v1.6.0 (Method 7 for source detection by @ottobauer)\n"
        "- Version v1.5.1 (Documentation updates: help descriptions, README usage info)\n"
        "- Version v1.5.0 (Improved source detection and bait handling)\n"
        "- Version v1.4.0 (Forked by MPZ-00)\n"
        "- Version v1.3.1 (Forked by HerobrineTV, Fixed issues with finding the Download Links)\n"
        "\nCredits to @NikOverflow, @cuitrlal, @cybersnash, @HerobrineTV, @Czer0xx and @MPZ-00 on GitHub for contributing\n"
    )


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Multi-threaded downloader for video sources with advanced detection methods.",
        epilog=get_version_history(),
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument("target", help="URL or path to .txt file")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("-u", "--url", dest="is_url", action="store_true", help="Treat target as single URL")
    group.add_argument("-l", "--list", dest="is_list", action="store_true", help="Treat target as list file")
    parser.add_argument("-w", "--workers", type=int, default=4, help="Parallel downloads for -l (default: 4)")
    parser.add_argument("-p", "--proxy", type=str, dest="proxy", help="Specify a proxy url to use, currently only accepting http:// and https:// urls.")
    parser.add_argument("-d", "--directoy", type=pathlib.Path, dest="output_dir", default=pathlib.Path("."), help="Specify the output directory")
    parser.add_argument("--name", help="Base name for output files (used with --numbering or placeholders)")
    parser.add_argument("--numbering", action="store_true", help="Add S01E01-style numbering based on line order")
    parser.add_argument("--dry-run", action="store_true", help="Print actions without downloading")
    parser.add_argument("--force-download", action="store_true", help="Download normally when stdout is piped or captured")
    parser.add_argument("--quality", choices=("auto", "best"), default="auto",
                        help="Use player defaults (auto) or compare video resolution (best)")
    parser.add_argument("--progress", choices=("auto", "always", "never"), default="auto",
                        help="Show transfer bars automatically, force them on stderr, or disable them")
    parser.add_argument("--no-progress", dest="progress", action="store_const", const="never",
                        help="Disable transfer bars")
    parser.add_argument("-v", "--verbose", action="store_true", help="Show resolver and backend diagnostics")
    return parser.parse_args()


def main():
    args = parse_arguments()
    args.emit_link = link_writer(args.force_download)
    downloading = args.emit_link is None and not args.dry_run
    with download_progress(args.progress, downloading) as progress:
        args.progress_display = progress
        with cli_logging(args.verbose, args.emit_link is not None):
            return run(args)


def run(args):
    # Register signal handler once for the entire process
    signal.signal(signal.SIGINT, signal_handler)
    _global_stop_event.clear()

    # validate output directory
    if not os.path.isdir(args.output_dir):
        logger.error(f"The output directory \"{args.output_dir}\" is not a valid folder.")
        return 2
    if args.is_list and args.workers < 1:
        logger.error("The worker count must be at least one.")
        return 2

    # assign proxy to requests session
    if args.proxy:
        # set proxy_url for the requests session
        if args.proxy.startswith("http://"):
            session.proxies = {
                "http": args.proxy,
            }
        elif args.proxy.startswith("https://"):
            session.proxies = {
                "https": args.proxy,
            }
        else:
            logger.error("Proxy url is invalid. Use -h for Help")
            return 2

    args.partials = None
    success = False
    try:
        if not (args.dry_run or args.emit_link):
            args.partials = PartialFiles(args.output_dir)
        if args.is_list:
            success = list_dl(args.target, args)
        else:
            logger.info("Press Ctrl+C to abort download")
            success = download(args.target, args, _global_stop_event)
            if not success:
                logger.error("Download did not complete successfully.")
    except KeyboardInterrupt:
        _global_stop_event.set()
    except (OSError, UnicodeError) as error:
        logger.error(f"{error}")
    finally:
        if _global_stop_event.is_set():
            prompt_partial_file_cleanup(args.partials)
    if _global_stop_event.is_set():
        logger.info("Download interrupted.")
        return 130
    return 0 if success else 1
