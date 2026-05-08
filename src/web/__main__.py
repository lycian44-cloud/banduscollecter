from __future__ import annotations

import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

if __name__ == "__main__":
    # Packaged runtime: set BANDUS_PROJECT_ROOT/PLAYWRIGHT_BROWSERS_PATH defaults.
    try:
        from src.runtime_env import apply_runtime_env

        apply_runtime_env()
    except Exception:
        pass

    load_dotenv()
    host = (os.getenv("DASHBOARD_HOST") or "127.0.0.1").strip()
    port = int((os.getenv("DASHBOARD_PORT") or "8765").strip())

    # Persist dashboard stdout/stderr-style logs to a file so shutdown/crash reasons
    # can be inspected even after the interactive terminal log is gone.
    root = (os.getenv("BANDUS_PROJECT_ROOT") or "").strip()
    if root:
        base = Path(root).expanduser().resolve()
    else:
        base = Path(__file__).resolve().parent.parent.parent
    log_path = base / "output" / "dashboard_log.txt"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    log_config = uvicorn.config.LOGGING_CONFIG.copy()
    handlers = dict(log_config.get("handlers", {}))
    handlers["dashboard_file"] = {
        "class": "logging.FileHandler",
        "filename": str(log_path),
        "mode": "a",
        "encoding": "utf-8",
        "formatter": "default",
    }
    log_config["handlers"] = handlers

    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        entry = dict(log_config.get("loggers", {}).get(logger_name, {}))
        entry_handlers = list(entry.get("handlers", []))
        if "dashboard_file" not in entry_handlers:
            entry_handlers.append("dashboard_file")
        entry["handlers"] = entry_handlers
        log_config["loggers"][logger_name] = entry

    uvicorn.run(
        "src.web.app:app",
        host=host,
        port=port,
        reload=False,
        log_config=log_config,
    )
