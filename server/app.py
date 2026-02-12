"""FastAPI application and index route."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

app = FastAPI()

_WEB_DIR = Path(__file__).parent.parent / "web"


@app.get("/")
async def index():
    html = (_WEB_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html)
