from __future__ import annotations

import os

import uvicorn
from dotenv import load_dotenv

if __name__ == "__main__":
    load_dotenv()
    host = (os.getenv("DASHBOARD_HOST") or "127.0.0.1").strip()
    port = int((os.getenv("DASHBOARD_PORT") or "8765").strip())
    uvicorn.run("src.web.app:app", host=host, port=port, reload=False)
