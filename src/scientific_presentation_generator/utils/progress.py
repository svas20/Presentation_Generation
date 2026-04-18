from __future__ import annotations

from scientific_presentation_generator.utils.logging import get_logger

_logger = get_logger("Presentation_Generation")


def log(message: str) -> None:
    _logger.info(message)
