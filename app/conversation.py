import asyncio
import logging
import os

from app.database.connection import get_pool
from app import ajustes, rag
from app.llm import generate_response


# Mensajes (usuario + bot) que se le pasan al LLM como memoria de la conversación.
# Ahora se calibra desde el panel de la página (ajustes "historial"); este es el valor del .env.
MAX_HISTORY_MESSAGES = int(os.getenv("MAX_HISTORY_MESSAGES", "10"))

log = logging.getLogger("biaani.memoria")


async def process_incoming_message(
    platform: str,
    platform_user_id: str,
    display_name: str,
    text: str,
    platform_message_id: str = None
):
    """
    Procesa un mensaje recibido desde WhatsApp o Telegram.
    Guarda tanto el mensaje del usuario como la respuesta del asistente.
    """

    pool = get_pool()
    a = await ajustes.actuales()          # modelo, temperatura, prompt… (panel de la página)
    max_historial = a["historial"]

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
            """, conversation_id, max_historial)

    log.info("%s:%s → user_id=%s conversation_id=%s · %d mensajes recuperados (límite %d) · resumen %d chars",
             platform, platform_user_id, user_id, conversation_id, len(rows),
             max_historial, len(summary or ""))

    # Piloto automático apagado desde el panel: el mensaje queda guardado y nadie contesta
    if not a["piloto_automatico"]:
        log.info("piloto automático APAGADO: no se contesta a %s:%s", platform, platform_user_id)
        return None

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
    company_context = await asyncio.to_thread(rag.buscar, consulta, a["rag_top_k"], a["rag_max_dist"])

    # 6. Generar respuesta sin bloquear el event loop
    respuesta = await asyncio.to_thread(
        generate_response,
        messages,
        a["modelo"],
        company_context,
        summary,
        a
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