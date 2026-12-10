"""
API de administración: la usa la página de admin del sitio web para ver y
cambiar la configuración del bot EN VIVO (ver app/settings.py).

Autenticación: header  Authorization: Bearer <ADMIN_TOKEN del .env>
(opcional)          X-Admin-Usuario: nombre   → queda en el historial de cambios

Funnel publica el puerto completo, así que /admin también es alcanzable desde
internet: sin ADMIN_TOKEN (o con uno corto) todas las rutas responden 503.
Lo más seguro es que el BACKEND del sitio llame a esta API y el token nunca
llegue al navegador.

Rutas (documentación interactiva en http://127.0.0.1:8000/docs):
    GET    /admin/config              valores efectivos, defaults y estado
    PATCH  /admin/config              cambia uno o varios valores
    DELETE /admin/config/{clave}      regresa una clave a su default
    GET    /admin/estado              listo · probando · error  (+ última autoprueba)
    POST   /admin/autoprueba          vuelve a probar el modelo activo
    GET    /admin/modelos             modelos descargados en Ollama
    GET    /admin/historial           últimos cambios y autopruebas
"""
import asyncio
import json
import logging
import os
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, status

from app import settings
from app.database.connection import get_pool

log = logging.getLogger("biaani.admin")

ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
TOKEN_MIN = 32


def revisar_token_al_arrancar():
    if not ADMIN_TOKEN:
        log.info("Sin ADMIN_TOKEN en el .env: la API /admin está desactivada.")
    elif len(ADMIN_TOKEN) < TOKEN_MIN:
        log.warning("ADMIN_TOKEN tiene menos de %d caracteres: la API /admin queda desactivada. "
                    "Genera uno con: python -c \"import secrets; print(secrets.token_urlsafe(32))\"",
                    TOKEN_MIN)
    else:
        log.info("API /admin activa.")


def autorizar(authorization: str = Header(""), x_admin_usuario: str = Header("")) -> str:
    if len(ADMIN_TOKEN) < TOKEN_MIN:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "API de admin desactivada: falta ADMIN_TOKEN (32+ caracteres) en el .env")
    esquema, _, token = authorization.partition(" ")
    if esquema.lower() != "bearer" or not secrets.compare_digest(token.encode(), ADMIN_TOKEN.encode()):
        log.warning("Acceso rechazado a /admin (token incorrecto).")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token incorrecto",
                            headers={"WWW-Authenticate": "Bearer"})
    return (x_admin_usuario or "admin")[:100]


router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(autorizar)])


def _estado() -> dict:
    return {k: v for k, v in settings.estado.items()}


@router.get("/config")
async def ver_config():
    return {"config": settings.vista(), "estado": _estado()}


@router.patch("/config", status_code=200)
async def cambiar_config(cambios: settings.CambiosConfig, autor: str = Depends(autorizar)):
    datos = cambios.model_dump(exclude_unset=True, exclude_none=True)
    if not datos:
        raise HTTPException(400, "No mandaste ningún cambio")
    if "ollama_model" in datos:
        await _revisar_modelo_existe(datos["ollama_model"])
    try:
        r = await settings.actualizar(datos, autor)
    except settings.CambioEnCurso as e:
        raise HTTPException(409, f"Hay una autoprueba en curso ({e}); intenta al terminar")
    return r | {"config": settings.vista(), "estado": _estado()}


@router.delete("/config/{clave}")
async def restablecer(clave: str, autor: str = Depends(autorizar)):
    if clave not in settings.EDITABLES:
        raise HTTPException(404, f"Clave desconocida. Opciones: {', '.join(settings.EDITABLES)}")
    try:
        r = await settings.actualizar({}, autor, restablecer=[clave])
    except settings.CambioEnCurso as e:
        raise HTTPException(409, f"Hay una autoprueba en curso ({e}); intenta al terminar")
    return r | {"config": settings.vista(), "estado": _estado()}


@router.get("/estado")
async def ver_estado():
    return _estado()


@router.post("/autoprueba", status_code=202)
async def autoprueba(autor: str = Depends(autorizar)):
    try:
        return await settings.reprobar(autor)
    except settings.CambioEnCurso as e:
        raise HTTPException(409, f"Ya hay una autoprueba en curso ({e})")


@router.get("/modelos")
async def modelos():
    from app.llm import cliente
    try:
        r = await asyncio.to_thread(cliente.list)
    except Exception as e:
        raise HTTPException(502, f"Ollama no responde: {e!r}")
    return [
        {
            "nombre": m.get("model"),
            "tamano_gb": round((m.get("size") or 0) / 1e9, 2),
            "parametros": (m.get("details") or {}).get("parameter_size"),
            "cuantizacion": (m.get("details") or {}).get("quantization_level"),
            "activo": m.get("model") == settings.actual().ollama_model,
        }
        for m in r.get("models", [])
    ]


@router.get("/historial")
async def historial(limite: int = 50):
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, evento, detalle, autor, created_at FROM bot_config_historial "
            "ORDER BY id DESC LIMIT $1", max(1, min(limite, 500)))
    return [dict(r) | {"detalle": json.loads(r["detalle"])} for r in rows]


async def _revisar_modelo_existe(modelo: str):
    """Error rápido (sin poner mensajes en espera) si el modelo no está descargado."""
    from app.llm import cliente
    try:
        await asyncio.to_thread(cliente.show, modelo)
    except Exception as e:
        if getattr(e, "status_code", None) == 404:
            raise HTTPException(422, f"{modelo} no está descargado en Ollama: ollama pull {modelo}")
        raise HTTPException(502, f"Ollama no responde: {e!r}")
