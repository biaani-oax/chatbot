"""
╭──────────────────────────────────────────────────────────────────────╮
│  rag.py · Búsqueda en el conocimiento (RAG)  ⭐                       │
╰──────────────────────────────────────────────────────────────────────╯
RAG = en vez de meterle al modelo TODO lo que sabe Biaani, se buscan los 3
pedazos más parecidos a la pregunta y solo esos van al prompt.

Mini RAG de Biaani: indexa los .md del submódulo `conocimiento/` en Chroma
y recupera los fragmentos más parecidos a la pregunta del usuario.

Sigue las reglas del README del repo de conocimiento:
- Cada "###" es un fragmento; se le antepone la ruta de títulos (# > ## > ###).
- Se quitan el frontmatter (--- ... ---) y los comentarios HTML.
- README.md no se indexa.
- [COMPLETAR: ...] se reemplaza para que el bot nunca lo muestre.

🔧 Perillas: RAG_TOP_K (cuántos pedazos) y RAG_MAX_DIST (qué tan parecidos),
   también en vivo desde la página. EMBED_MODEL cambia cómo se "entiende" el
   texto: probarlo con el benchmark (bench/).
📦 Chroma (la base de vectores) se usa como en cualquier tutorial.

Uso manual (reindexar a la fuerza):
    python -m app.rag --reindex
    python -m app.rag "¿cuánto cuesta la membresía?"
"""
import hashlib
import logging
import os
import re
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_DIR = Path(os.getenv("KNOWLEDGE_DIR", PROJECT_ROOT / "conocimiento"))
CHROMA_DIR = Path(os.getenv("CHROMA_DIR", PROJECT_ROOT / "chroma_db"))
EMBED_MODEL = os.getenv("EMBED_MODEL", "qwen3-embedding:0.6b")
# Vacío (default) = Ollama decide, normalmente GPU. "0" = forzar CPU.
EMBED_NUM_GPU = os.getenv("EMBED_NUM_GPU", "")
TOP_K = int(os.getenv("RAG_TOP_K", "3"))
# Distancia coseno máxima (0 = idéntico, 2 = opuesto). Fragmentos más lejanos
# se descartan para no meterle ruido al LLM ante un "hola" o "gracias".
# Calíbralo con:  python -m app.rag "tu pregunta"  (muestra la distancia)
MAX_DIST = float(os.getenv("RAG_MAX_DIST", "1.0"))
COLLECTION = "biaani"

log = logging.getLogger("biaani.rag")

# Qwen3-Embedding rinde mejor si la PREGUNTA lleva instrucción (los documentos no)
QUERY_PREFIX = (
    "Instruct: Dada una pregunta de un cliente, encuentra la información "
    "de la academia Biaani que la responde\nQuery: "
)
PENDIENTE = "(Dato pendiente: se confirma por WhatsApp con una persona del equipo.)"

_collection = None


# ==========================================
# 1. LEER Y PARTIR LOS MARKDOWN
# ==========================================
def limpiar(texto: str) -> str:
    texto = re.sub(r"\A---\n.*?\n---\n", "", texto, flags=re.DOTALL)  # frontmatter
    texto = re.sub(r"<!--.*?-->", "", texto, flags=re.DOTALL)         # notas del dueño
    texto = re.sub(r"\[COMPLETAR[^\]]*\]", PENDIENTE, texto)
    texto = re.sub(r"^-{3,}\s*$", "", texto, flags=re.MULTILINE)      # separadores ---
    return texto


def partir_markdown(texto: str, archivo: str) -> list[dict]:
    """Devuelve un fragmento por cada '###' con su ruta de títulos."""
    fragmentos = []
    h1 = h2 = h3 = ""
    cuerpo: list[str] = []

    def cerrar():
        contenido = "\n".join(cuerpo).strip()
        if h3 and contenido:
            ruta = " > ".join(t for t in (h1, h2, h3) if t)
            fragmentos.append({
                "id": f"{archivo}::{len(fragmentos):03d}",
                "texto": f"{ruta}\n\n{contenido}",
                "archivo": archivo,
                "titulo": h3,
            })

    for linea in limpiar(texto).splitlines():
        if linea.startswith("### "):
            cerrar()
            h3, cuerpo = linea[4:].strip(), []
        elif linea.startswith("## "):
            cerrar()
            h2, h3, cuerpo = linea[3:].strip(), "", []
        elif linea.startswith("# "):
            cerrar()
            h1, h2, h3, cuerpo = linea[2:].strip(), "", "", []
        else:
            cuerpo.append(linea)
    cerrar()
    return fragmentos


