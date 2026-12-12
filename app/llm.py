"""
╭──────────────────────────────────────────────────────────────────────╮
│  llm.py · La única puerta hacia el modelo de lenguaje                 │
╰──────────────────────────────────────────────────────────────────────╯

Todo lo que le "pregunta algo" al modelo pasa por aquí:

    generate_response()  →  contestar al cliente (prompt + RAG + resumen + historial)
    completar()          →  una tarea suelta, p. ej. resumir una conversación (app/memoria.py)

Las dos terminan en _chat(), que habla con Ollama o con una API tipo OpenAI.

Leyenda de comentarios (igual en todo el proyecto):
    ⭐  lo interesante: aquí se decide cómo se comporta el bot
    🔧  perilla para probar: cambia el valor y compara
    📦  estándar: se escribe igual en cualquier proyecto; no hace falta moverle
"""
import logging
import os
import time
from dataclasses import replace

import httpx
import ollama
from dotenv import load_dotenv

load_dotenv()

from app import settings
from app.logs import corto
from app.verificar_modelo import MODOS

log = logging.getLogger("biaani.llm")


# ──────────────────────────────────────────────────────────────────────
# 1. CONEXIÓN
# ──────────────────────────────────────────────────────────────────────

# Lo usan los embeddings (rag.py): cuánto tiempo queda el modelo en la VRAM.
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")

# Proveedor "openai" = cualquier API compatible (OpenAI, Groq, OpenRouter, LM Studio, vLLM).
# La llave solo vive en el .env, nunca en la base ni en el panel.
LLM_API_KEY = os.getenv("LLM_API_KEY", "")

# Un cliente por máquina: el panel puede cambiar de host (otra estación con GPU).
# Sin host en los ajustes se usa OLLAMA_HOST del .env (default http://localhost:11434).
_clientes: dict[str, ollama.Client] = {}


def cliente_de(host: str | None) -> ollama.Client:
    host = host or os.getenv("OLLAMA_HOST") or ""
    if host not in _clientes:
        _clientes[host] = ollama.Client(host=host or None)
    return _clientes[host]


cliente = cliente_de(None)   # el de OLLAMA_HOST (embeddings, benchmark)


# ──────────────────────────────────────────────────────────────────────
# 2. EL PROMPT  ⭐
# ──────────────────────────────────────────────────────────────────────
# Este es el prompt por DEFAULT. El que se usa de verdad se cambia en vivo
# desde la página o /admin (tabla bot_ajustes), sin reiniciar.
#
# ⭐ Con modelos chicos (2-4 B) una lista numerada de reglas cortas funciona
#    mejor que un párrafo bonito.
# 🔧 Prueba: quitar una regla y ver si el bot la sigue cumpliendo por sí solo;
#    cada regla cuesta tokens en CADA mensaje. Compáralo con el benchmark.
SYSTEM_PROMPT = """Eres el asistente de Biaani STEAM Maker Space (Oaxaca) y atiendes por WhatsApp, Telegram y la página web.

Reglas:
1. Sobre Biaani responde SOLO con la información de <informacion_oficial>. Si el dato no está ahí, dilo y ofrece que una persona del equipo lo confirma por WhatsApp. Nunca inventes precios, horarios, fechas, edades, direcciones ni políticas.
2. Lo que el usuario te contó en esta conversación (su nombre, sus gustos, lo que busca) sí puedes recordarlo y usarlo; llámalo por su nombre si lo sabes.
3. Si un dato dice "Dato pendiente", explica que se confirma con el equipo.
4. Máximo 3 o 4 frases. Tono cálido y directo, en español, tuteando.
5. Es un chat: sin títulos, sin tablas, sin markdown. Usa viñetas con "-" solo si listas 3 o más cosas.
6. No menciones "el contexto", "los documentos" ni que eres un modelo de lenguaje.
7. Si la pregunta no tiene que ver con Biaani ni con esta conversación, responde amablemente que solo puedes ayudar con temas de la academia. Preguntas sobre lo que el usuario te dijo antes ("¿cómo me llamo?") SÍ se contestan.
8. Si el usuario solo saluda, salúdalo y pregúntale en qué le ayudas."""


