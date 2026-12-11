import logging
from pathlib import Path

from app.database.connection import get_pool

# Raíz del proyecto
PROJECT_ROOT = Path(__file__).resolve().parents[2]


async def initialize_database():
    """
    Corre sql/schema.sql en cada arranque. 📦 Es seguro repetirlo: todo usa
    CREATE ... IF NOT EXISTS / ADD COLUMN IF NOT EXISTS ("idempotente").
    ⭐ Para agregar una columna o tabla nueva, se agrega al final de schema.sql
       con IF NOT EXISTS y listo: se aplica sola al reiniciar.
    """
    pool = get_pool()
    schema_sql = (PROJECT_ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(schema_sql)

    logging.getLogger("biaani.db").info("Base de datos inicializada correctamente.")
