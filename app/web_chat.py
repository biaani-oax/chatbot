"""
╭──────────────────────────────────────────────────────────────────────╮
│  web_chat.py · Canal "web": la burbuja de chat de la página           │
╰──────────────────────────────────────────────────────────────────────╯

La página (biaani-oax/webpage → plataforma) llama a POST /web/mensaje desde el mismo
servidor, con la llave compartida WEB_CHAT_TOKEN. Este puerto está publicado por
Tailscale Funnel (por el webhook de Meta), así que SIN la llave la ruta responde 404:
nadie de internet puede usarla directo.

Cada visitante llega con un identificador al azar (cookie en su navegador) y se guarda
como users.platform = 'web'. Las conversaciones web sin mensajes en WEB_RETENCION_DIAS
(30 por defecto) se borran solas una vez al día. Pasar la conversación a
WhatsApp/Telegram si la persona sigue por ahí: listo en app/continuar.py (si quiere
hacer un pedido, la respuesta trae "continuar" con botones y una referencia WEB-XXXXXX).
"""
import logging
import asyncio
import hmac
import os
import re

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.conversation import process_incoming_message
from app.database.connection import get_pool

log = logging.getLogger("biaani.web")

WEB_CHAT_TOKEN = os.getenv("WEB_CHAT_TOKEN", "")
WEB_RETENCION_DIAS = int(os.getenv("WEB_RETENCION_DIAS", "30"))   # 0 = nunca borrar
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
    log.info(f"Mensaje de {m.visitante[:10]}…: {m.texto[:60]!r}")
    extra = {}
    respuesta = await process_incoming_message(
        platform="web",
        platform_user_id=m.visitante,
        display_name=None,
        text=m.texto,
        extra=extra,
    )
    # "continuar" solo viene cuando la persona quiere pedir algo (app/continuar.py)
    return {"respuesta": respuesta, **extra}


async def borrar_web_viejas() -> int:
    """Borra visitantes web (y por cascada sus conversaciones y mensajes) sin actividad
    en WEB_RETENCION_DIAS. Solo toca platform = 'web'; WhatsApp y Telegram no se tocan."""
    if WEB_RETENCION_DIAS <= 0:
        return 0
    borrados = await get_pool().fetchval("""
        WITH viejos AS (
            DELETE FROM users u
            WHERE u.platform = 'web'
              AND u.created_at < NOW() - make_interval(days => $1)
              AND NOT EXISTS (
                  SELECT 1 FROM conversations c JOIN messages m ON m.conversation_id = c.id
                  WHERE c.user_id = u.id AND m.created_at >= NOW() - make_interval(days => $1))
            RETURNING 1)
        SELECT count(*) FROM viejos
    """, WEB_RETENCION_DIAS)
    if borrados:
        log.info(f"Borradas {borrados} conversaciones web sin actividad en {WEB_RETENCION_DIAS} días")
    return borrados


async def limpiar_cada_dia():
    """Corre al arrancar y luego cada 24 h, mientras el bot esté encendido."""
    while True:
        try:
            await borrar_web_viejas()
        except Exception as e:
            log.warning(f"No se pudieron borrar conversaciones viejas: {e}")
        await asyncio.sleep(24 * 3600)
