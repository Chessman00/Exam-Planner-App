"""ASGI entrypoint for the Smart Exam Planner HTML/CSS/JS web application.

Run locally with:
    python server.py
or:
    uvicorn server:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import os

import uvicorn

from web.api import create_app

app = create_app()


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(app, host=host, port=port, log_level="info")
