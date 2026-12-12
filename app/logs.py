"""
Configuración de logs del chatbot.

Todo se escribe en la salida estándar; con el servicio systemd se lee con:
    journalctl -u biaani-bot -f
    journalctl -u biaani-bot -p warning      # solo avisos y errores

Nivel de depuración: `python -m app --debug N` (o BIAANI_DEBUG=N en el .env).
    0  INFO, sin detalle del LLM
    1  INFO + resumen de cada llamada al LLM (default)
    2  DEBUG del bot (JSON de webhooks, respuestas de Meta, tiempos)
       + prompt y respuesta completos del LLM
    3  lo de 2 + DEBUG de librerías (httpx, telegram, chromadb...).
       OJO: httpx escribe la URL de Telegram, que lleva el TOKEN.

Sin --debug ni BIAANI_DEBUG siguen valiendo las variables de antes:
    LOG_LEVEL=INFO   # DEBUG · INFO · WARNING · ERROR
    LOG_LLM=1        # 0 nada · 1 resumen · 2 todo
"""
import logging
import os
import sys

_configurado = False
_RUIDOSOS = ("httpx", "httpcore", "telegram", "chromadb", "asyncio")


def nivel_debug() -> int | None:
    """--debug / BIAANI_DEBUG (0-3), o None si no se pidió."""
    valor = os.getenv("BIAANI_DEBUG", "").strip()
    return max(0, min(int(valor), 3)) if valor.isdigit() else None


def nivel_llm() -> int:
    """Cuánto se registra de cada llamada al LLM: 0 nada · 1 resumen · 2 todo."""
    debug = nivel_debug()
    return min(debug, 2) if debug is not None else int(os.getenv("LOG_LLM", "1"))


def configurar_logs():
    """Configura el logger raíz una sola vez (idempotente)."""
    global _configurado
    if _configurado:
        return
    _configurado = True

    debug = nivel_debug()
    if debug is not None:
        nivel = "DEBUG" if debug >= 2 else "INFO"
    else:
        nivel = os.getenv("LOG_LEVEL", "INFO").upper()
        if not isinstance(logging.getLevelName(nivel), int):
            nivel = "INFO"

    # journald ya pone fecha y hora a cada línea; a mano (uvicorn en la terminal) sí se agrega.
    if os.getenv("JOURNAL_STREAM"):
        formato = "%(levelname)-7s %(name)s: %(message)s"
    else:
        formato = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(formato, datefmt="%H:%M:%S"))
    raiz = logging.getLogger()
    raiz.handlers[:] = [handler]
    raiz.setLevel(nivel)

    # httpx registra cada petición en INFO, incluida la URL de Telegram que lleva
    # el TOKEN del bot, y el polling genera una línea cada pocos segundos.
    # Con --debug 3 se dejan pasar.
    if debug != 3:
        for ruidoso in _RUIDOSOS:
            logging.getLogger(ruidoso).setLevel(logging.WARNING)


def describir() -> str:
    """Para la línea de arranque: qué nivel de logs quedó activo."""
    debug = nivel_debug()
    nivel = logging.getLevelName(logging.getLogger().level)
    origen = f"--debug {debug}" if debug is not None else "LOG_LEVEL/LOG_LLM"
    return f"{origen}: logs {nivel}, LLM {nivel_llm()}"


def corto(texto: str | None, n: int = 80) -> str:
    """Una línea, recortada, para mostrar mensajes en el log."""
    texto = (texto or "").replace("\n", " ⏎ ")
    return texto if len(texto) <= n else texto[:n] + "…"
