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

# Un solo cliente; lee OLLAMA_HOST del .env (default http://localhost:11434)
cliente = ollama.Client(host=os.getenv("OLLAMA_HOST") or None)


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
    conversation_summary: str = ""
) -> str:

    system_message = {
        "role": "system",
        "content": SYSTEM_PROMPT + "\n\n" + armar_contexto(company_context, conversation_summary),
    }

    enviados = [system_message, *messages]
    log_entrada(model or OLLAMA_MODEL, enviados, company_context)
    t0 = time.perf_counter()

    try:
        response = cliente.chat(
            model=model or OLLAMA_MODEL,
            messages=enviados,
            think=False,
            keep_alive=OLLAMA_KEEP_ALIVE,
            options={
                "temperature": 0.2,
                "num_ctx": 6144,
                # Holgura para no cortar a media frase; la brevedad la pide el prompt
                "num_predict": 300,
            },
        )
    except Exception:
        # Lo típico: Ollama apagado (connection refused) o el modelo no está descargado
        log.error("Falló la llamada a Ollama (modelo %s, host %s) tras %.1f s",
                  model or OLLAMA_MODEL, os.getenv("OLLAMA_HOST") or "localhost:11434",
                  time.perf_counter() - t0)
        raise

    respuesta = response["message"]["content"].strip()
    log_salida(respuesta, response, time.perf_counter() - t0)
    return respuesta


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