def armar_contexto(company_context: dict | None, conversation_summary: str = "") -> str:
    """
    ⭐ Lo que el bot "sabe" en este turno, en etiquetas tipo XML:

        <informacion_oficial>    los fragmentos del RAG (conocimiento/*.md)
        <resumen_conversacion>   la memoria larga del cliente (app/memoria.py)

    Las etiquetas le ayudan al modelo a no mezclar "lo que dice Biaani"
    con "lo que dijo el cliente".
    """
    partes = []

    if company_context:
        bloques = "\n\n".join(item["content"] for item in company_context.values())
        partes.append(f"<informacion_oficial>\n{bloques}\n</informacion_oficial>")
    else:
        partes.append(
            "<informacion_oficial>\n(No se encontró información relacionada con esta pregunta.)\n"
            "</informacion_oficial>"
        )

    if conversation_summary:
        partes.append(f"<resumen_conversacion>\n{conversation_summary}\n</resumen_conversacion>")

    return "\n\n".join(partes)


# ──────────────────────────────────────────────────────────────────────
# 3. CONTESTAR AL CLIENTE
# ──────────────────────────────────────────────────────────────────────

def generate_response(
    messages: list,
    model: str | None = None,
    company_context: dict | None = None,
    conversation_summary: str = "",
    cfg: settings.Config | None = None,
) -> str:
    """
    messages = historial reciente [{role, content}, ...], el último es la pregunta.
    cfg      = foto de los ajustes tomada al llegar el mensaje (no cambia a media respuesta).
    model    = solo para el chat de consola (--model).
    """
    cfg = cfg or settings.actual()
    if model and model != cfg.modelo:
        cfg = replace(cfg, modelo=model)
    return generate_response_detalle(messages, company_context, conversation_summary, cfg)[0]


def generate_response_detalle(messages: list, company_context: dict | None = None,
                              conversation_summary: str = "", cfg: settings.Config | None = None):
    """Igual que generate_response, pero devuelve también la respuesta cruda (métricas)."""
    cfg = cfg or settings.actual()
    # El mensaje "system" = reglas + información oficial + resumen.
    sistema = cfg.system_prompt + "\n\n" + armar_contexto(company_context, conversation_summary)
    enviados = [{"role": "system", "content": sistema}, *messages]
    log_entrada(cfg, enviados, company_context)
    return _chat(enviados, cfg)


def completar(instrucciones: str, texto: str, cfg: settings.Config | None = None,
              max_tokens: int = 400) -> str:
    """
    Una tarea suelta, sin RAG ni historial: instrucciones (system) + texto (user).
    La usa app/memoria.py para resumir. Temperatura baja: aquí queremos exactitud.
    """
    cfg = replace(cfg or settings.actual(), temperatura=0.1, num_predict=max_tokens, log_llm=0)
    return _chat([{"role": "system", "content": instrucciones},
                  {"role": "user", "content": texto}], cfg)[0]


# ──────────────────────────────────────────────────────────────────────
# 4. LA LLAMADA AL MODELO
# ──────────────────────────────────────────────────────────────────────

