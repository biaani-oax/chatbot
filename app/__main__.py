"""
Arranca el servidor del chatbot con un nivel de depuración:

    python -m app                      # como el servicio: APP_HOST:APP_PORT (127.0.0.1:8000), --debug 1
    python -m app --debug 2            # + prompts completos y JSON de cada webhook
    python -m app --debug 0 --reload   # silencioso, recarga al guardar (VS Code)

Niveles (ver app/logs.py):
    0  INFO, sin detalle del LLM
    1  INFO + resumen de cada llamada al LLM (default)
    2  DEBUG del bot + prompt y respuesta completos del LLM
    3  lo de 2 + DEBUG de librerías (httpx, telegram, uvicorn). OJO: httpx
       escribe la URL de Telegram, que lleva el TOKEN del bot.
"""
import argparse
import os

import uvicorn
from dotenv import load_dotenv

load_dotenv()  # APP_HOST / APP_PORT del .env (antes solo se leían si venían en el entorno)


def main():
    p = argparse.ArgumentParser(prog="python -m app", description="Servidor del chatbot Biaani")
    p.add_argument("--debug", type=int, choices=range(4), default=None, metavar="{0,1,2,3}",
                   help="nivel de depuración (default: BIAANI_DEBUG del .env, o 1)")
    p.add_argument("--host", default=os.getenv("APP_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.getenv("APP_PORT", "8000")))
    p.add_argument("--reload", action="store_true", help="reiniciar al guardar cambios (desarrollo)")
    args = p.parse_args()

    if args.debug is not None:
        # Por variable de entorno para que también lo vea el proceso hijo de --reload
        os.environ["BIAANI_DEBUG"] = str(args.debug)

    uvicorn.run("app.api:app", host=args.host, port=args.port, reload=args.reload,
                log_level="debug" if args.debug == 3 else "info")


if __name__ == "__main__":
    main()
