# agent_executor.py
from flask import Flask, request, jsonify
import os, json, time, threading, hmac, hashlib, logging, sys
import requests
import openai

# Optional: ccxt for crypto, requests for OANDA REST
try:
    import ccxt
except Exception:
    ccxt = None

from datetime import datetime, timezone
from dotenv import load_dotenv
load_dotenv()

# ---- CONFIG (env vars) ----
OPENAI_API_KEY     = os.getenv("OPENAI_API_KEY", "")
WEBHOOK_JSON_SECRET= os.getenv("WEBHOOK_JSON_SECRET", "change_me")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")
EXEC_MODE          = os.getenv("EXEC_MODE", "DRY")  # "OANDA" or "CCXT" or "DRY"
OANDA_ACCOUNT_ID   = os.getenv("OANDA_ACCOUNT_ID", "")
OANDA_TOKEN        = os.getenv("OANDA_TOKEN", "")
CCXT_EXCHANGE      = os.getenv("CCXT_EXCHANGE", "")   # e.g. "binance"
CCXT_API_KEY       = os.getenv("CCXT_API_KEY", "")
CCXT_API_SECRET    = os.getenv("CCXT_API_SECRET", "")

# safety limits:
MAX_RISK_PCT_GLOBAL = float(os.getenv("MAX_RISK_PCT_GLOBAL", "2.0"))  # cap risk per trade %
ALLOW_REAL_TRADES   = os.getenv("ALLOW_REAL_TRADES", "false").lower() == "true"

if not OPENAI_API_KEY:
    print("ERROR: OPENAI_API_KEY not set", file=sys.stderr)

openai.api_key = OPENAI_API_KEY

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)

def send_telegram(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logging.info("Telegram not configured.")
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML"}
    try:
        requests.post(url, json=payload, timeout=6)
    except Exception as e:
        logging.exception("Telegram send failed")

def ask_ai_validate(signal_payload):
    prompt = f"""
You are HugoTradingAssistant (rules: max risk per trade {MAX_RISK_PCT_GLOBAL}%).
Input JSON (tradingview): {json.dumps(signal_payload)}
Task: Validate and convert to final execution order. Output JSON EXACTLY with:
{{
  "instrument": "...",
  "timeframe": "...",
  "signal": "BUY|SELL|WAIT",
  "entry": null or number,
  "sl": null or number,
  "tp": null or number,
  "risk_pct": number,
  "confidence": number (0-100),
  "reason": "short explanation"
}}
Rules: if insufficient data -> signal=WAIT. Ensure risk_pct <= {MAX_RISK_PCT_GLOBAL}.
"""
    try:
        resp = openai.ChatCompletion.create(
            model="gpt-5-thinking-mini",
            messages=[{"role":"system","content":"You are a strict trading assistant."},
                      {"role":"user","content":prompt}],
            temperature=0.0,
            max_tokens=400
        )
        txt = resp["choices"][0]["message"]["content"]
        start = txt.find('{')
        end = txt.rfind('}')
        if start==-1 or end==-1:
            raise ValueError("No JSON found in AI response")
        jtxt = txt[start:end+1]
        out = json.loads(jtxt)
        return out
    except Exception as e:
        logging.exception("AI validation failed")
        return {"instrument": signal_payload.get("instrument","XAUUSD"),
                "timeframe": signal_payload.get("timeframe","H1"),
                "signal": "WAIT", "entry": None, "sl": None, "tp": None,
                "risk_pct":0.0, "confidence": 0, "reason": "AI error"}

def execute_oanda(order):
    if not OANDA_TOKEN or not OANDA_ACCOUNT_ID:
        raise RuntimeError("OANDA credentials missing")
    base = "https://api-fxpractice.oanda.com/v3/accounts"
    side = "buy" if order["signal"]=="BUY" else "sell"
    units = int(os.getenv("OANDA_DEFAULT_UNITS", "1"))
    data = {
        "order": {
            "instrument": order["instrument"].replace("/", "_"),
            "units": str(units if side=="buy" else -units),
            "type": "MARKET",
            "timeInForce": "FOK",
            "positionFill": "DEFAULT",
        }
    }
    tradesurl = f"{base}/{OANDA_ACCOUNT_ID}/orders"
    headers = {"Authorization": f"Bearer {OANDA_TOKEN}", "Content-Type":"application/json"}
    r = requests.post(tradesurl, headers=headers, json=data, timeout=10)
    if r.status_code not in (200,201):
        logging.error("OANDA order failed: %s %s", r.status_code, r.text)
        return False, r.text
    return True, r.json()

def execute_ccxt(order):
    if not CCXT_EXCHANGE:
        raise RuntimeError("CCXT exchange not configured")
    if ccxt is None:
        raise RuntimeError("ccxt library not available")
    ex = getattr(ccxt, CCXT_EXCHANGE)({
        "apiKey": CCXT_API_KEY,
        "secret": CCXT_API_SECRET,
        "enableRateLimit": True
    })
    symbol = order["instrument"]
    side = "buy" if order["signal"]=="BUY" else "sell"
    amount = float(os.getenv("CCXT_DEFAULT_AMOUNT", "0.001"))
    try:
        res = ex.create_market_order(symbol, side, amount)
        return True, res
    except Exception as e:
        logging.exception("CCXT order failed")
        return False, str(e)

@app.route("/signal", methods=["POST"])
def receive_signal():
    data = request.get_json(force=True)
    secret = data.get("secret","")
    if WEBHOOK_JSON_SECRET and secret != WEBHOOK_JSON_SECRET:
        return jsonify({"ok":False, "error":"invalid secret"}), 403
    ts = datetime.now(timezone.utc).isoformat()
    logging.info("Received signal: %s", json.dumps({"ts":ts,"payload":data}))

    ai_out = ask_ai_validate(data)

    if ai_out.get("signal") == "WAIT" or ai_out.get("confidence",0) < 35:
        send_telegram(f"⏸️ <b>WAIT</b> from AI for {ai_out.get('instrument')}\nReason: {ai_out.get('reason')}")
        return jsonify({"ok": True, "result":"wait", "ai": ai_out})

    exec_result = {"executed": False, "note": "not executed"}
    if not ALLOW_REAL_TRADES:
        exec_result = {"executed": False, "note": "ALLOW_REAL_TRADES=false (safe mode)"}
    else:
        try:
            if EXEC_MODE.upper() == "OANDA":
                ok, res = execute_oanda(ai_out)
            else:
                ok, res = execute_ccxt(ai_out)
            exec_result = {"executed": ok, "result": res}
        except Exception as e:
            exec_result = {"executed": False, "error": str(e)}

    tg_msg = (f"🔥 <b>Signal</b> {ai_out.get('instrument')} {ai_out.get('timeframe')}\n"
              f"Action: <b>{ai_out.get('signal')}</b> Entry:{ai_out.get('entry')} SL:{ai_out.get('sl')} TP:{ai_out.get('tp')}\n"
              f"Risk:{ai_out.get('risk_pct')}% | Conf:{ai_out.get('confidence')}%\n"
              f"Reason: {ai_out.get('reason')}\nExec: {exec_result.get('executed')} — {exec_result.get('note','')}")
    threading.Thread(target=send_telegram, args=(tg_msg,)).start()

    with open("signals_executed_log.jsonl","a") as f:
        f.write(json.dumps({"ts":ts,"ai":ai_out,"exec":exec_result})+"\n")

    return jsonify({"ok": True, "ai": ai_out, "exec": exec_result})

if __name__ == "__main__":
    port = int(os.getenv("PORT","5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
