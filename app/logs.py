"""
Configuración de logs del chatbot.

Todo se escribe en la salida estándar; con el servicio systemd se lee con:
    journalctl -u biaani-bot -f
    journalctl -u biaani-bot -p warning      # solo avisos y errores

Variables del .env:
    LOG_LEVEL=INFO   # DEBUG · INFO · WARNING · ERROR
"""
import logging
import os
import sys

_configurado = False


def configurar_logs():
    """Configura el logger raíz una sola vez (idempotente)."""
    global _configurado
    if _configurado:
        return
    _configurado = True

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
    for ruidoso in ("httpx", "httpcore", "telegram", "chromadb", "asyncio"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)

    logging.getLogger(__name__).debug("Logs configurados con LOG_LEVEL=%s", nivel)


def corto(texto: str | None, n: int = 80) -> str:
    """Una línea, recortada, para mostrar mensajes en el log."""
    texto = (texto or "").replace("\n", " ⏎ ")
    return texto if len(texto) <= n else texto[:n] + "…"
