"""
╭──────────────────────────────────────────────────────────────────────╮
│  conversation.py · El corazón del bot: de un mensaje a una respuesta  │
╰──────────────────────────────────────────────────────────────────────╯

WhatsApp (api.py), Telegram (telegram_bot.py) y la burbuja web (web_chat.py)
llaman todos a process_incoming_message(). Ninguno sabe de bases de datos
ni de modelos: solo entregan el texto y reciben la respuesta.

    1. guardar al usuario, su conversación y su mensaje      (Postgres)
    2. armar la memoria: resumen + mensajes recientes        (app/memoria.py)
    3. buscar la información oficial que sirve               (RAG, app/rag.py)
    4. preguntarle al modelo                                 (app/llm.py)
    5. guardar la respuesta y, si toca, rehacer el resumen

Leyenda:  ⭐ interesante · 🔧 para probar · 📦 estándar (no hace falta moverle)
"""
import asyncio
import logging

from app import continuar, memoria, rag, settings
from app.database.connection import get_pool
from app.llm import generate_response

log = logging.getLogger("biaani.memoria")


async def process_incoming_message(
    platform: str,
    platform_user_id: str,
    display_name: str | None,
    text: str,
    platform_message_id: str | None = None,
    extra: dict | None = None,
) -> str | None:
    """
    Devuelve la respuesta, o None si no hay que contestar
    (mensaje repetido o piloto automático apagado).

    ⭐ Toma UNA foto de los ajustes (cfg) al empezar y la usa hasta el final:
       si en la página cambian el modelo a media respuesta, esta no se corta.
       Si hay una autoprueba del modelo en curso, el mensaje espera aquí.

    `extra` (opcional, lo usa la web): aquí se dejan datos para la página, por ahora
    extra["continuar"] = botones de WhatsApp/Telegram cuando la persona quiere pedir algo.
    """
    async with settings.turno() as cfg:
        return await _procesar(cfg, platform, platform_user_id, display_name,
                               text, platform_message_id, extra)


