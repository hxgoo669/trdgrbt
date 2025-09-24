import os
import json
import logging
from typing import Dict, Any

from fastapi import FastAPI, Request, HTTPException
from pydantic import BaseModel
from openai import OpenAI
import asyncio
import httpx

# Telegram (facultatif si tu l'utilises)
TELEGRAM_BOT_TOKEN = os.getenv("8457739772:AAFOOHq4PHygJ9M3gXvo2dyui-6MmhwLq9U", "")
TELEGRAM_CHAT_ID   = os.getenv("1152050920", "")

# Sécurité (facultatif)
WEBHOOK_JSON_SECRET = os.getenv("hxgoo_scrt_669", "")

# Modèle IA (adapte si tu veux)
MODEL_NAME = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Client OpenAI v1
client = OpenAI(api_key=os.environ.get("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"))

app = FastAPI()
logger = logging.getLogger("agent")
logging.basicConfig(level=logging.INFO)


class SignalPayload(BaseModel):
    # Le JSON que tu envoies depuis TradingView (msg)
    symbol: str | None = None
    tf: str | None = None
    event: str | None = None
    context: Dict[str, Any] | None = None
    # Permet aussi de passer un ping simple {"ping":"test"}
    ping: str | None = None


async def send_telegram(text: str):
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        logger.info("Telegram not configured; skipping send.")
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    async with httpx.AsyncClient(timeout=10) as sess:
        r = await sess.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": text})
        if r.status_code >= 300:
            logger.error(f"Telegram error {r.status_code}: {r.text}")


def build_validation_prompt(payload: Dict[str, Any]) -> list[Dict[str, str]]:
    # Ajuste le prompt selon tes règles métier
    content = (
        "Tu es un validateur de signaux. "
        "Analyse ce JSON et réponds STRICTEMENT 'OK' ou 'REJECT' "
        "selon la cohérence basique des champs.\n\n"
        f"JSON:\n{json.dumps(payload, ensure_ascii=False)}"
    )
    return [
        {"role": "system", "content": "Tu vérifies la cohérence de signaux de trading."},
        {"role": "user", "content": content},
    ]


def ask_ai_validate(payload: Dict[str, Any]) -> str:
    """Appelle l'IA via OpenAI v1 pour valider le signal."""
    messages = build_validation_prompt(payload)
    resp = client.chat.completions.create(
        model=MODEL_NAME,
        messages=messages,
        temperature=0
    )
    answer = resp.choices[0].message.content.strip()
    logger.info(f"AI validation answer: {answer}")
    return answer


@app.post("/signal")
async def signal_endpoint(req: Request):
    # 1) Lecture JSON brute (TradingView envoie du texte)
    try:
        raw = await req.body()
        body_text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
        data: Dict[str, Any] = json.loads(body_text)
    except Exception as e:
        logger.exception("Invalid JSON")
        raise HTTPException(status_code=400, detail="Invalid JSON")

    # 2) Secret (si activé)
    if WEBHOOK_JSON_SECRET:
        header_secret = req.headers.get("x-webhook-secret", "")
        if header_secret != WEBHOOK_JSON_SECRET:
            logger.error("Invalid webhook secret")
            raise HTTPException(status_code=401, detail="Unauthorized")

    # 3) Ping simple
    if data.get("ping"):
        await send_telegram("✅ Ping reçu par /signal")
        return {"ok": True, "echo": data.get("ping")}

    # 4) Validation IA
    try:
        verdict = ask_ai_validate(data)
    except Exception as e:
        logger.exception("AI validation failed")
        raise HTTPException(status_code=500, detail="AI validation failed")

    # 5) Notification
    if verdict.upper().startswith("OK"):
        await send_telegram(f"✅ Signal OK\n{json.dumps(data)[:2000]}")
        return {"ok": True, "validated": True}
    else:
        await send_telegram(f"❌ Signal rejeté\n{json.dumps(data)[:2000]}")
        return {"ok": True, "validated": False}


@app.get("/")
async def health():
    return {"status": "ok"}
