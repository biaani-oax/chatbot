import asyncio
import logging

from app.database.connection import get_pool
from app import rag
from app import settings
from app import continuar
from app.llm import generate_response

# Memoria (cfg.historial), RAG, modelo y piloto automático vienen de los ajustes
# en vivo (app/settings.py): se cambian desde la página o /admin.

log = logging.getLogger("biaani.memoria")


async def process_incoming_message(
    platform: str,
    platform_user_id: str,
    display_name: str,
    text: str,
    platform_message_id: str = None,
    extra: dict = None,
):
    """
    Procesa un mensaje recibido desde WhatsApp, Telegram o la burbuja web.
    Guarda tanto el mensaje del usuario como la respuesta del asistente.

    `extra` (opcional, lo usa la web): aquí se dejan datos para la página, por ahora
    extra["continuar"] = botones de WhatsApp/Telegram cuando la persona quiere pedir algo.

    Toma UNA foto de la configuración al empezar (cfg) y la usa hasta el final:
    si en la página de admin cambian el modelo o el prompt a media respuesta,
    esta respuesta no se corta. Si hay una autoprueba en curso, espera aquí.
    """
    async with settings.turno() as cfg:
        return await _procesar(cfg, platform, platform_user_id, display_name,
                               text, platform_message_id, extra)


async def _procesar(cfg, platform, platform_user_id, display_name, text, platform_message_id, extra=None):

    pool = get_pool()

    async with pool.acquire() as conn:

        async with conn.transaction():

            # 1. Registrar o recuperar al usuario
            user = await conn.fetchrow("""
                INSERT INTO users (
                    platform,
                    platform_user_id,
                    display_name
                )
                VALUES ($1, $2, $3)

                ON CONFLICT (platform, platform_user_id)
                DO UPDATE SET
                    display_name = COALESCE(
                        EXCLUDED.display_name,
                        users.display_name
                    )

                RETURNING id;
            """, platform, platform_user_id, display_name)

            user_id = user["id"]

            # 2. Crear o recuperar su conversación
            conversation = await conn.fetchrow("""
                INSERT INTO conversations (user_id)
                VALUES ($1)

                ON CONFLICT (user_id)
                DO UPDATE SET updated_at = NOW()

                RETURNING id, summary;
            """, user_id)

            conversation_id = conversation["id"]
            summary = conversation["summary"]

            # 2b. ¿Viene de la burbuja web con una referencia (WEB-XXXXXX)? Se copia la
            #     conversación web aquí, antes del mensaje nuevo (ver app/continuar.py).
            if platform != "web":
                codigo = continuar.buscar_referencia(text)
                if codigo:
                    await continuar.vincular(conn, codigo, user_id, conversation_id)

            # 3. Guardar el mensaje recibido
            if platform_message_id:
                inserted = await conn.fetchrow("""
                    INSERT INTO messages (
                        conversation_id,
                        role,
                        content,
                        platform_message_id
                    )
                    VALUES ($1, 'user', $2, $3)

                    ON CONFLICT DO NOTHING

                    RETURNING id;
                """, conversation_id, text, platform_message_id)

                # Si ya existía, no procesamos ni respondemos otra vez
                if inserted is None:
                    return None

            else:
                await conn.execute("""
                    INSERT INTO messages (
                        conversation_id,
                        role,
                        content
                    )
                    VALUES ($1, 'user', $2);
                """, conversation_id, text)

            # 4. Recuperar el historial reciente
            rows = await conn.fetch("""
                SELECT role, content
                FROM messages
                WHERE conversation_id = $1
                ORDER BY created_at DESC, id DESC
                LIMIT $2;
            """, conversation_id, cfg.historial)

    log.info("%s:%s → user_id=%s conversation_id=%s · %d mensajes recuperados (límite %d) · resumen %d chars",
             platform, platform_user_id, user_id, conversation_id, len(rows),
             cfg.historial, len(summary or ""))

    # Piloto automático apagado desde el panel: el mensaje queda guardado y nadie contesta
    if not cfg.piloto_automatico:
        log.info("piloto automático APAGADO: no se contesta a %s:%s", platform, platform_user_id)
        return None

    # Web + intención de pedido: no se pasa por el modelo. Mensaje fijo y botones para
    # seguir por WhatsApp/Telegram con una referencia (app/continuar.py). Los pedidos se
    # registran en Google Sheets desde la plataforma, no aquí.
    if platform == "web" and continuar.es_pedido(text):
        async with pool.acquire() as conn:
            async with conn.transaction():
                datos = continuar.enlaces(await continuar.referencia_para(conn, user_id))
                respuesta = continuar.mensaje(datos)
                await conn.execute("""
                    INSERT INTO messages (conversation_id, role, content, metadata)
                    VALUES ($1, 'assistant', $2, $3::jsonb);
                """, conversation_id, respuesta, continuar.metadata_enlaces(datos))
                await conn.execute("UPDATE conversations SET updated_at = NOW() WHERE id = $1;",
                                   conversation_id)
        log.info("web:%s quiere pedir → referencia %s", platform_user_id[:10], datos["ref"])
        if extra is not None:
            extra["continuar"] = datos
        return respuesta

    # La consulta anterior devuelve los mensajes del más reciente al antiguo.
    # Ollama necesita recibirlos en orden cronológico.
    messages = [
        {
            "role": row["role"],
            "content": row["content"]
        }
        for row in reversed(rows)
    ]

    # 5. Recuperar SOLO los fragmentos relevantes a la pregunta (RAG).
    #    Se busca con la pregunta anterior + la actual para que un seguimiento
    #    como "¿y cuánto cuesta?" encuentre el taller del que se venía hablando.
    anteriores = [m["content"] for m in messages[:-1] if m["role"] == "user"]
    consulta = "\n".join(anteriores[-1:] + [text])
    company_context = await asyncio.to_thread(
        rag.buscar, consulta, cfg.rag_top_k, cfg.rag_max_dist)

    # 6. Generar respuesta sin bloquear el event loop
    respuesta = await asyncio.to_thread(
        generate_response,
        messages,
        None,
        company_context,
        summary,
        cfg
    )

    # 7. Guardar respuesta del asistente
    async with pool.acquire() as conn:
        async with conn.transaction():

            await conn.execute("""
                INSERT INTO messages (
                    conversation_id,
                    role,
                    content
                )
                VALUES ($1, 'assistant', $2);
            """, conversation_id, respuesta)

            await conn.execute("""
                UPDATE conversations
                SET updated_at = NOW()
                WHERE id = $1;
            """, conversation_id)

    return respuesta