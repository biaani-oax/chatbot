"""
Índices de prueba del benchmark (uno por conocimiento × vectorización).

Usa las mismas funciones de app/rag.py para leer y partir los .md, pero con su
propio modelo de embeddings, partición, prefijos y carpeta. Guarda cada índice
en bench/.chroma/<nombre>/; el chroma_db/ del bot no se toca.
"""
import hashlib
import time
from pathlib import Path

from app import rag
from app.verificar_modelo import campo
from bench.config import Conocimiento, Embedding

BENCH_DIR = Path(__file__).resolve().parent


def carpeta_default() -> Path:
    sub = rag.PROJECT_ROOT / "conocimiento"
    return sub / "base-conocimiento" if (sub / "base-conocimiento").exists() else sub


def _juntar_h2(fragmentos: list[dict]) -> list[dict]:
    """Junta los ### que cuelgan del mismo ## en un solo fragmento."""
    grupos: dict[tuple, dict] = {}
    for f in fragmentos:
        ruta, _, cuerpo = f["texto"].partition("\n\n")
        padre = " > ".join(ruta.split(" > ")[:-1]) or ruta
        g = grupos.setdefault((f["archivo"], padre), dict(
            archivo=f["archivo"], padre=padre, titulos=[], cuerpos=[]))
        g["titulos"].append(f["titulo"])
        g["cuerpos"].append(f"### {f['titulo']}\n{cuerpo}")
    out = []
    for i, g in enumerate(grupos.values()):
        out.append(dict(
            id=f"{g['archivo']}::h2::{i:03d}",
            texto=f"{g['padre']}\n\n" + "\n\n".join(g["cuerpos"]),
            archivo=g["archivo"],
            titulo=" | ".join(g["titulos"]),
        ))
    return out


class Indice:
    def __init__(self, conocimiento: Conocimiento, emb: Embedding, cliente):
        self.con = conocimiento
        self.emb = emb
        self.cliente = cliente
        self.carpeta = Path(conocimiento.carpeta).expanduser() if conocimiento.carpeta else carpeta_default()
        if not self.carpeta.is_absolute():
            self.carpeta = rag.PROJECT_ROOT / self.carpeta
        self.prefijo_pregunta = rag.QUERY_PREFIX if emb.prefijo_pregunta == "app" else (emb.prefijo_pregunta or "")
        self.col = None
        self.fragmentos: list[dict] = []
        self.info: dict = {}

    # ---------- fragmentos ----------
    def cargar_fragmentos(self) -> list[dict]:
        if not self.carpeta.exists():
            raise RuntimeError(f"No existe {self.carpeta}. ¿Corriste 'git submodule update --init'?")
        archivos = [r for r in sorted(self.carpeta.glob("*.md"))
                    if r.name.lower() != "readme.md" and r.name not in self.con.excluir]
        frags = []
        for ruta in archivos:
            frags += rag.partir_markdown(ruta.read_text(encoding="utf-8"), ruta.name)
        if self.emb.particion == "h2":
            frags = _juntar_h2(frags)
        largos = [len(f["texto"]) for f in frags] or [0]
        self.info = dict(
            carpeta=str(self.carpeta), archivos=[r.name for r in archivos], excluidos=self.con.excluir,
            fragmentos=len(frags), caracteres=sum(largos),
            chars_por_fragmento=round(sum(largos) / max(len(frags), 1)), chars_max=max(largos),
            commit=_commit(self.carpeta),
        )
        return frags

    # ---------- embeddings ----------
    def embed(self, textos: list[str]) -> list[list[float]]:
        r = self.cliente.embed(
            model=self.emb.modelo, input=textos, keep_alive="10m",
            options={"num_gpu": 0} if self.emb.cpu else None,
        )
        return campo(r, "embeddings")

    def preparar(self) -> float:
        """Indexa (si hace falta) y deja el modelo de embeddings cargado. Devuelve segundos."""
        import chromadb

        t = time.perf_counter()
        self.fragmentos = self.cargar_fragmentos()
        if not self.fragmentos:
            raise RuntimeError(f"No hay fragmentos '###' en {self.carpeta}.")
        h = hashlib.sha256(f"{self.emb.modelo}|{self.emb.prefijo_documento}|{self.emb.particion}".encode())
        for f in self.fragmentos:
            h.update(f["texto"].encode())
        firma = h.hexdigest()[:16]

        seguro = f"{self.con.nombre}_{self.emb.nombre}".replace(":", "-").replace("/", "-")
        cliente_db = chromadb.PersistentClient(path=str(BENCH_DIR / ".chroma" / seguro))
        try:
            col = cliente_db.get_collection("bench", embedding_function=None)
            if col.metadata.get("huella") == firma and col.count() == len(self.fragmentos):
                self.col = col
        except Exception:
            pass
        reindexado = self.col is None
        if reindexado:
            try:
                cliente_db.delete_collection("bench")
            except Exception:
                pass
            vectores = []
            for i in range(0, len(self.fragmentos), 32):
                lote = self.fragmentos[i:i + 32]
                vectores += self.embed([self.emb.prefijo_documento + f["texto"] for f in lote])
            self.col = cliente_db.create_collection(
                "bench", embedding_function=None, metadata={"hnsw:space": "cosine", "huella": firma})
            self.col.add(
                ids=[f["id"] for f in self.fragmentos],
                documents=[f["texto"] for f in self.fragmentos],
                embeddings=vectores,
                metadatas=[{"archivo": f["archivo"], "titulo": f["titulo"]} for f in self.fragmentos],
            )
        vec = self.embed(["calentar"])  # que el modelo quede cargado en memoria
        self.info.update(reindexado=reindexado, dimensiones=len(vec[0]) if vec else None,
                         preparar_s=round(time.perf_counter() - t, 2))
        return self.info["preparar_s"]

    def buscar(self, consulta: str) -> tuple[list, float]:
        """Devuelve [(distancia, texto, meta)] y los ms que tardó (embedding + búsqueda)."""
        t = time.perf_counter()
        r = self.col.query(query_embeddings=self.embed([self.prefijo_pregunta + consulta]),
                           n_results=min(self.emb.k, self.col.count()))
        ms = (time.perf_counter() - t) * 1000
        return list(zip(r["distances"][0], r["documents"][0], r["metadatas"][0])), ms


def _commit(carpeta: Path) -> str | None:
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(carpeta), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=5).stdout.strip() or None
    except Exception:
        return None
