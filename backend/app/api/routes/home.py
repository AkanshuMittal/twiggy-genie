import os
from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.core.config import get_settings

router = APIRouter()

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Twiggy Genie</title>
<style>
body{{margin:0;font-family:system-ui,sans-serif;background:#FFF9F4;color:#2A1B16}}
main{{max-width:640px;margin:0 auto;padding:48px 20px}}
.hero{{background:linear-gradient(135deg,#E8590C,#5B1E4E);color:#fff;border-radius:22px;padding:28px}}
.card{{background:#fff;border:1px solid #F0DCCD;border-radius:16px;padding:18px 22px;margin-top:16px}}
a{{color:#C2410C;font-weight:600}} code{{background:#FFF1E6;padding:2px 6px;border-radius:6px;word-break:break-all}}
.button{{display:inline-block;background:#E8590C;color:#fff;padding:11px 20px;border-radius:12px;text-decoration:none}}
</style></head><body><main>
<div class="hero"><h1>&#129502; Twiggy Genie</h1><p>AI food ordering over MCP. The API is running.</p></div>
{web_app}
<div class="card"><h3>For testing</h3>
<p>MCP server (Streamable HTTP, Bearer token): <code>{mcp_url}</code></p>
<p>Evaluator token: <code>POST /api/eval/token</code></p>
<p><a href="/docs">API docs</a> &middot; <a href="/health">Health check</a></p></div>
</main></body></html>"""


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
def home() -> str:
    """A front door for people who open the live link in a browser."""
    web_url = os.environ.get("WEB_APP_URL", "")
    web_app = (
        f'<div class="card"><a class="button" href="{escape(web_url)}">'
        "Open the Genie web app</a></div>"
        if web_url.startswith("https://")
        else ""
    )
    mcp_url = f"{str(get_settings().public_url).rstrip('/')}/mcp"
    return PAGE.format(web_app=web_app, mcp_url=escape(mcp_url))