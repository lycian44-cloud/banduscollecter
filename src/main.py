from __future__ import annotations

import logging
from pathlib import Path

from src.collect_pipeline import run_collect
from src.config import load_config


def setup_logger(log_path: Path) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("banduscollector")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    return logger


def main() -> None:
    try:
        from src.runtime_env import apply_runtime_env

        apply_runtime_env()
    except Exception:
        pass
    config = load_config()
    logger = setup_logger(config.output_dir / "run_log.txt")
    result = run_collect({}, logger, config=config)
    if not result.success:
        return


if __name__ == "__main__":
    main()
