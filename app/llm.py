import os

import ollama
from dotenv import load_dotenv

load_dotenv()

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct")
# Cuánto tiempo Ollama mantiene el modelo cargado en VRAM entre mensajes.
# Con el default (5 min) la primera respuesta tras un rato sin mensajes tarda más.
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")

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
7. Si la pregunta no tiene que ver con Biaani, responde amablemente que solo puedes ayudar con temas de la academia.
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

    response = cliente.chat(
        model=model or OLLAMA_MODEL,
        messages=[system_message, *messages],
        think=False,
        keep_alive=OLLAMA_KEEP_ALIVE,
        options={
            "temperature": 0.2,
            "num_ctx": 6144,
            # Holgura para no cortar a media frase; la brevedad la pide el prompt
            "num_predict": 300,
        },
    )

    return response["message"]["content"].strip()
