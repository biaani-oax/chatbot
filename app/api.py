"""
╭──────────────────────────────────────────────────────────────────────╮
│  api.py · El servidor: WhatsApp entra por aquí y aquí se prende todo  │
╰──────────────────────────────────────────────────────────────────────╯

Se arranca con `python -m app --debug 1` (ver app/__main__.py) o con el
servicio systemd. Al prender: Postgres → tablas → RAG → ajustes en vivo →
Telegram. Rutas:

    GET  /          ¿estás vivo?
    GET  /webhook   Meta verifica que el webhook es nuestro (una vez)
    POST /webhook   Meta entrega mensajes y estados de WhatsApp
    /admin/...      ajustes en vivo (app/admin.py)
    /web/mensaje    burbuja de chat de la página (app/web_chat.py)

La lógica del bot NO está aquí: está en app/conversation.py.

Leyenda:  ⭐ interesante · 🔧 para probar · 📦 estándar (no hace falta moverle)
"""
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

from app import logs
from app.logs import corto
logs.configurar_logs()  # antes de importar el resto, para que todos usen el mismo formato

from app import rag, settings
from app.admin import router as admin_router, revisar_token_al_arrancar
from app.conversation import process_incoming_message
from app.database.connection import connect_db, close_db
from app.database.initialize import initialize_database
from app.tailscale import revisar_funnel
from app.telegram_bot import construir_app
from app.web_chat import limpiar_cada_dia, router as web_router

# ──────────────────────────────────────────────────────────────────────
# 1. CONFIGURACIÓN  (todo sale del .env)
# ──────────────────────────────────────────────────────────────────────
VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN")   # usa el nombre que ya tengas en tu .env
WHATSAPP_TOKEN = os.getenv("META_ACCESS_TOKEN")
PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID")

GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v26.0")

# Meta reintenta entregar webhooks hasta por días si el servidor estaba apagado.
# Mensajes más viejos que esto se ignoran (ni se guardan ni se contestan) (evita respuestas "fantasma").
MAX_EDAD_MENSAJE = int(os.getenv("MAX_EDAD_MENSAJE", "600"))  # segundos

log = logging.getLogger("biaani.whatsapp")
log_app = logging.getLogger("biaani")

# Un solo cliente HTTP para Meta (reusa la conexión); se cierra al apagar.
_meta = httpx.AsyncClient(timeout=30)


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
# ──────────────────────────────────────────────────────────────────────
# 2. ARRANQUE Y APAGADO  ⭐ el orden en que se prende todo
# ──────────────────────────────────────────────────────────────────────
# 📦 `lifespan` es el patrón estándar de FastAPI: lo de antes del `yield` corre
#    al arrancar, lo de después al apagar.
@asynccontextmanager
async def lifespan(app: FastAPI):

    log_app.info("Iniciando servidor Biaani (%s)...", logs.describir())

    # 0. Avisos de configuración: no detienen el arranque
    revisar_config_whatsapp()
    revisar_token_al_arrancar()
    await asyncio.to_thread(revisar_funnel)

    # 1. Conectar PostgreSQL
    await connect_db()
    log_app.info("PostgreSQL conectado.")
    tareas: list[asyncio.Task] = []

    try:
        # 2. Inicializar tablas y datos
        await initialize_database()

        # 2b. Borrar conversaciones de la burbuja web sin actividad (WEB_RETENCION_DIAS)
        tareas.append(asyncio.create_task(limpiar_cada_dia()))

        # 3. Indexar los md del submódulo en Chroma (solo si cambiaron)
        await asyncio.to_thread(rag.indexar)

        # 3b. Ajustes en vivo (bot_ajustes) + autoprueba del modelo en segundo
        #     plano: el webhook ya contesta 200 a Meta y los mensajes esperan
        #     a que termine (ver app/settings.py).
        tareas += await settings.cargar()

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
            await tg.updater.stop()
            await tg.stop()
            await tg.shutdown()

    finally:
        # 5. Tareas de fondo, cliente de Meta y PostgreSQL (también si el arranque falló)
        for t in tareas:
            t.cancel()
        await _meta.aclose()
        await close_db()
