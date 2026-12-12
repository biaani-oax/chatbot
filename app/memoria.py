"""
╭──────────────────────────────────────────────────────────────────────╮
│  memoria.py · Memoria larga: un resumen por conversación              │
╰──────────────────────────────────────────────────────────────────────╯

⭐ El problema: un modelo chico (3-4 B) se confunde y se alenta si le mandas
   20 mensajes de historial en cada turno. Mejor mandarle un RESUMEN corto
   y solo los últimos mensajes.

Cómo funciona (la tabla `conversations` guarda `summary` y `resumen_hasta`):

    conversación nueva          →  se mandan los últimos mensajes (como siempre)
    llegan a RESUMEN_CADA (10)  →  en segundo plano se hace el resumen
    a partir de ahí             →  resumen + solo los mensajes que aún no entran en él
    cada noche (systemd timer)  →  se actualizan los resúmenes que tengan algo nuevo

    resumen_hasta = id del último mensaje que ya está dentro del resumen.
    "Pendientes"  = mensajes con id mayor: los que el resumen todavía no cubre.

Uso a mano:
    python -m app.memoria             # actualiza todas las conversaciones con algo nuevo
    python -m app.memoria --ver 12    # muestra el resumen de la conversación 12
"""
import argparse
import asyncio
import logging
import os

from app import llm, settings
from app.database.connection import get_pool

log = logging.getLogger("biaani.memoria")


# ──────────────────────────────────────────────────────────────────────
# 1. PERILLAS  🔧  (en el .env; los valores de aquí son el default)
# ──────────────────────────────────────────────────────────────────────

# Cada cuántos mensajes pendientes (usuario + bot) se rehace el resumen.
# 🔧 Prueba 6, 10 o 16: menos = memoria más fresca pero más llamadas al LLM.
RESUMEN_CADA = int(os.getenv("RESUMEN_CADA", "10"))

# Mensajes que SIEMPRE se mandan aunque ya estén resumidos, para que el bot
# no pierda el hilo justo después de resumir ("¿y cuánto cuesta ESO?").
# 🔧 2 = la última pregunta y la última respuesta. Prueba 4.
RECIENTES_MIN = int(os.getenv("RESUMEN_RECIENTES", "2"))


# ──────────────────────────────────────────────────────────────────────
# 2. LAS INSTRUCCIONES PARA RESUMIR  ⭐
# ──────────────────────────────────────────────────────────────────────
# Lo más importante de este archivo: qué guarda la memoria.
# 🔧 Variantes para probar (cámbialas aquí y corre `python -m app.memoria --ver N`):
#    - Pedir una lista fija de campos: "Nombre: ... / Interés: ... / Pendiente: ..."
#    - Pedir menos palabras (60) si el modelo se extiende.
#    - Agregar "Si el cliente es menor de edad, anota la edad" u otro dato de negocio.
INSTRUCCIONES = """Resumes conversaciones de clientes con el asistente de Biaani STEAM Maker Space.

Te doy el resumen anterior (puede estar vacío) y los mensajes nuevos. Escribe UN resumen actualizado que junte los dos.

Guarda solo lo útil para atender mejor al cliente después:
- su nombre y para quién pregunta (por ejemplo, su hijo y su edad),
- qué le interesa (talleres, cursos, servicios, fechas),
- lo que ya se le respondió y lo que quedó pendiente.

Reglas: máximo 120 palabras, en español, frases cortas, sin saludos ni markdown. No inventes nada que no esté en el texto. Si algo cambió (por ejemplo, otro horario), guarda lo más reciente."""


# ──────────────────────────────────────────────────────────────────────
# 3. ACTUALIZAR EL RESUMEN DE UNA CONVERSACIÓN
# ──────────────────────────────────────────────────────────────────────

async def actualizar(conversation_id: int, cfg: settings.Config | None = None) -> bool:
    """Junta el resumen anterior + los mensajes pendientes en un resumen nuevo. True si cambió."""
    pool = get_pool()

    conv = await pool.fetchrow(
        "SELECT summary, resumen_hasta FROM conversations WHERE id = $1", conversation_id)
    pendientes = await pool.fetch("""
        SELECT id, role, content FROM messages
        WHERE conversation_id = $1 AND id > $2
        ORDER BY id
    """, conversation_id, conv["resumen_hasta"])

    if not pendientes:
        return False   # nada nuevo desde el último resumen

    # El texto que lee el LLM: resumen viejo + mensajes nuevos con "Cliente:" / "Asistente:"
    quien = {"user": "Cliente", "assistant": "Asistente"}
    charla = "\n".join(f"{quien.get(m['role'], m['role'])}: {m['content']}" for m in pendientes)
    texto = f"Resumen anterior:\n{conv['summary'] or '(vacío)'}\n\nMensajes nuevos:\n{charla}"

    # El LLM es lento y bloqueante: se corre en un hilo para no frenar al bot
    nuevo = (await asyncio.to_thread(llm.completar, INSTRUCCIONES, texto, cfg)).strip()
    if not nuevo:
        log.warning("conversación %s: el modelo devolvió un resumen vacío; se deja el anterior.",
                    conversation_id)
        return False

    # Solo se marcan como resumidos los mensajes que de verdad leyó el LLM:
    # si llegó otro mientras tanto, tiene id mayor y queda pendiente.
    await pool.execute(
        "UPDATE conversations SET summary = $2, resumen_hasta = $3 WHERE id = $1",
        conversation_id, nuevo, pendientes[-1]["id"])

    log.info("conversación %s: resumen actualizado con %d mensajes (%d chars).",
             conversation_id, len(pendientes), len(nuevo))
    log.debug("resumen de %s: %s", conversation_id, nuevo)
    return True


