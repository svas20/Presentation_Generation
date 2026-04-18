from __future__ import annotations

import logging
from pathlib import Path

_configured = False

_FMT = logging.Formatter(
    "%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


def setup_logging() -> None:
    """Configure root logger with a console handler (INFO) and a file handler (DEBUG).

    Safe to call multiple times — configures only once per process.
    The log file path is read from the ``LOG_FILE`` env var or the
    ``log_file`` setting (default: ``presentation_generation.log`` in the current directory).
    """
    global _configured
    if _configured:
        return
    _configured = True

    # Avoid a circular import: import settings lazily.
    from scientific_presentation_generator.config.settings import settings  # noqa: PLC0415

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    # Console — INFO and above (same behaviour as before)
    console = logging.StreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(_FMT)
    root.addHandler(console)

    # File — DEBUG and above
    # Resolve log file relative to the artifact output dir so it lands in
    # the mounted volume (./outputs) and is visible on the host machine.
    artifact_dir = Path(settings.artifact_output_dir)
    if not artifact_dir.exists() and str(artifact_dir).startswith("/data/"):
        artifact_dir = Path.cwd() / "outputs"
    log_path = artifact_dir / settings.log_file
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(_FMT)
    root.addHandler(fh)


def get_logger(name: str) -> logging.Logger:
    setup_logging()
    return logging.getLogger(name)
