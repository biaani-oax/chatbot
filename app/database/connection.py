"""
╭──────────────────────────────────────────────────────────────────────╮
│  connection.py · Conexión a PostgreSQL  📦                            │
╰──────────────────────────────────────────────────────────────────────╯
connect_db() al arrancar, get_pool() para usarla, close_db() al apagar.
La dirección de la base viene de DATABASE_URL en el .env.
"""

import os
import asyncpg

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

# 📦 Un "pool" = varias conexiones abiertas que se prestan y se devuelven.
#    Abrir una conexión por mensaje sería lento. Esto es igual en cualquier app
#    con asyncpg; no hace falta moverle.
pool = None


async def connect_db():
    global pool

    if pool is not None:
        return pool

    if not DATABASE_URL:
        raise RuntimeError(
            "No se encontró DATABASE_URL en el archivo .env"
        )

    try:
        pool = await asyncpg.create_pool(
            dsn=DATABASE_URL,
            min_size=1,
            max_size=10,          # 🔧 conexiones a la vez; 10 sobra para este bot
            command_timeout=30
        )
    except asyncpg.InvalidCatalogNameError as e:
        raise RuntimeError(
            f"{e}. Crea la base de datos con: python -m app.database.setup "
            "(ver README, sección 'Base de datos')"
        ) from e

    return pool


async def close_db():
    global pool

    if pool is not None:
        await pool.close()
        pool = None


def get_pool():
    if pool is None:
        raise RuntimeError(
            "PostgreSQL no está conectado"
        )

    return pool
