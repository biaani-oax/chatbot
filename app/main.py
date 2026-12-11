
import argparse
import os

from app.logs import configurar_logs
from app.llm import generate_response
from app import settings
from app import rag


def main():

    parser = argparse.ArgumentParser(
        description="Chatbot de Biaani"
    )

    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Modelo de Ollama (default: OLLAMA_MODEL del .env). Este chat no lee la base."
    )

    parser.add_argument(
        "--debug", type=int, choices=range(4), default=None,
        help="Nivel de depuración 0-3, igual que python -m app (2 = ver el prompt completo)"
    )

    args = parser.parse_args()
    if args.debug is not None:
        os.environ["BIAANI_DEBUG"] = str(args.debug)
    configurar_logs()

    model = args.model or settings.actual().modelo
    messages = []

    print("=" * 45)
    print("       CHATBOT BIAANI")
    print("=" * 45)
    print(f"Modelo utilizado: {model}")
    print("Escribe 'salir' para terminar.\n")

    while True:

        try:
            user_input = input("Tú: ").strip()

            if user_input.lower() == "salir":
                break

            if not user_input:
                continue

            messages.append({
                "role": "user",
                "content": user_input
            })

            anteriores = [m["content"] for m in messages[:-1] if m["role"] == "user"]
            contexto = rag.buscar("\n".join(anteriores[-1:] + [user_input]))
            answer = generate_response(messages, model, contexto)

            messages.append({
                "role": "assistant",
                "content": answer
            })

            print(f"\nBiaani: {answer}\n")

        except KeyboardInterrupt:
            print("\n\nChat interrumpido.")
            break

    print("\n" + "=" * 45)
    print(f"Modelo utilizado: {model}")
    print("Chatbot finalizado.")
    print("=" * 45)


if __name__ == "__main__":
    main()
