"""
╭──────────────────────────────────────────────────────────────────────╮
│  telegram_bot.py · Canal Telegram                                     │
╰──────────────────────────────────────────────────────────────────────╯
Lo prende api.py al arrancar. Solo puede haber UN proceso con el mismo
TELEGRAM_TOKEN: si corres uno a mano, detén antes el servicio.

Leyenda:  ⭐ interesante · 🔧 para probar · 📦 estándar (no hace falta moverle)
"""
import logging
import os
import time

from dotenv import load_dotenv

from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters
)

from app.conversation import process_incoming_message
from app.logs import corto


load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")

log = logging.getLogger("biaani.telegram")


# ──────────────────────────────────────────────────────────────────────
# 1. /start  🔧 el saludo cuando alguien abre el bot por primera vez
# ──────────────────────────────────────────────────────────────────────
async def start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if update.effective_user:
        log.info("/start de %s", update.effective_user.id)
    await update.message.reply_text(
        "¡Hola! Soy el asistente de Biaani. "
        "¿En qué te puedo ayudar?"
    )


# ──────────────────────────────────────────────────────────────────────
# 2. CADA MENSAJE DE TEXTO  ⭐ igual que WhatsApp: todo pasa por conversation.py
# ──────────────────────────────────────────────────────────────────────
async def responder(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    usuario = update.effective_user
    mensaje = update.message

    if not usuario or not mensaje or not mensaje.text:
        return

    nombre = " ".join(
        parte for parte in [usuario.first_name, usuario.last_name]
        if parte
    )

    log.info("← %s (%s): %s", usuario.id, nombre or "?", corto(mensaje.text))
    t0 = time.perf_counter()

    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id,
        action="typing"
    )

    try:
        respuesta = await process_incoming_message(
            platform="telegram",
            platform_user_id=str(usuario.id),
            display_name=nombre or None,
            text=mensaje.text,
            platform_message_id=f"{usuario.id}:{mensaje.message_id}"
        )

        # Un mensaje duplicado (o con piloto automático apagado) no genera respuesta
        if respuesta is None:
            log.info("Mensaje %s sin respuesta (duplicado o piloto automático apagado).", mensaje.message_id)
        else:
            await mensaje.reply_text(respuesta)
            log.info("→ enviado a %s en %.1f s (%s chars): %s", usuario.id,
                     time.perf_counter() - t0, len(respuesta), corto(respuesta))

    except Exception:
        log.exception("Error procesando mensaje de Telegram de %s (texto=%s)",
                      usuario.id, corto(mensaje.text, 40))

        await mensaje.reply_text(
            "Tuve un problema al procesar tu mensaje. "
            "Intenta de nuevo."
        )


# ──────────────────────────────────────────────────────────────────────
# 3. ARMADO DEL BOT  📦 python-telegram-bot estándar: handlers + polling
# ──────────────────────────────────────────────────────────────────────
# Polling = el bot le pregunta a Telegram cada rato "¿hay mensajes?".
# No necesita URL pública (a diferencia del webhook de WhatsApp).
async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Errores de Telegram fuera de los handlers (red, polling, conflicto de token...)."""
    log.error("Error de Telegram: %r", context.error, exc_info=context.error)


def construir_app():

    if not TELEGRAM_TOKEN:
        raise RuntimeError("Falta TELEGRAM_TOKEN en el archivo .env")

    tg = ApplicationBuilder().token(TELEGRAM_TOKEN).build()

    tg.add_handler(CommandHandler("start", start))

    tg.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            responder
        )
    )

    tg.add_error_handler(error_handler)

    return tg


if __name__ == "__main__":
    print(
        "Este módulo se inicia desde api.py "
        "o puede ejecutarse de forma independiente."
    )

    construir_app().run_polling()