def _chat(enviados: list, cfg) -> tuple[str, dict]:
    """Manda los mensajes a Ollama (o a la API tipo OpenAI) y limpia la respuesta."""

    # ⭐ Qwen3 y otros modelos "piensan" (<think>) antes de contestar: más lento y
    #    más tokens. La autoprueba (app/verificar_modelo.py) eligió cómo apagarlo:
    #    think=False de Ollama y/o el texto "/no_think" al final del system.
    if cfg.proveedor == "openai":
        think, sufijo = None, ""
    else:
        think, sufijo = MODOS.get(cfg.modo_thinking, MODOS["api"])
    if sufijo:
        enviados = [{**enviados[0], "content": enviados[0]["content"] + sufijo}, *enviados[1:]]

    t0 = time.perf_counter()
    try:
        if cfg.proveedor == "openai":
            response = _chat_openai(enviados, cfg)
        else:
            response = cliente_de(cfg.host).chat(
                model=cfg.modelo,
                messages=enviados,
                keep_alive=cfg.keep_alive,
                think=think,
                # 🔧 Las perillas del modelo (se cambian en vivo desde la página):
                options={
                    "temperature": cfg.temperatura,       # 0 = siempre lo mismo · 1 = creativo
                    "top_p": cfg.top_p,                   # recorta palabras poco probables
                    "repeat_penalty": cfg.repeat_penalty, # castiga repetir frases
                    "num_ctx": cfg.num_ctx,               # memoria de trabajo (tokens); más = más VRAM
                    "num_predict": cfg.num_predict,       # tope de tokens de la respuesta
                },
            )
    except Exception:
        # Lo típico: Ollama apagado (connection refused), el modelo no está descargado o la API falló
        log.error("Falló la llamada al LLM (proveedor %s, modelo %s, host %s) tras %.1f s",
                  cfg.proveedor, cfg.modelo, cfg.host or os.getenv("OLLAMA_HOST") or "localhost:11434",
                  time.perf_counter() - t0)
        raise

    if settings.tiene_thinking(response):
        # Red de seguridad: nunca mandarle al cliente el razonamiento interno
        log.warning("El modelo %s devolvió thinking pese a think=False; se quita de la respuesta.",
                    cfg.modelo)
    respuesta = settings.quitar_thinking(response["message"]["content"] or "")
    log_salida(cfg, respuesta, response, time.perf_counter() - t0)
    return respuesta, response


def _chat_openai(enviados: list, cfg) -> dict:
    """📦 POST {host}/chat/completions (formato OpenAI). Devuelve la misma forma que Ollama."""
    host = (cfg.host or "https://api.openai.com/v1").rstrip("/")
    r = httpx.post(
        f"{host}/chat/completions",
        headers={"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {},
        json={"model": cfg.modelo, "messages": enviados, "temperature": cfg.temperatura,
              "top_p": cfg.top_p, "max_tokens": cfg.num_predict},
        timeout=120,
    )
    r.raise_for_status()
    d = r.json()
    uso = d.get("usage") or {}
    return {"message": {"role": "assistant", "content": d["choices"][0]["message"]["content"] or ""},
            "prompt_eval_count": uso.get("prompt_tokens"), "eval_count": uso.get("completion_tokens")}

# ──────────────────────────────────────────────────────────────────────
# 5. LOGS  (cuánto se ve depende de --debug; ver app/logs.py)
# ──────────────────────────────────────────────────────────────────────
def log_entrada(cfg, enviados: list, company_context: dict | None):
    if not cfg.log_llm:
        return
    log.info("──── entrada → %s · %d mensajes (1 system + %d de historial/pregunta)",
             cfg.modelo, len(enviados), len(enviados) - 1)
    log.info("fragmentos RAG: %s", " | ".join(company_context) if company_context else "ninguno")
    for i, m in enumerate(enviados):
        contenido = m.get("content") or ""
        vacio = "  ⚠ VACÍO" if not contenido.strip() else ""
        if cfg.log_llm >= 2:
            log.info("[%d] %s (%d chars)%s:\n%s\n", i, m["role"], len(contenido), vacio, contenido)
        else:
            muestra = "(reglas + contexto)" if m["role"] == "system" else corto(contenido, 90)
            log.info("[%d] %-9s %5d chars%s  %s", i, m["role"], len(contenido), vacio, muestra)


def log_salida(cfg, respuesta: str, r, segundos: float):
    if not cfg.log_llm:
        return
    log.info("──── salida en %.2f s · leyó %s tokens, generó %s tokens",
             segundos, r.get("prompt_eval_count"), r.get("eval_count"))
    log.info("respuesta: %s", respuesta if cfg.log_llm >= 2 else corto(respuesta, 200))
