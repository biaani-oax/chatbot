"""Instalación de la base de datos del chatbot.

Uso:
    python -m app.database.setup
    python -m app.database.setup --admin-url postgresql://postgres:CLAVE@localhost:5432/postgres

Qué hace (se puede correr las veces que quieras, no borra nada):
  1. Lee DATABASE_URL del .env (ej. postgresql://biaani:clave@localhost:5432/biaani_chatbot).
  2. Si se da una cuenta admin (--admin-url o DATABASE_ADMIN_URL), crea el usuario
     de DATABASE_URL si no existe.
  3. Crea la base de datos (biaani_chatbot) si no existe.
  4. Crea las tablas e índices de sql/schema.sql que falten.
"""

import argparse
import asyncio
import os
import sys
from urllib.parse import unquote, urlsplit, urlunsplit

import asyncpg
from dotenv import load_dotenv

load_dotenv()

NOMBRE_POR_DEFECTO = "biaani_chatbot"


def partes_url(url):
    """Devuelve (usuario, clave, base) de una URL de Postgres."""
    p = urlsplit(url)
    base = unquote(p.path.lstrip("/")) or None
    return (
        unquote(p.username) if p.username else None,
        unquote(p.password) if p.password else None,
        base,
    )


def con_base(url, base):
    """Misma URL pero apuntando a otra base de datos."""
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, "/" + base, p.query, p.fragment))


def ident(nombre):
    """Nombre seguro para SQL (entre comillas dobles)."""
    return '"' + nombre.replace('"', '""') + '"'


def literal(texto):
    return "'" + texto.replace("'", "''") + "'"


async def conectar_mantenimiento(url):
    """Conecta a la base 'postgres' (o 'template1') del mismo servidor."""
    ultimo_error = None
    for base in ("postgres", "template1"):
        try:
            return await asyncpg.connect(dsn=con_base(url, base), timeout=10)
        except asyncpg.InvalidCatalogNameError as e:
            ultimo_error = e
    raise ultimo_error


async def crear_usuario_si_falta(admin, usuario, clave):
    existe = await admin.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", usuario)
    if existe:
        print(f"[OK] El usuario '{usuario}' ya existe.")
        return
    sql = f"CREATE ROLE {ident(usuario)} LOGIN"
    if clave:
        sql += f" PASSWORD {literal(clave)}"
    await admin.execute(sql)
    print(f"[OK] Usuario '{usuario}' creado.")


async def crear_base_si_falta(conn, base, dueno):
    existe = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", base)
    if existe:
        print(f"[OK] La base de datos '{base}' ya existe.")
        return
    sql = f"CREATE DATABASE {ident(base)} ENCODING 'UTF8' TEMPLATE template0"
    if dueno:
        sql += f" OWNER {ident(dueno)}"
    await conn.execute(sql)  # CREATE DATABASE no puede ir dentro de una transacción
    print(f"[OK] Base de datos '{base}' creada.")


async def main():
    parser = argparse.ArgumentParser(description="Crea la base de datos del chatbot y sus tablas.")
    parser.add_argument(
        "--admin-url",
        default=os.getenv("DATABASE_ADMIN_URL"),
        help="URL de una cuenta con permiso para crear bases/usuarios (ej. el usuario postgres). "
             "Si no se da, se usa la misma cuenta de DATABASE_URL.",
    )
    args = parser.parse_args()

    url = os.getenv("DATABASE_URL")
    if not url:
        print("[ERROR] Falta DATABASE_URL en el .env. Ejemplo:")
        print(f"  DATABASE_URL=postgresql://biaani:tu_clave@localhost:5432/{NOMBRE_POR_DEFECTO}")
        return 1

    usuario, clave, base = partes_url(url)
    if not base:
        base = NOMBRE_POR_DEFECTO
        url = con_base(url, base)
        print(f"(DATABASE_URL no trae nombre de base; se usa '{base}')")

    print(f"Base de datos: {base}  ·  usuario: {usuario or '(por defecto)'}")

    # 1-2. Usuario y base de datos
    try:
        if args.admin_url:
            admin = await conectar_mantenimiento(args.admin_url)
            try:
                if usuario:
                    await crear_usuario_si_falta(admin, usuario, clave)
                await crear_base_si_falta(admin, base, usuario)
            finally:
                await admin.close()
        else:
            conn = await conectar_mantenimiento(url)
            try:
                await crear_base_si_falta(conn, base, None)
            finally:
                await conn.close()
    except asyncpg.InvalidPasswordError:
        print("[ERROR] Usuario o contraseña incorrectos.")
        print("  Si el usuario aún no existe, vuelve a correr con la cuenta admin:")
        print("  python -m app.database.setup --admin-url postgresql://postgres:CLAVE@localhost:5432/postgres")
        return 1
    except asyncpg.InsufficientPrivilegeError:
        print(f"[ERROR] El usuario '{usuario}' no tiene permiso para crear bases de datos.")
        print("  Corre de nuevo con una cuenta admin:")
        print("  python -m app.database.setup --admin-url postgresql://postgres:CLAVE@localhost:5432/postgres")
        return 1
    except (OSError, asyncio.TimeoutError) as e:
        print(f"[ERROR] No se pudo conectar a PostgreSQL ({e}).")
        print("  ¿Está corriendo el servicio? ¿El host y puerto de DATABASE_URL son correctos?")
        return 1

    # 3. Tablas (usa la misma conexión que el servidor)
    os.environ["DATABASE_URL"] = url
    from app.database import connection
    from app.database.initialize import initialize_database

    connection.DATABASE_URL = url
    try:
        await connection.connect_db()
        await initialize_database()
        async with connection.get_pool().acquire() as conn:
            tablas = await conn.fetch(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name"
            )
        print("[OK] Tablas:", ", ".join(t["table_name"] for t in tablas))
    except asyncpg.InsufficientPrivilegeError:
        print(f"[ERROR] El usuario '{usuario}' no puede crear tablas en '{base}'.")
        print("  Como admin, en psql:")
        print(f"  ALTER DATABASE {base} OWNER TO {usuario};")
        print(f"  \\c {base}")
        print(f"  ALTER SCHEMA public OWNER TO {usuario};")
        return 1
    finally:
        await connection.close_db()

    print("\nListo. Ya puedes arrancar el servidor.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