# ──────────────────────────────────────────────────────────────────────
# 3. LA APLICACIÓN  📦 FastAPI estándar: se arma igual en cualquier proyecto
# ──────────────────────────────────────────────────────────────────────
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

def cambios(data: dict):
    """Cada `value` del webhook de Meta (entry[].changes[]) junto con su `field`."""
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            yield change.get("field"), change.get("value", {})


def normalizar_mx(numero: str) -> str:
    # El webhook entrega 521 + 10 dígitos; la lista de destinatarios usa 52 + 10 dígitos
    if numero.startswith("521") and len(numero) == 13:
        return "52" + numero[3:]
    return numero

# ──────────────────────────────────────────────────────────────────────
# 4. ENVIAR A WHATSAPP  📦 la API de Meta (Graph) siempre se llama así
# ──────────────────────────────────────────────────────────────────────
async def enviar_whatsapp(destino: str, texto: str):
    destino = normalizar_mx(destino)
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{PHONE_NUMBER_ID}/messages"
    try:
        r = await _meta.post(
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
# ──────────────────────────────────────────────────────────────────────
# 5. PROCESAR LO QUE LLEGA  ⭐ filtros antes de gastar tiempo del LLM
# ──────────────────────────────────────────────────────────────────────
async def procesar(data: dict):
    for _, value in cambios(data):
        contactos = {c.get("wa_id"): c.get("profile", {}).get("name") for c in value.get("contacts", [])}

        for msg in value.get("messages", []):
            if msg.get("type") != "text":
                log.info("Mensaje de tipo '%s' de %s ignorado (solo se contesta texto).",
                         msg.get("type"), msg.get("from"))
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

            nombre = contactos.get(numero)
            log.info("← %s (%s): %s", numero, nombre or "?", corto(texto))
            t0 = time.perf_counter()
            try:
                respuesta = await process_incoming_message(
                    platform="whatsapp",
                    platform_user_id=numero,
                    display_name=nombre,
                    text=texto,
                    platform_message_id=message_id,
                )
                # None = ya procesado (Meta reintentó) o piloto automático apagado
                if respuesta is None:
                    log.info("Mensaje %s sin respuesta (duplicado o piloto automático apagado).", message_id[-8:])
                    continue
                log.debug("Respuesta generada en %.1f s", time.perf_counter() - t0)
                await enviar_whatsapp(numero, respuesta.strip())

            except Exception:
                log.exception("Error procesando mensaje de WhatsApp de %s (id=%s, texto=%s)",
                              numero, message_id[-8:], corto(texto, 40))
                await enviar_whatsapp(numero, "Tuve un problema al procesar tu mensaje. Intenta de nuevo.")

# ──────────────────────────────────────────────────────────────────────
# 6. RUTAS  📦 el "apretón de manos" de Meta: igual en cualquier bot de WhatsApp
# ──────────────────────────────────────────────────────────────────────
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
# ──────────────────────────────────────────────────────────────────────
# 7. EL WEBHOOK  ⭐ contestar 200 rápido y procesar después
# ──────────────────────────────────────────────────────────────────────
# Meta espera respuesta en pocos segundos; si tardamos, reintenta y manda el
# mismo mensaje otra vez. Por eso se contesta {"status": "received"} de una
# vez y el trabajo pesado va en `background` (BackgroundTasks de FastAPI).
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
    Los mensajes de texto ya los anuncia procesar() con "←"; aquí solo van en DEBUG.
    """
    for field, value in cambios(data):
        mensajes, estados = value.get("messages", []), value.get("statuses", [])
        for m in mensajes:
            log.debug("Webhook: mensaje %s de %s id=%s", m.get("type"), m.get("from"), m.get("id", "")[-8:])
        for st in estados:
            if st.get("status") == "failed":
                log.error("Meta no pudo entregar el mensaje id=%s a %s: %s",
                          st.get("id", "")[-8:], st.get("recipient_id"), st.get("errors"))
            else:
                log.debug("Webhook: estado '%s' de mensaje enviado id=%s",
                          st.get("status"), st.get("id", "")[-8:])
        if not mensajes and not estados:
            log.info("Webhook sin mensajes ni estados (campo '%s').", field)