async def _procesar(cfg, platform, platform_user_id, display_name, text, platform_message_id, extra=None):
    pool = get_pool()

    # ──────────────────────────────────────────────────────────────────
    # 1. GUARDAR  📦  (SQL de toda la vida: "insertar o, si ya existe, recuperar")
    # ──────────────────────────────────────────────────────────────────
    # Todo en una transacción: o se guarda todo, o nada.
    async with pool.acquire() as conn, conn.transaction():

        # Usuario: uno por (plataforma, id en esa plataforma). Si ya existe,
        # solo se actualiza el nombre cuando llega uno.
        user_id = await conn.fetchval("""
            INSERT INTO users (platform, platform_user_id, display_name)
            VALUES ($1, $2, $3)
            ON CONFLICT (platform, platform_user_id)
            DO UPDATE SET display_name = COALESCE(EXCLUDED.display_name, users.display_name)
            RETURNING id
        """, platform, platform_user_id, display_name)

        # Conversación: una por usuario. Trae también su memoria larga.
        conv = await conn.fetchrow("""
            INSERT INTO conversations (user_id) VALUES ($1)
            ON CONFLICT (user_id) DO UPDATE SET updated_at = NOW()
            RETURNING id, summary, resumen_hasta
        """, user_id)
        conversation_id = conv["id"]

        # ¿Viene de la burbuja web con una referencia (WEB-XXXXXX)? Se copia aquí la
        # conversación web, antes del mensaje nuevo (ver app/continuar.py).
        if platform != "web":
            codigo = continuar.buscar_referencia(text)
            if codigo:
                await continuar.vincular(conn, codigo, user_id, conversation_id)

        # El mensaje. WhatsApp reintenta si tardamos: con el id de la plataforma
        # y ON CONFLICT DO NOTHING, un mensaje repetido no se contesta dos veces.
        nuevo = await conn.fetchval("""
            INSERT INTO messages (conversation_id, role, content, platform_message_id)
            VALUES ($1, 'user', $2, $3)
            ON CONFLICT DO NOTHING
            RETURNING id
        """, conversation_id, text, platform_message_id)
        if nuevo is None:
            return None   # ya lo habíamos recibido

        # Los últimos mensajes, del más nuevo al más viejo (cfg.historial = tope)
        filas = await conn.fetch("""
            SELECT id, role, content FROM messages
            WHERE conversation_id = $1
            ORDER BY id DESC
            LIMIT $2
        """, conversation_id, cfg.historial)

    # ──────────────────────────────────────────────────────────────────
    # 2. MEMORIA  ⭐  resumen + solo lo que el resumen aún no cubre
    # ──────────────────────────────────────────────────────────────────
    # Sin resumen (resumen_hasta = 0) todos los mensajes son "pendientes":
    # se manda el historial normal. Con resumen, solo los posteriores a él,
    # más RECIENTES_MIN para no perder el hilo.
    pendientes = sum(1 for f in filas if f["id"] > conv["resumen_hasta"])
    recientes = filas[:max(pendientes, memoria.RECIENTES_MIN)]
    messages = [{"role": f["role"], "content": f["content"]} for f in reversed(recientes)]
    summary = conv["summary"]

    log.info("%s:%s → conversación %s · %d mensajes al LLM (%d sin resumir) · resumen %d chars",
             platform, platform_user_id, conversation_id, len(messages), pendientes, len(summary))

    # Piloto automático apagado desde el panel: el mensaje queda guardado y nadie contesta
    if not cfg.piloto_automatico:
        log.info("piloto automático APAGADO: no se contesta a %s:%s", platform, platform_user_id)
        return None

    # Web + intención de pedido: no se pasa por el modelo. Mensaje fijo y botones para
    # seguir por WhatsApp/Telegram con una referencia (app/continuar.py). Los pedidos se
    # registran en Google Sheets desde la plataforma, no aquí.
    if platform == "web" and continuar.es_pedido(text):
        async with pool.acquire() as conn, conn.transaction():
            datos = continuar.enlaces(await continuar.referencia_para(conn, user_id))
            respuesta = continuar.mensaje(datos)
            await conn.execute(
                "INSERT INTO messages (conversation_id, role, content, metadata) VALUES ($1, 'assistant', $2, $3::jsonb)",
                conversation_id, respuesta, continuar.metadata_enlaces(datos))
            await conn.execute(
                "UPDATE conversations SET updated_at = NOW() WHERE id = $1", conversation_id)
        log.info("web:%s quiere pedir → referencia %s", platform_user_id[:10], datos["ref"])
        if extra is not None:
            extra["continuar"] = datos
        return respuesta

    # ──────────────────────────────────────────────────────────────────
    # 3. RAG: solo los fragmentos de conocimiento que tienen que ver
    # ──────────────────────────────────────────────────────────────────
    # ⭐ Se busca con la pregunta anterior + la actual, para que un seguimiento
    #    como "¿y cuánto cuesta?" encuentre el taller del que se venía hablando.
    # 🔧 Prueba: buscar también con el resumen (consulta = summary + text).
    anteriores = [m["content"] for m in messages[:-1] if m["role"] == "user"]
    consulta = "\n".join(anteriores[-1:] + [text])
    company_context = await asyncio.to_thread(rag.buscar, consulta, cfg.rag_top_k, cfg.rag_max_dist)

    # ──────────────────────────────────────────────────────────────────
    # 4. EL MODELO  (en un hilo: tarda segundos y no debe frenar a los demás)
    # ──────────────────────────────────────────────────────────────────
    respuesta = await asyncio.to_thread(
        generate_response, messages, None, company_context, summary, cfg)

    # ──────────────────────────────────────────────────────────────────
    # 5. GUARDAR LA RESPUESTA y, si ya se juntaron suficientes, resumir
    # ──────────────────────────────────────────────────────────────────
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(
            "INSERT INTO messages (conversation_id, role, content) VALUES ($1, 'assistant', $2)",
            conversation_id, respuesta)
        await conn.execute(
            "UPDATE conversations SET updated_at = NOW() WHERE id = $1", conversation_id)

    await memoria.resumir_si_toca(conversation_id, cfg)   # en segundo plano
    return respuesta
