import logging
import os
import time

import ollama
from dotenv import load_dotenv

load_dotenv()

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct")
# Cuánto tiempo Ollama mantiene el modelo cargado en VRAM entre mensajes.
# Con el default (5 min) la primera respuesta tras un rato sin mensajes tarda más.
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")

# Qué se imprime de cada llamada al LLM (se ve en journalctl -u biaani-bot -f):
#   0 = nada · 1 = resumen (rol, largo y inicio de cada mensaje) · 2 = TODO el texto
LOG_LLM = int(os.getenv("LOG_LLM", "1"))

log = logging.getLogger("biaani.llm")

# Un cliente por máquina: el panel de la página puede cambiar de host (otra estación con GPU).
# Sin host en los ajustes se usa OLLAMA_HOST del .env (default http://localhost:11434).
_clientes: dict[str, ollama.Client] = {}


def cliente_de(host: str | None) -> ollama.Client:
    host = host or os.getenv("OLLAMA_HOST") or ""
    if host not in _clientes:
        _clientes[host] = ollama.Client(host=host or None)
    return _clientes[host]


cliente = cliente_de(None)

# Para proveedor "openai" (cualquier API compatible: OpenAI, Groq, OpenRouter, LM Studio, vLLM).
# La llave solo vive en el .env, nunca en la base ni en el panel.
LLM_API_KEY = os.getenv("LLM_API_KEY", "")


# Reglas cortas y concretas: los modelos chicos (2-3B) siguen mejor
# una lista numerada que un párrafo.
SYSTEM_PROMPT = """Eres el asistente de Biaani STEAM Maker Space (Oaxaca) y atiendes por WhatsApp y Telegram.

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


def generate_response(
    messages: list,
    model: str = None,
    company_context: dict = None,
    conversation_summary: str = "",
    ajustes: dict | None = None,
) -> str:
    """ajustes: los del panel (app/ajustes.py). Sin ellos, los de siempre del .env."""
    a = ajustes or {}
    modelo = model or a.get("modelo") or OLLAMA_MODEL

    system_message = {
        "role": "system",
        "content": (a.get("system_prompt") or SYSTEM_PROMPT) + "\n\n"
                   + armar_contexto(company_context, conversation_summary),
    }

    enviados = [system_message, *messages]
    log_entrada(modelo, enviados, company_context)
    t0 = time.perf_counter()

    try:
        if a.get("proveedor") == "openai":
            respuesta, response = _chat_openai(modelo, enviados, a)
        else:
            response = cliente_de(a.get("host")).chat(
                model=modelo,
                messages=enviados,
                think=False,
                keep_alive=a.get("keep_alive") or OLLAMA_KEEP_ALIVE,
                options={
                    "temperature": a.get("temperatura", 0.2),
                    "top_p": a.get("top_p", 0.9),
                    "num_ctx": a.get("num_ctx", 6144),
                    # Holgura para no cortar a media frase; la brevedad la pide el prompt
                    "num_predict": a.get("num_predict", 300),
                },
            )
            respuesta = response["message"]["content"].strip()
    except Exception:
        # Lo típico: Ollama apagado (connection refused), el modelo no está descargado o la API falló
        log.error("Falló la llamada al LLM (proveedor %s, modelo %s, host %s) tras %.1f s",
                  a.get("proveedor") or "ollama", modelo,
                  a.get("host") or os.getenv("OLLAMA_HOST") or "localhost:11434",
                  time.perf_counter() - t0)
        raise

    log_salida(respuesta, response, time.perf_counter() - t0)
    return respuesta


def _chat_openai(modelo: str, enviados: list, a: dict):
    """POST {host}/chat/completions de una API compatible con OpenAI."""
    import httpx

    host = (a.get("host") or "https://api.openai.com/v1").rstrip("/")
    r = httpx.post(
        f"{host}/chat/completions",
        headers={"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {},
        json={"model": modelo, "messages": enviados, "temperature": a.get("temperatura", 0.2),
              "top_p": a.get("top_p", 0.9), "max_tokens": a.get("num_predict", 300)},
        timeout=120,
    )
    r.raise_for_status()
    d = r.json()
    uso = d.get("usage") or {}
    return (d["choices"][0]["message"]["content"] or "").strip(), {
        "prompt_eval_count": uso.get("prompt_tokens"), "eval_count": uso.get("completion_tokens")}


# ==========================================
# LOGS
# ==========================================
def _corto(texto: str, n: int = 90) -> str:
    texto = texto.replace("\n", " ⏎ ")
    return texto if len(texto) <= n else texto[:n] + "…"


def log_entrada(modelo: str, enviados: list, company_context: dict | None):
    if not LOG_LLM:
        return
    log.info(f"──── entrada → {modelo} · {len(enviados)} mensajes "
             f"(1 system + {len(enviados) - 1} de historial/pregunta)")
    if company_context:
        log.info(f"fragmentos RAG: {' | '.join(company_context)}")
    else:
        log.info("fragmentos RAG: ninguno")
    for i, m in enumerate(enviados):
        contenido = m.get("content") or ""
        vacio = "  ⚠ VACÍO" if not contenido.strip() else ""
        if LOG_LLM >= 2:
            log.info(f"[{i}] {m['role']} ({len(contenido)} chars){vacio}:\n{contenido}\n")
        else:
            muestra = "(reglas + contexto)" if m["role"] == "system" else _corto(contenido)
            log.info(f"[{i}] {m['role']:9} {len(contenido):5} chars{vacio}  {muestra}")


def log_salida(respuesta: str, r, segundos: float):
    if not LOG_LLM:
        return
    log.info(f"──── salida en {segundos:.2f} s · leyó {r.get('prompt_eval_count')} tokens, "
             f"generó {r.get('eval_count')} tokens")
    log.info(f"respuesta: {respuesta if LOG_LLM >= 2 else _corto(respuesta, 200)}")
