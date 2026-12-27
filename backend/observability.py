"""Keep provider exception contents out of production logs."""
import logging

from backend.config import APP_ENV


def log_failure(logger: logging.Logger, message: str) -> None:
    if APP_ENV == "production":
        logger.error("%s (provider or internal exception suppressed)", message)
    else:
        logger.exception(message)
