import logging
import sys
from contextlib import contextmanager

logger = logging.getLogger("voe_dl")


@contextmanager
def cli_logging(verbose, link_only):
    old_level, old_propagate = logger.level, logger.propagate
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.propagate = False

    output = logging.StreamHandler(sys.stderr if link_only else sys.stdout)
    output.addFilter(lambda record: record.levelno < logging.WARNING)
    errors = logging.StreamHandler(sys.stderr)
    errors.setLevel(logging.WARNING)
    errors.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    if not link_only or verbose:
        logger.addHandler(output)
    logger.addHandler(errors)
    try:
        yield
    finally:
        logger.removeHandler(output)
        logger.removeHandler(errors)
        logger.propagate = old_propagate
        logger.setLevel(old_level)
