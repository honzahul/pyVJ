"""FastAPI application and index route."""

import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

app = FastAPI()

if getattr(sys, 'frozen', False):
    _WEB_DIR = Path(sys._MEIPASS) / "web"
else:
    _WEB_DIR = Path(__file__).parent.parent / "web"


@app.get("/")
async def index():
    html = (_WEB_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html)
