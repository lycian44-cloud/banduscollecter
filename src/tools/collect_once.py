from __future__ import annotations

import os

from src.main import main


if __name__ == "__main__":
    # Explicit shutdown path: force one-shot run.
    os.environ["SESSION_MODE"] = "close_after_run"
    main()
