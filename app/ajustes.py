"""Ajustes del bot que se calibran desde el panel de la página web (pestaña "Chatbot").

La página guarda versiones en la tabla bot_ajustes; aquí se lee la más reciente
cada AJUSTES_CADA segundos (sin reiniciar el bot). Si la tabla está vacía o la base
falla, se usan los valores del .env de siempre: el bot nunca se queda sin ajustes.
Las llaves de API no viven en la base: van en el .env (LLM_API_KEY).
"""
import logging
import json
import os
import time

from app.database.connection import get_pool

log = logging.getLogger("biaani.ajustes")

AJUSTES_CADA = float(os.getenv("AJUSTES_CADA", "10"))   # segundos entre lecturas a la base


def por_defecto() -> dict:
    """Lo que había antes del panel: los valores del .env y del código."""
    from app.llm import SYSTEM_PROMPT   # aquí adentro para no importar en círculo
    return {
        "piloto_automatico": True,
        "proveedor": os.getenv("LLM_PROVEEDOR", "ollama"),
        "host": os.getenv("OLLAMA_HOST", ""),
        "modelo": os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct"),
        "temperatura": 0.2,
        "top_p": 0.9,
        "num_ctx": 6144,
        "num_predict": 300,
        "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "30m"),
        "historial": int(os.getenv("MAX_HISTORY_MESSAGES", "10")),
        "rag_top_k": int(os.getenv("RAG_TOP_K", "3")),
        "rag_max_dist": float(os.getenv("RAG_MAX_DIST", "1.0")),
        "system_prompt": SYSTEM_PROMPT,
    }


_cache: dict | None = None
_version: int | None = None
_leido = 0.0


async def actuales() -> dict:
    global _cache, _version, _leido
    if _cache is not None and time.monotonic() - _leido < AJUSTES_CADA:
        return _cache
    base = por_defecto()
    try:
        fila = await get_pool().fetchrow("SELECT id, datos FROM bot_ajustes ORDER BY id DESC LIMIT 1")
    except Exception as e:
        log.warning(f"no se pudo leer bot_ajustes ({e.__class__.__name__}); sigo con los anteriores")
        _leido = time.monotonic()
        return _cache or base
    datos = {}
    if fila:
        datos = fila["datos"] if isinstance(fila["datos"], dict) else json.loads(fila["datos"])
    nuevo = {**base, **{k: v for k, v in datos.items() if k in base and v not in (None, "")}}
    vid = fila["id"] if fila else None
    if vid != _version:
        log.info(f"usando versión {vid or '(.env)'}: modelo={nuevo['modelo']} "
              f"temp={nuevo['temperatura']} piloto_automatico={nuevo['piloto_automatico']}")
    _cache, _version, _leido = nuevo, vid, time.monotonic()
    return nuevo
