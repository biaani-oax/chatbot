"""Pedidos desde la burbuja web → seguir por WhatsApp o Telegram, con la conversación.

Flujo:
  1. En la burbuja (canal "web") alguien escribe que quiere hacer un pedido, cotizar,
     comprar, apartar o inscribirse (ver `es_pedido`). El bot NO toma el pedido ahí
     (los pedidos los lleva el equipo en Google Sheets, desde la plataforma): contesta
     un mensaje fijo y la página muestra dos botones, WhatsApp y Telegram.
  2. Cada botón lleva una referencia corta y de un solo uso, por ejemplo `WEB-7KQ2M9`:
       WhatsApp → https://wa.me/<WHATSAPP_NUMERO_PUBLICO>?text=Hola… (ref. WEB-7KQ2M9)
       Telegram → https://t.me/<usuario del bot>?start=WEB-7KQ2M9
  3. Cuando llega ese mensaje por WhatsApp (o el /start de Telegram), `vincular` copia la
     conversación web a la conversación de ese número/usuario (con su fecha original y
     metadata {"origen": "web"}). Así el bot y el equipo ven de qué se habló en la página,
     y la conversación sobrevive aunque la web se borre a los 30 días.

Seguridad: la referencia solo sirve una vez y vence en REF_VIGENCIA_DIAS, porque quien
la tenga se lleva la conversación web. Por eso no se reusa entre personas.

Configuración (.env, nunca en el repo):
  WHATSAPP_NUMERO_PUBLICO  número que la gente ve, solo dígitos con lada (ej. 52951…).
                           Sin él no se muestra el botón de WhatsApp.
  TELEGRAM_USUARIO         usuario del bot sin @. Si falta, se toma de Telegram al arrancar.
  REF_VIGENCIA_DIAS        días que vale una referencia (30 por defecto, igual que la web).
  PEDIDO_PALABRAS          (opcional) palabras extra que cuentan como pedido, separadas por coma.
"""
import json
import logging
import os
import re
import secrets
import unicodedata
from urllib.parse import quote

log = logging.getLogger("biaani.continuar")

WHATSAPP_NUMERO_PUBLICO = re.sub(r"\D", "", os.getenv("WHATSAPP_NUMERO_PUBLICO", ""))
TELEGRAM_USUARIO = os.getenv("TELEGRAM_USUARIO", "").lstrip("@").strip()
REF_VIGENCIA_DIAS = int(os.getenv("REF_VIGENCIA_DIAS", "30"))

# Sin 0/O, 1/I/L: que se pueda dictar o copiar a mano sin confusión
_ALFABETO = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_REF = re.compile(r"\bWEB[-_ ]?([" + _ALFABETO + r"]{6})\b", re.IGNORECASE)

# Raíces de palabras (sin acentos, en minúsculas) que indican que la persona quiere
# pedir, comprar o apartar algo. Es una regla fija a propósito: rápida, predecible
# y no depende de que el modelo "decida" bien.
_RAICES = [
    r"pedid[oa]s?", r"(hacer|levantar|realizar) (un |mi )?pedido", r"orden(ar|o)\b", r"encarg(o|ar|ue)",
    r"compr(ar|o|arl|arle)", r"cotiza(r|cion|me)", r"apart(ar|o|arl)", r"reserv(ar|a|o)\b",
    r"inscrib(ir|irme|irlo|irla|o)", r"mandar a hacer", r"quiero (uno|una|unos|unas)\b",
]
_EXTRA = [re.escape(p.strip().lower()) for p in os.getenv("PEDIDO_PALABRAS", "").split(",") if p.strip()]
_PEDIDO = re.compile(r"\b(" + "|".join(_RAICES + _EXTRA) + r")", re.IGNORECASE)

MENSAJE = (
    "¡Con gusto! 🙌 Los pedidos los atiende una persona del equipo por WhatsApp o Telegram, "
    "para confirmarte detalles, precio y fecha de entrega.\n\n"
    "Toca uno de los botones de abajo: ya lleva tu referencia {ref}, así vemos lo que "
    "platicamos aquí y no tienes que repetirlo."
)
MENSAJE_SIN_ENLACES = (
    "¡Con gusto! 🙌 Los pedidos los atiende una persona del equipo por WhatsApp o Telegram. "
    "Escríbenos por ahí y menciona tu referencia {ref} para ver lo que platicamos aquí."
)


