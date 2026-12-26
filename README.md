# Twiggy Genie
AI-powered food ordering over MCP. Current state: project foundation only. See ARCHITECTURE.md for the design.

Setup

Requires Python 3.10 or newer. Run from the project root.

bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env  

Fill in .env, then create the tables, load the catalogue and start the server:

bash
alembic -c backend/alembic.ini upgrade head
python scripts/seed_catalog.py
uvicorn app.main:app --app-dir backend

Then open http://127.0.0.1:8000/health. No database is needed for this step.

Evaluator token

POST /api/eval/token, no login.

bash
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Delhi","budget":500}'

Windows PowerShell:

powershell
$body = '{"diet":"veg","allergens":["peanut"],"city":"Delhi","budget":500}'
(Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/eval/token -ContentType application/json -Body $body).token

Response: {"token": "<jwt>"} and nothing else.

MCP Inspector

Start the server, get a token, then:

bash
npx @modelcontextprotocol/inspector

Choose transport Streamable HTTP, enter http://127.0.0.1:8000/mcp, add the header Authorization with value Bearer <token>, connect and list the tools.

Claude Desktop

Needs Node.js. Add this to claude_desktop_config.json (Settings, Developer, Edit Config), put your token in AUTH_HEADER, and restart Claude Desktop:

json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "-y", "mcp-remote", "http://127.0.0.1:8000/mcp",
        "--transport", "http-only",
        "--header", "Authorization:${AUTH_HEADER}"
      ],
      "env": { "AUTH_HEADER": "Bearer PASTE_TOKEN_HERE" }
    }
  }
}