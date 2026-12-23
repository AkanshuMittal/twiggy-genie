# Twiggy Genie
AI-powered food ordering over MCP. Current state: project foundation only. See ARCHITECTURE.md for the design.

Setup

Requires Python 3.10 or newer. Run from the project root.

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --app-dir backend --reload

Then open http://127.0.0.1:8000/health. No database is needed for this step.