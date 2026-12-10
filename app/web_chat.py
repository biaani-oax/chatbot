"""Canal "web": la burbuja de chat de la página de Biaani.

La página (biaani-oax/webpage → plataforma) llama a POST /web/mensaje desde el mismo
servidor, con la llave compartida WEB_CHAT_TOKEN. Este puerto está publicado por
Tailscale Funnel (por el webhook de Meta), así que SIN la llave la ruta responde 404:
nadie de internet puede usarla directo.

Cada visitante llega con un identificador al azar (cookie en su navegador) y se guarda
como users.platform = 'web'. Pendientes: borrar conversaciones web viejas y pasar
la conversación a WhatsApp/Telegram si la persona sigue por ahí.
"""
import hmac
import os
import re

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.conversation import process_incoming_message

WEB_CHAT_TOKEN = os.getenv("WEB_CHAT_TOKEN", "")
router = APIRouter()


class MensajeWeb(BaseModel):
    visitante: str = Field(min_length=24, max_length=64)
    texto: str = Field(min_length=1, max_length=1000)


@router.post("/web/mensaje")
async def mensaje_web(request: Request, m: MensajeWeb):
    llave = request.headers.get("x-biaani-token", "")
    if len(WEB_CHAT_TOKEN) < 32 or not hmac.compare_digest(llave, WEB_CHAT_TOKEN):
        raise HTTPException(status_code=404)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", m.visitante):
        raise HTTPException(status_code=422, detail="visitante no válido")
    print(f"[WEB] Mensaje de {m.visitante[:10]}…: {m.texto[:60]!r}")
    respuesta = await process_incoming_message(
        platform="web",
        platform_user_id=m.visitante,
        display_name=None,
        text=m.texto,
    )
    return {"respuesta": respuesta}
