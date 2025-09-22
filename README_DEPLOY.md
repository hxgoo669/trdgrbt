# Hugo Trading Agent — v3 (Render / Heroku / Railway ready)

This package provides a one-click deploy setup for platforms that support Docker or Git deployments (Render / Railway / Heroku with Docker).

Files:
- agent_executor.py : main server (Flask) that receives TradingView webhooks, asks OpenAI to validate, and can execute via OANDA/CCXT.
- Dockerfile, Procfile, requirements.txt : for platform deploy.
- .env.example : environment variables example.
- start.sh : helper to run locally.

## Deploy on Render (recommended simple flow)
1. Create a free Render account.
2. New -> Web Service -> Connect your GitHub repo (create one with this project).
3. Build command: `pip install -r requirements.txt`
4. Start command: `gunicorn agent_executor:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 60`
5. Set ENV vars in Render from `.env.example` (OPENAI_API_KEY, WEBHOOK_JSON_SECRET, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, EXEC_MODE=DRY, ALLOW_REAL_TRADES=false)
6. Deploy. Obtain service URL and configure TradingView webhook to that URL + `/signal`.

## Deploy on Railway / Heroku
- Railway: new project -> Deploy from GitHub -> set start command same as above and add env vars.
- Heroku: create app -> push code -> set Procfile present; set env vars in dashboard.

## Local testing
1. Copy `.env.example` to `.env` and fill values.
2. `pip install -r requirements.txt`
3. `python agent_executor.py` or `./start.sh`
4. Test with curl: `curl -X POST http://localhost:5000/signal -H "Content-Type: application/json" -d @example_signal.json`

## Security & Notes
- Keep `WEBHOOK_JSON_SECRET` secret. Use HTTPS in Production.
- `ALLOW_REAL_TRADES=false` ensures no real orders sent; set to true only after thorough testing.
- For Puprime: if they offer REST API, adapt execute_* function; otherwise use CCXT/OANDA as example.
