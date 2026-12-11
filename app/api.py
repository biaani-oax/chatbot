import os
import time
import asyncio
import logging
import httpx

from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

load_dotenv()  # primero se lee el .env, y solo después las variables

from app.logs import configurar_logs, corto
configurar_logs()  # antes de importar el resto, para que todos usen el mismo formato

from app.telegram_bot import construir_app
#from app.llm import generate_response

from app.database.connection import connect_db, close_db
from app.database.initialize import initialize_database
from app import rag
from app.tailscale import revisar_funnel
from app import settings
from app.admin import router as admin_router, revisar_token_al_arrancar

from app.conversation import process_incoming_message
from app.web_chat import router as web_router
# ==========================================
# CONFIGURACIÓN
# ==========================================
VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN")   # usa el nombre que ya tengas en tu .env
WHATSAPP_TOKEN = os.getenv("META_ACCESS_TOKEN")
PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID")

GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v26.0")

# Meta reintenta entregar webhooks hasta por días si el servidor estaba apagado.
# Mensajes más viejos que esto se ignoran (ni se guardan ni se contestan) (evita respuestas "fantasma").
MAX_EDAD_MENSAJE = int(os.getenv("MAX_EDAD_MENSAJE", "600"))  # segundos

log = logging.getLogger("biaani.whatsapp")
log_app = logging.getLogger("biaani")


def revisar_config_whatsapp():
    faltan = [nombre for nombre, valor in [
        ("META_VERIFY_TOKEN", VERIFY_TOKEN),
        ("META_ACCESS_TOKEN", WHATSAPP_TOKEN),
        ("WHATSAPP_PHONE_NUMBER_ID", PHONE_NUMBER_ID),
    ] if not valor]
    if faltan:
        log.warning("Faltan en el .env: %s. WhatsApp no podrá verificar el webhook o responder.",
                    ", ".join(faltan))
    else:
        log.info("WhatsApp configurado (número %s, Graph %s).", PHONE_NUMBER_ID, GRAPH_VERSION)
# ==========================================
# INICIALIZACIÓN DE TELEGRAM
# ==========================================
@asynccontextmanager
async def lifespan(app: FastAPI):

    log_app.info("Iniciando servidor Biaani (LOG_LEVEL=%s)...", os.getenv("LOG_LEVEL", "INFO").upper())

    # 0. Avisos de configuración: no detienen el arranque
    revisar_config_whatsapp()
    revisar_token_al_arrancar()
    await asyncio.to_thread(revisar_funnel)

    # 1. Conectar PostgreSQL
    await connect_db()
    log_app.info("PostgreSQL conectado.")

    try:
        # 2. Inicializar tablas y datos
        await initialize_database()

        # 2b. Borrar conversaciones de la burbuja web sin actividad (WEB_RETENCION_DIAS)
        from app.web_chat import limpiar_cada_dia
        limpieza = asyncio.create_task(limpiar_cada_dia())

        # 3. Indexar los md del submódulo en Chroma (solo si cambiaron)
        await asyncio.to_thread(rag.indexar)

        # 3b. Ajustes en vivo (bot_ajustes) + autoprueba del modelo en segundo
        #     plano: el webhook ya contesta 200 a Meta y los mensajes esperan
        #     a que termine (ver app/settings.py).
        tareas = [limpieza, *await settings.cargar()]

        # 4. Iniciar Telegram
        tg = construir_app()

        await tg.initialize()
        await tg.start()
        await tg.updater.start_polling()

        app.state.telegram_app = tg

        # Para el botón "Telegram" de la burbuja web (si no viene TELEGRAM_USUARIO en el .env)
        from app import continuar
        continuar.usar_usuario_telegram(tg.bot.username)

        log_app.info("Telegram iniciado (polling) como @%s.", tg.bot.username)
        log_app.info("Servidor Biaani listo.")

        try:
            yield

        finally:
            log_app.info("Deteniendo servidor Biaani...")
            for t in tareas:
                t.cancel()
            await tg.updater.stop()
            await tg.stop()
            await tg.shutdown()

    finally:
        # 5. Cerrar PostgreSQL
        await close_db()
# ==========================================
# APLICACIÓN FASTAPI
# ==========================================
app = FastAPI(
    title="Biaani Chatbot API",
    description="Webhook y API del chatbot Biaani",
    version="1.0.0",
    lifespan=lifespan
)

# Página de admin del sitio web → /admin (ver app/admin.py)
app.include_router(admin_router)

# Solo si la página de admin llama DIRECTO desde el navegador (otro dominio).
# Si la llama el backend del sitio, déjalo vacío.
ADMIN_CORS_ORIGINS = [o.strip() for o in os.getenv("ADMIN_CORS_ORIGINS", "").split(",") if o.strip()]
if ADMIN_CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ADMIN_CORS_ORIGINS,
        allow_methods=["GET", "PATCH", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Admin-Usuario"],
    )

# Canal "web": la burbuja de chat de la página (requiere WEB_CHAT_TOKEN en el .env)
app.include_router(web_router)

# --- Funciones auxiliares ---

def normalizar_mx(numero: str) -> str:
    # El webhook entrega 521 + 10 dígitos; la lista de destinatarios usa 52 + 10 dígitos
    if numero.startswith("521") and len(numero) == 13:
        return "52" + numero[3:]
    return numero