def cargar_fragmentos() -> list[dict]:
    if not KNOWLEDGE_DIR.exists():
        raise RuntimeError(
            f"No existe {KNOWLEDGE_DIR}. ¿Corriste 'git submodule update --init'?"
        )
    fragmentos = []
    for ruta in sorted(KNOWLEDGE_DIR.glob("*.md")):
        if ruta.name.lower() == "readme.md":
            continue
        fragmentos += partir_markdown(ruta.read_text(encoding="utf-8"), ruta.name)
    return fragmentos


def huella(fragmentos: list[dict]) -> str:
    """Cambia si cambia cualquier md o el modelo de embeddings."""
    h = hashlib.sha256(EMBED_MODEL.encode())
    for f in fragmentos:
        h.update(f["texto"].encode())
    return h.hexdigest()[:16]


# ==========================================
# 2. EMBEDDINGS (Ollama) + CHROMA
# ==========================================
def embed(textos: list[str]) -> list[list[float]]:
    from app.llm import cliente, OLLAMA_KEEP_ALIVE
    r = cliente.embed(
        keep_alive=OLLAMA_KEEP_ALIVE,
        model=EMBED_MODEL,
        input=textos,
        options={"num_gpu": int(EMBED_NUM_GPU)} if EMBED_NUM_GPU != "" else None,
    )
    return r["embeddings"]


def indexar(forzar: bool = False):
    """Reindexa solo si los md cambiaron (o si se fuerza)."""
    global _collection
    import chromadb

    fragmentos = cargar_fragmentos()
    firma = huella(fragmentos)
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))

    try:
        actual = client.get_collection(COLLECTION, embedding_function=None)
        # count() también se compara: si un indexado anterior falló a medias
        # (p. ej. Ollama caído), la colección queda vacía con la huella correcta.
        if (not forzar and actual.metadata.get("huella") == firma
                and actual.count() == len(fragmentos)):
            _collection = actual
            log.info("Índice al día (%d fragmentos).", actual.count())
            return
        client.delete_collection(COLLECTION)
    except Exception:
        pass  # no existía

    if not fragmentos:
        raise RuntimeError(f"No hay fragmentos '###' en {KNOWLEDGE_DIR}.")
    # Embeddings ANTES de crear la colección: si Ollama falla, no queda
    # una colección vacía que luego parezca "al día".
    vectores = embed([f["texto"] for f in fragmentos])

    col = client.create_collection(
        COLLECTION,
        embedding_function=None,
        metadata={"hnsw:space": "cosine", "huella": firma},
    )
    col.add(
        ids=[f["id"] for f in fragmentos],
        documents=[f["texto"] for f in fragmentos],
        embeddings=vectores,
        metadatas=[{"archivo": f["archivo"], "titulo": f["titulo"]} for f in fragmentos],
    )
    _collection = col
    log.info("Reindexados %d fragmentos de %s/.", len(fragmentos), KNOWLEDGE_DIR.name)


def buscar_con_distancia(pregunta: str, k: int = TOP_K) -> list[tuple[float, str, dict]]:
    if _collection is None:
        indexar()
    if _collection.count() == 0:
        return []
    r = _collection.query(
        query_embeddings=embed([QUERY_PREFIX + pregunta]),
        n_results=min(k, _collection.count()),
    )
    return list(zip(r["distances"][0], r["documents"][0], r["metadatas"][0]))


def buscar(pregunta: str, k: int | None = None, max_dist: float | None = None) -> dict:
    """
    Devuelve los k fragmentos más parecidos (y más cercanos que MAX_DIST)
    como {"archivo > titulo": {category, content}}.
    La llave incluye el archivo: dos .md pueden tener el mismo "### Precio".
    """
    # k y max_dist llegan de la configuración en vivo; si no, los del .env
    k = TOP_K if k is None else k
    max_dist = MAX_DIST if max_dist is None else max_dist
    if k <= 0:
        return {}
    resultados = buscar_con_distancia(pregunta, k)
    for dist, _, meta in resultados:
        log.debug("dist=%.3f %s [%s] %s", dist, "OK" if dist <= max_dist else "--",
                  meta["archivo"], meta["titulo"])
    return {
        f"{meta['archivo']} > {meta['titulo']}": {"category": meta["archivo"], "content": doc}
        for dist, doc, meta in resultados
        if dist <= max_dist
    }


if __name__ == "__main__":
    import sys
    from app.logs import configurar_logs

    configurar_logs()
    if "--reindex" in sys.argv:
        indexar(forzar=True)
    elif len(sys.argv) > 1:
        for dist, doc, meta in buscar_con_distancia(" ".join(sys.argv[1:])):
            marca = "OK " if dist <= MAX_DIST else "-- "
            print(f"\n{marca}dist={dist:.3f} [{meta['archivo']}] {meta['titulo']}\n{doc[:300]}")
        print(f"\n(Se usan los marcados OK: RAG_MAX_DIST={MAX_DIST})")
    else:
        for f in cargar_fragmentos():
            print(f"{f['id']:32} {len(f['texto']):5} chars  {f['titulo']}")
