import logging
import os
import time
from dataclasses import replace

import ollama
from dotenv import load_dotenv

load_dotenv()

# Modelo, temperatura, prompt, etc. ya no se leen aquí: viven en app/settings.py
# (se cambian en vivo desde la página o /admin). Esto queda por compatibilidad.
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct")
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")  # lo usan los embeddings (rag.py)

log = logging.getLogger("biaani.llm")

# Un cliente por máquina: el panel de la página puede cambiar de host (otra estación con GPU).
# Sin host en los ajustes se usa OLLAMA_HOST del .env (default http://localhost:11434).
_clientes: dict[str, ollama.Client] = {}


def cliente_de(host: str | None) -> ollama.Client:
    host = host or os.getenv("OLLAMA_HOST") or ""
    if host not in _clientes:
        _clientes[host] = ollama.Client(host=host or None)
    return _clientes[host]


cliente = cliente_de(None)   # el de OLLAMA_HOST (embeddings, benchmark)

# Para proveedor "openai" (cualquier API compatible: OpenAI, Groq, OpenRouter, LM Studio, vLLM).
# La llave solo vive en el .env, nunca en la base ni en el panel.
LLM_API_KEY = os.getenv("LLM_API_KEY", "")


# Prompt por DEFAULT (sin versiones en bot_ajustes). El que se usa de verdad se
# cambia desde la página o /admin.
# Reglas cortas y concretas: los modelos chicos (2-3B) siguen mejor
# una lista numerada que un párrafo.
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
    if model and model != cfg.modelo:   # --model del chat de consola
        cfg = replace(cfg, modelo=model)
    return generate_response_detalle(messages, company_context, conversation_summary, cfg)[0]


def generate_response_detalle(messages: list, company_context: dict = None,
                              conversation_summary: str = "", cfg=None):
    """Igual que generate_response pero devuelve también la respuesta cruda de Ollama (métricas)."""
    from app import settings
    cfg = cfg or settings.actual()

    # Cómo se apaga el thinking: lo eligió la autoprueba (app/verificar_modelo.py)
    from app.verificar_modelo import MODOS
    think, sufijo = MODOS.get(cfg.modo_thinking, MODOS["api"])
    if cfg.proveedor == "openai":
        think, sufijo = None, ""

    system_message = {
        "role": "system",
        # El interruptor /no_think de Qwen3 va al final, igual que en la prueba
        "content": cfg.system_prompt + "\n\n" + armar_contexto(company_context, conversation_summary) + sufijo,
    }

    enviados = [system_message, *messages]
    log_entrada(cfg, enviados, company_context)
    t0 = time.perf_counter()

    try:
        if cfg.proveedor == "openai":
            response = _chat_openai(enviados, cfg)
        else:
            response = cliente_de(cfg.host).chat(
                model=cfg.modelo,
                messages=enviados,
                keep_alive=cfg.keep_alive,
                **({"think": think} if think is not None else {}),
                options={
                    "temperature": cfg.temperatura,
                    "top_p": cfg.top_p,
                    "repeat_penalty": cfg.repeat_penalty,
                    "num_ctx": cfg.num_ctx,
                    "num_predict": cfg.num_predict,
                },
            )
    except Exception:
        # Lo típico: Ollama apagado (connection refused), el modelo no está descargado o la API falló
        log.error("Falló la llamada al LLM (proveedor %s, modelo %s, host %s) tras %.1f s",
                  cfg.proveedor, cfg.modelo, cfg.host or os.getenv("OLLAMA_HOST") or "localhost:11434",
                  time.perf_counter() - t0)
        raise

    crudo = response["message"]["content"] or ""
    if settings.tiene_thinking(response):
        # Red de seguridad: nunca mandarle al cliente el razonamiento interno
        log.warning("El modelo %s devolvió thinking pese a think=False; se quita de la respuesta.",
                    cfg.modelo)
    respuesta = settings.quitar_thinking(crudo)
    log_salida(cfg, respuesta, response, time.perf_counter() - t0)
    return respuesta, response


def _chat_openai(enviados: list, cfg) -> dict:
    """POST {host}/chat/completions de una API compatible con OpenAI. Devuelve la forma de Ollama."""
    import httpx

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


# ==========================================
# LOGS
# ==========================================
def _corto(texto: str, n: int = 90) -> str:
    texto = texto.replace("\n", " ⏎ ")
    return texto if len(texto) <= n else texto[:n] + "…"


def log_entrada(cfg, enviados: list, company_context: dict | None):
    if not cfg.log_llm:
        return
    log.info(f"──── entrada → {cfg.modelo} · {len(enviados)} mensajes "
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
