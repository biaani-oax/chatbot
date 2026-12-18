"""
Revisa al arrancar que Tailscale Funnel esté publicando el puerto de la app.

Sin Funnel, Telegram funciona igual (usa polling, no necesita URL pública),
pero los webhooks de WhatsApp (Meta) nunca llegan. Este chequeo deja un
aviso claro en journalctl en lugar de un silencio.

Variables del .env:
    APP_PORT=8000          # puerto local de uvicorn (el de deploy/biaani-bot.service)
    CHECK_FUNNEL=1         # 0 = no revisar (Cloudflare Tunnel, Windows, ngrok)
    PUBLIC_URL=https://bot.biaanioax.com   # con CHECK_FUNNEL=0, solo se anota en el log
"""
import json
import logging
import os
import shutil
import subprocess
import sys
from urllib.parse import urlparse

log = logging.getLogger("biaani.funnel")

APP_PORT = int(os.getenv("APP_PORT", "8000"))
CHECK_FUNNEL = os.getenv("CHECK_FUNNEL", "1") != "0"
PUBLIC_URL = os.getenv("PUBLIC_URL", "").strip().rstrip("/")


def _puerto_de_uvicorn() -> int:
    """Toma --port de la línea de comandos de uvicorn si viene; si no, APP_PORT."""
    args = sys.argv
    for i, a in enumerate(args):
        if a == "--port" and i + 1 < len(args) and args[i + 1].isdigit():
            return int(args[i + 1])
        if a.startswith("--port=") and a.split("=", 1)[1].isdigit():
            return int(a.split("=", 1)[1])
    return APP_PORT


def _tailscale_json(*args: str) -> dict:
    r = subprocess.run(
        ["tailscale", *args, "--json"],
        capture_output=True, text=True, timeout=10,
    )
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip() or f"código {r.returncode}")
    salida = r.stdout.strip()
    if not salida or salida.startswith("No serve config"):
        return {}
    return json.loads(salida) or {}  # "null" cuando no hay config


def _configs(cfg: dict):
    """La config principal y las de sesiones en primer plano (`tailscale funnel 8000` sin --bg)."""
    yield cfg
    for sub in (cfg.get("Foreground") or {}).values():
        yield sub


def _puerto_destino(proxy: str) -> int | None:
    if proxy.isdigit():
        return int(proxy)
    try:
        return urlparse(proxy if "://" in proxy else f"http://{proxy}").port
    except ValueError:
        return None


def analizar(cfg: dict, puerto: int) -> tuple[list[str], list[str]]:
    """
    Devuelve (urls_funnel, urls_solo_tailnet) que apuntan al puerto local.
    hostport viene como "maquina.tailnet.ts.net:443".
    """
    funnel, privadas = [], []
    for c in _configs(cfg):
        permitidos = c.get("AllowFunnel") or {}
        for hostport, web in (c.get("Web") or {}).items():
            for ruta, handler in (web.get("Handlers") or {}).items():
                proxy = (handler or {}).get("Proxy") or ""
                if _puerto_destino(proxy) != puerto:
                    continue
                host, _, puerto_pub = hostport.rpartition(":")
                base = f"https://{host}" if puerto_pub == "443" else f"https://{hostport}"
                url = base + ("" if ruta == "/" else ruta.rstrip("/"))
                (funnel if permitidos.get(hostport) else privadas).append(url)
    return funnel, privadas


def revisar_funnel() -> str | None:
    """
    Escribe en el log si Funnel está bien o qué falta. Nunca detiene el arranque.
    Devuelve la URL pública del webhook si la encontró.
    """
    if not CHECK_FUNNEL:
        if PUBLIC_URL:
            log.info("Webhook público (PUBLIC_URL): %s/webhook — es la URL que va en Meta.", PUBLIC_URL)
            return f"{PUBLIC_URL}/webhook"
        log.info("Chequeo de Tailscale Funnel desactivado (CHECK_FUNNEL=0).")
        return None

    puerto = _puerto_de_uvicorn()
    comando = f"sudo tailscale funnel --bg {puerto}"

    if not shutil.which("tailscale"):
        log.warning("No se encontró el comando 'tailscale': no se puede revisar Funnel. "
                    "WhatsApp no recibirá mensajes si nada expone el puerto %s a internet.", puerto)
        return None

    try:
        cfg = _tailscale_json("funnel", "status")
    except Exception as e:
        log.warning("No se pudo leer 'tailscale funnel status' (%s). "
                    "Revisa a mano que Funnel publique el puerto %s.", e, puerto)
        return None

    funnel, privadas = analizar(cfg, puerto)

    if funnel:
        for url in funnel:
            log.info("Tailscale Funnel OK → puerto %s. Webhook de WhatsApp: %s/webhook", puerto, url)
        return funnel[0] + "/webhook"

    if privadas:
        log.warning("Tailscale publica el puerto %s solo dentro de la tailnet (serve, no funnel): "
                    "Meta no puede llegar a %s. WhatsApp NO recibirá mensajes. Arréglalo con: %s",
                    puerto, ", ".join(privadas), comando)
    elif not (cfg.get("Web") or cfg.get("TCP") or cfg.get("Foreground")):
        log.warning("Tailscale Funnel NO está configurado (No serve config): "
                    "WhatsApp NO recibirá mensajes (Telegram sí funciona). Actívalo con: %s", comando)
    else:
        log.warning("Tailscale Funnel está activo pero no apunta al puerto %s de la app: "
                    "WhatsApp NO recibirá mensajes. Revisa 'tailscale funnel status' o ejecuta: %s",
                    puerto, comando)
    return None