def _sin_acentos(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def es_pedido(texto: str) -> bool:
    return bool(_PEDIDO.search(_sin_acentos(texto)))


def usar_usuario_telegram(usuario: str | None) -> None:
    """api.py lo llama al arrancar Telegram, si TELEGRAM_USUARIO no está en el .env."""
    global TELEGRAM_USUARIO
    if usuario and not TELEGRAM_USUARIO:
        TELEGRAM_USUARIO = usuario


def enlaces(codigo: str) -> dict:
    """Botones para la página. Solo los canales configurados."""
    e = {"ref": codigo}
    if WHATSAPP_NUMERO_PUBLICO:
        texto = f"Hola, vengo de la página y quiero hacer un pedido (ref. {codigo})"
        e["whatsapp"] = f"https://wa.me/{WHATSAPP_NUMERO_PUBLICO}?text={quote(texto)}"
    if TELEGRAM_USUARIO:
        e["telegram"] = f"https://t.me/{quote(TELEGRAM_USUARIO)}?start={codigo}"
    return e


def mensaje(datos: dict) -> str:
    plantilla = MENSAJE if ("whatsapp" in datos or "telegram" in datos) else MENSAJE_SIN_ENLACES
    return plantilla.format(ref=datos["ref"])


async def referencia_para(conn, web_user_id: int) -> str:
    """La referencia vigente y sin usar de este visitante, o una nueva."""
    codigo = await conn.fetchval("""
        SELECT codigo FROM web_referencias
        WHERE web_user_id = $1 AND usado_por IS NULL
          AND creado > NOW() - make_interval(days => $2)
        ORDER BY creado DESC LIMIT 1
    """, web_user_id, REF_VIGENCIA_DIAS)
    while not codigo:
        nuevo = "WEB-" + "".join(secrets.choice(_ALFABETO) for _ in range(6))
        codigo = await conn.fetchval("""
            INSERT INTO web_referencias (codigo, web_user_id) VALUES ($1, $2)
            ON CONFLICT DO NOTHING RETURNING codigo
        """, nuevo, web_user_id)
    return codigo


def buscar_referencia(texto: str) -> str | None:
    m = _REF.search(texto or "")
    return f"WEB-{m.group(1).upper()}" if m else None


async def vincular(conn, codigo: str, user_id: int, conversation_id: int) -> int:
    """Copia la conversación web de `codigo` a la conversación `conversation_id`.

    Va dentro de la transacción de conversation.py, ANTES de guardar el mensaje nuevo,
    para que lo copiado quede antes en el historial. Devuelve cuántos mensajes copió
    (0 si la referencia no existe, ya se usó o venció).
    """
    web_user_id = await conn.fetchval("""
        UPDATE web_referencias SET usado_por = $2, usado_en = NOW()
        WHERE codigo = $1 AND usado_por IS NULL
          AND creado > NOW() - make_interval(days => $3)
        RETURNING web_user_id
    """, codigo, user_id, REF_VIGENCIA_DIAS)
    if web_user_id is None:
        log.info("Referencia %s no válida (no existe, ya usada o vencida).", codigo)
        return 0
    copiados = await conn.fetchval("""
        WITH copia AS (
            INSERT INTO messages (conversation_id, role, content, metadata, created_at)
            SELECT $1, m.role, m.content,
                   m.metadata || jsonb_build_object('origen', 'web', 'ref', $3::text),
                   m.created_at
            FROM conversations c JOIN messages m ON m.conversation_id = c.id
            WHERE c.user_id = $2
            ORDER BY m.created_at, m.id
            RETURNING 1)
        SELECT count(*) FROM copia
    """, conversation_id, web_user_id, codigo)
    log.info("Referencia %s: %d mensajes web copiados a la conversación %s.", codigo, copiados, conversation_id)
    return copiados


def metadata_enlaces(datos: dict) -> str:
    """Para guardar los botones con el mensaje del bot (la página los vuelve a mostrar)."""
    return json.dumps({"continuar": datos})