# ==========================================
# ENVÍO DE MENSAJES A WHATSAPP
# ==========================================
async def enviar_whatsapp(destino: str, texto: str):
    destino = normalizar_mx(destino)
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{PHONE_NUMBER_ID}/messages"
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                url,
                headers={"Authorization": f"Bearer {WHATSAPP_TOKEN}"},
                json={
                    "messaging_product": "whatsapp",
                    "to": destino,
                    "type": "text",
                    "text": {"body": texto[:4000]},
                },
            )
    except httpx.HTTPError as e:
        log.error("No se pudo enviar a %s (sin respuesta de Meta): %r", destino, e)
        return

    if r.is_success:
        log.info("→ enviado a %s (%s chars): %s", destino, len(texto), corto(texto))
        log.debug("Respuesta de Meta: %s", r.text)
    else:
        # 401 = token vencido; 131030 = número no está en la lista de prueba; etc.
        log.error("Meta rechazó el envío a %s: HTTP %s %s", destino, r.status_code, r.text)
# ==========================================
# PROCESAMIENTO DE MENSAJES
# ==========================================
async def procesar(data: dict):

    for entry in data.get("entry", []):

        for change in entry.get("changes", []):

            value = change.get("value", {})

            # Obtener nombres de los contactos
            contactos = {
                contacto.get("wa_id"): contacto.get(
                    "profile", {}
                ).get("name")
                for contacto in value.get("contacts", [])
            }

            for msg in value.get("messages", []):

                if msg.get("type") != "text":
                    continue

                numero = msg.get("from")
                texto = msg.get("text", {}).get("body", "")
                message_id = msg.get("id")

                if not numero or not texto or not message_id:
                    log.warning("Mensaje incompleto ignorado: %s", msg)
                    continue

                edad = time.time() - int(msg.get("timestamp", time.time()))
                if edad > MAX_EDAD_MENSAJE:
                    log.warning("Mensaje atrasado (%d s) de %s, no se contesta: %s",
                                int(edad), numero, corto(texto, 40))
                    continue

                log.info("← %s (%s): %s", numero, contactos.get(numero) or "?", corto(texto))
                t0 = time.perf_counter()

                try:

                    respuesta = await process_incoming_message(
                        platform="whatsapp",
                        platform_user_id=numero,
                        display_name=contactos.get(numero),
                        text=texto,
                        platform_message_id=message_id
                    )

                    # Si el mensaje ya fue procesado, no responder otra vez
                    if respuesta is None:
                        log.info("Mensaje %s sin respuesta (duplicado o piloto automático apagado).", message_id[-8:])
                        continue

                    log.debug("Respuesta generada en %.1f s", time.perf_counter() - t0)
                    await enviar_whatsapp(numero, respuesta.strip())

                except Exception:

                    log.exception("Error procesando mensaje de WhatsApp de %s (id=%s, texto=%s)",
                                  numero, message_id[-8:], corto(texto, 40))

                    await enviar_whatsapp(
                        numero,
                        "Tuve un problema al procesar tu mensaje. Intenta de nuevo."
                    )

# ==========================================
# VERIFICACIÓN DEL WEBHOOK DE META
# ==========================================
@app.get("/")
def home():
    return {"status": "online", "application": "Biaani Chatbot"}

@app.get("/webhook")
async def verify_webhook(request: Request):
    mode = request.query_params.get("hub.mode")
    token = request.query_params.get("hub.verify_token")
    challenge = request.query_params.get("hub.challenge")

    if not VERIFY_TOKEN:
        log.error("Meta intentó verificar el webhook pero falta META_VERIFY_TOKEN en el .env.")
    elif mode == "subscribe" and token == VERIFY_TOKEN:
        log.info("Webhook verificado por Meta (desde %s).", request.client.host if request.client else "?")
        return PlainTextResponse(challenge)
    elif mode != "subscribe":
        log.warning("Verificación del webhook rechazada: hub.mode=%r (se esperaba 'subscribe').", mode)
    else:
        log.warning("Verificación del webhook rechazada: hub.verify_token no coincide con "
                    "META_VERIFY_TOKEN del .env (llegó %d caracteres).", len(token or ""))

    raise HTTPException(status_code=403, detail="Verificación incorrecta")
# ==========================================
# RECEPCIÓN DE MENSAJES DE WHATSAPP
# ==========================================
@app.post("/webhook")
async def receive_webhook(request: Request, background: BackgroundTasks):
    try:
        data = await request.json()
    except ValueError:
        log.warning("POST /webhook con cuerpo que no es JSON; se ignora.")
        raise HTTPException(status_code=400, detail="JSON inválido")
    log.debug("Webhook recibido: %s", data)
    describir_evento(data)
    background.add_task(procesar, data)
    return {"status": "received"}


def describir_evento(data: dict):
    """
    Meta manda un webhook por cada MENSAJE entrante y además uno por cada
    ESTADO de los mensajes que envía el bot (sent, delivered, read, failed).
    Esos estados son los "fantasmas" que se veían en la consola: no son mensajes.
    """
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            hubo_algo = False
            for m in value.get("messages", []):
                hubo_algo = True
                log.info("Webhook: mensaje %s de %s id=%s", m.get("type"), m.get("from"), m.get("id", "")[-8:])
            for st in value.get("statuses", []):
                hubo_algo = True
                if st.get("status") == "failed":
                    log.error("Meta no pudo entregar el mensaje id=%s a %s: %s",
                              st.get("id", "")[-8:], st.get("recipient_id"), st.get("errors"))
                else:
                    log.debug("Webhook: estado '%s' de mensaje enviado id=%s",
                              st.get("status"), st.get("id", "")[-8:])
            if not hubo_algo:
                log.info("Webhook sin mensajes ni estados (campo '%s').", change.get("field"))

