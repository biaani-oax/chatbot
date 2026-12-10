import logging
from pathlib import Path

from app.database.connection import get_pool

# Raíz del proyecto
PROJECT_ROOT = Path(__file__).resolve().parents[2]


async def initialize_database():
    """Crea las tablas e índices que falten (idempotente)."""
    pool = get_pool()
    schema_sql = (PROJECT_ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(schema_sql)

    logging.getLogger("biaani.db").info("Base de datos inicializada correctamente.")