# ──────────────────────────────────────────────────────────────────────
# 4. RESUMEN AUTOMÁTICO (lo llama conversation.py después de cada respuesta)
# ──────────────────────────────────────────────────────────────────────

_en_curso: set[int] = set()   # conversaciones que se están resumiendo ahorita
_tareas: set[asyncio.Task] = set()   # 📦 Python necesita guardar la referencia a las tareas


async def resumir_si_toca(conversation_id: int, cfg: settings.Config):
    """Si ya hay RESUMEN_CADA mensajes pendientes, resume en segundo plano (no hace esperar al cliente)."""
    if conversation_id in _en_curso:
        return

    pendientes = await get_pool().fetchval("""
        SELECT count(*) FROM messages m
        JOIN conversations c ON c.id = m.conversation_id
        WHERE c.id = $1 AND m.id > c.resumen_hasta
    """, conversation_id)
    if pendientes < RESUMEN_CADA:
        return

    async def _resumir():
        try:
            await actualizar(conversation_id, cfg)
        except Exception:
            log.exception("No se pudo resumir la conversación %s (se reintenta en el próximo mensaje).",
                          conversation_id)
        finally:
            _en_curso.discard(conversation_id)

    _en_curso.add(conversation_id)
    tarea = asyncio.create_task(_resumir())
    _tareas.add(tarea)
    tarea.add_done_callback(_tareas.discard)


# ──────────────────────────────────────────────────────────────────────
# 5. EL REPASO DE CADA NOCHE  (deploy/biaani-memoria.timer)
# ──────────────────────────────────────────────────────────────────────

async def actualizar_todas() -> int:
    """Actualiza cada conversación que tenga mensajes nuevos desde su último resumen."""
    ids = await get_pool().fetch("""
        SELECT c.id FROM conversations c
        WHERE EXISTS (SELECT 1 FROM messages m
                      WHERE m.conversation_id = c.id AND m.id > c.resumen_hasta)
        ORDER BY c.id
    """)

    # Mismos ajustes que usa el bot ahora (modelo, host... de bot_ajustes)
    version, datos = await settings._ultima_version()
    cfg = settings.de_version(datos, version)
    log.info("Repaso de memoria: %d conversaciones con mensajes nuevos (modelo %s).",
             len(ids), cfg.modelo)

    hechas = 0
    for fila in ids:   # una por una: la GPU es chica
        try:
            hechas += await actualizar(fila["id"], cfg)
        except Exception:
            log.exception("Falló el resumen de la conversación %s; sigo con las demás.", fila["id"])
    log.info("Repaso de memoria terminado: %d de %d resúmenes actualizados.", hechas, len(ids))
    return hechas


# ──────────────────────────────────────────────────────────────────────
# 6. LÍNEA DE COMANDOS  📦
# ──────────────────────────────────────────────────────────────────────

async def _main(args):
    from app.database.connection import close_db, connect_db
    from app.database.initialize import initialize_database

    await connect_db()
    try:
        await initialize_database()   # por si falta la columna resumen_hasta
        if args.ver is not None:
            fila = await get_pool().fetchrow(
                "SELECT summary, resumen_hasta FROM conversations WHERE id = $1", args.ver)
            print(f"Resumen (hasta el mensaje {fila['resumen_hasta']}):\n{fila['summary'] or '(vacío)'}"
                  if fila else "No existe esa conversación.")
        else:
            await actualizar_todas()
    finally:
        await close_db()


if __name__ == "__main__":
    from app.logs import configurar_logs

    p = argparse.ArgumentParser(prog="python -m app.memoria", description="Resúmenes de conversación")
    p.add_argument("--ver", type=int, metavar="ID", help="solo mostrar el resumen de esa conversación")
    configurar_logs()
    asyncio.run(_main(p.parse_args()))
