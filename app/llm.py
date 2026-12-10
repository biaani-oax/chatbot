import logging
import os
import time
from dataclasses import replace

import ollama
from dotenv import load_dotenv

load_dotenv()

# Modelo, temperatura, prompt, etc. ya no se leen aquí: viven en app/settings.py
# (se cambian en vivo desde la página de admin). Esto queda por compatibilidad.
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct")
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")  # lo usan los embeddings (rag.py)

log = logging.getLogger("biaani.llm")

# Un solo cliente; lee OLLAMA_HOST del .env (default http://localhost:11434)
cliente = ollama.Client(host=os.getenv("OLLAMA_HOST") or None)


# Prompt por DEFAULT. El que se usa de verdad puede cambiarse desde la página de
# admin (se guarda en Postgres); "restablecer" regresa a este.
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
    cfg=None,
) -> str:
    """cfg = foto de settings.actual() tomada al llegar el mensaje (no cambia a media respuesta)."""
    from app import settings
    cfg = cfg or settings.actual()
    if model and model != cfg.ollama_model:   # --model del chat de consola
        cfg = replace(cfg, ollama_model=model)
    return generate_response_detalle(messages, company_context, conversation_summary, cfg)[0]


def generate_response_detalle(messages: list, company_context: dict = None,
                              conversation_summary: str = "", cfg=None):
    """Igual que generate_response pero devuelve también la respuesta cruda de Ollama (métricas)."""
    from app import settings
    cfg = cfg or settings.actual()

    # Cómo se apaga el thinking: lo eligió la autoprueba (app/verificar_modelo.py)
    from app.verificar_modelo import MODOS
    think, sufijo = MODOS.get(cfg.modo_thinking, MODOS["api"])

    system_message = {
        "role": "system",
        # El interruptor /no_think de Qwen3 va al final, igual que en la prueba
        "content": cfg.system_prompt + "\n\n" + armar_contexto(company_context, conversation_summary) + sufijo,
    }

    enviados = [system_message, *messages]
    log_entrada(cfg, enviados, company_context)
    t0 = time.perf_counter()

    try:
        response = cliente.chat(
            model=cfg.ollama_model,
            messages=enviados,
            keep_alive=cfg.keep_alive,
            **({"think": think} if think is not None else {}),
            options={
                "temperature": cfg.temperature,
                "top_p": cfg.top_p,
                "repeat_penalty": cfg.repeat_penalty,
                "num_ctx": cfg.num_ctx,
                "num_predict": cfg.num_predict,
            },
        )
    except Exception:
        # Lo típico: Ollama apagado (connection refused) o el modelo no está descargado
        log.error("Falló la llamada a Ollama (modelo %s, host %s) tras %.1f s",
                  cfg.ollama_model, os.getenv("OLLAMA_HOST") or "localhost:11434",
                  time.perf_counter() - t0)
        raise

    crudo = response["message"]["content"] or ""
    if settings.tiene_thinking(response):
        # Red de seguridad: nunca mandarle al cliente el razonamiento interno
        log.warning("El modelo %s devolvió thinking pese a think=False; se quita de la respuesta.",
                    cfg.ollama_model)
    respuesta = settings.quitar_thinking(crudo)
    log_salida(cfg, respuesta, response, time.perf_counter() - t0)
    return respuesta, response


# ==========================================
# LOGS
# ==========================================
def _corto(texto: str, n: int = 90) -> str:
    texto = texto.replace("\n", " ⏎ ")
    return texto if len(texto) <= n else texto[:n] + "…"


def log_entrada(cfg, enviados: list, company_context: dict | None):
    if not cfg.log_llm:
        return
    log.info(f"──── entrada → {cfg.ollama_model} · {len(enviados)} mensajes "
             f"(1 system + {len(enviados) - 1} de historial/pregunta)")
    if company_context:
        log.info(f"fragmentos RAG: {' | '.join(company_context)}")
    else:
        log.info("fragmentos RAG: ninguno")
    for i, m in enumerate(enviados):
        contenido = m.get("content") or ""
        vacio = "  ⚠ VACÍO" if not contenido.strip() else ""
        if cfg.log_llm >= 2:
            log.info(f"[{i}] {m['role']} ({len(contenido)} chars){vacio}:\n{contenido}\n")
        else:
            muestra = "(reglas + contexto)" if m["role"] == "system" else _corto(contenido)
            log.info(f"[{i}] {m['role']:9} {len(contenido):5} chars{vacio}  {muestra}")


def log_salida(cfg, respuesta: str, r, segundos: float):
    if not cfg.log_llm:
        return
    log.info(f"──── salida en {segundos:.2f} s · leyó {r.get('prompt_eval_count')} tokens, "
             f"generó {r.get('eval_count')} tokens")
    log.info(f"respuesta: {respuesta if cfg.log_llm >= 2 else _corto(respuesta, 200)}")
