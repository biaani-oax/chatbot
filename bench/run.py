"""
Benchmark del chatbot: compara modelos de chat, modelos de embeddings,
versiones del conocimiento (.md) y versiones del prompt con las mismas preguntas.

No modifica la app: reutiliza app.rag y app.llm y solo cambia sus variables en memoria.
Cada combinación de (embeddings, conocimiento) tiene su propio índice en bench/.chroma/,
así que el chroma_db/ del bot en producción no se toca.

Ejemplos (desde la raíz del repo, con el venv activo):
    python -m bench.run                                      # config actual del .env
    python -m bench.run --solo-rag --embed qwen3-embedding:0.6b qwen3-embedding:4b
    python -m bench.run --llm qwen2.5:3b-instruct qwen3.5:2b --rep 3
    python -m bench.run --conocimiento humano=~/biaani/base-conocimiento ia=bench/variantes/ia
    python -m bench.run --prompt actual=- corto=bench/prompts/corto.txt

Resultados: tabla en pantalla + bench/resultados/<fecha>.csv (una fila por respuesta)
            + bench/resultados/<fecha>.md (resumen).
"""
import argparse
import csv
import statistics as st
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from app import llm, rag
from bench.preguntas import PREGUNTAS

BENCH_DIR = Path(__file__).resolve().parent
RESULTADOS = BENCH_DIR / "resultados"
NS = 1e9  # Ollama reporta duraciones en nanosegundos


def norm(t: str) -> str:
    t = unicodedata.normalize("NFD", t.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def p(lista, q):
    if not lista:
        return float("nan")
    lista = sorted(lista)
    return lista[min(len(lista) - 1, int(round(q * (len(lista) - 1))))]


def conocimiento_default() -> str:
    sub = rag.PROJECT_ROOT / "conocimiento"
    return str(sub / "base-conocimiento") if (sub / "base-conocimiento").exists() else str(sub)


def pares(valores: list[str], default_nombre: str) -> list[tuple[str, str]]:
    """'nombre=valor' o solo 'valor'."""
    out = []
    for v in valores:
        nombre, _, val = v.partition("=") if "=" in v else (Path(v).name or default_nombre, "", v)
        out.append((nombre, val))
    return out


# ==========================================
# RAG
# ==========================================
def preparar_rag(embed_model: str, carpeta: str, nombre_con: str, excluir: list[str], cpu: bool) -> float:
    rag.EMBED_MODEL = embed_model
    rag.EMBED_NUM_GPU = "0" if cpu else ""
    rag.KNOWLEDGE_DIR = Path(carpeta).expanduser()
    seguro = f"{embed_model}_{nombre_con}".replace(":", "-").replace("/", "-")
    rag.CHROMA_DIR = BENCH_DIR / ".chroma" / seguro
    rag._collection = None

    original = rag.cargar_fragmentos.__wrapped__ if hasattr(rag.cargar_fragmentos, "__wrapped__") else rag.cargar_fragmentos

    def filtrados():
        return [f for f in original() if f["archivo"] not in excluir]

    filtrados.__wrapped__ = original
    rag.cargar_fragmentos = filtrados

    t = time.perf_counter()
    rag.indexar(forzar=False)
    rag.embed(["calentar"])  # que el modelo de embeddings quede cargado
    return time.perf_counter() - t


def consulta_de(q: dict) -> str:
    # Igual que conversation.py: pregunta anterior del usuario + la actual
    previas = [t for r, t in q.get("historial", []) if r == "user"]
    return "\n".join(previas[-1:] + [q["pregunta"]])


def evaluar_rag(q: dict, k: int) -> dict:
    t = time.perf_counter()
    res = rag.buscar_con_distancia(consulta_de(q), k)
    ms = (time.perf_counter() - t) * 1000
    claves = [norm(f"{m['archivo']} > {m['titulo']}") for _, _, m in res]
    esperados = [norm(e) for e in q.get("esperados", [])]
    rango = next((i + 1 for i, c in enumerate(claves) if any(e in c for e in esperados)), None)
    contexto = {
        f"{m['archivo']} > {m['titulo']}": {"category": m["archivo"], "content": doc}
        for d, doc, m in res if d <= rag.MAX_DIST
    }
    return dict(
        rag_ms=ms,
        rango=rango,
        hit1=int(rango == 1) if esperados else None,
        hitk=int(rango is not None) if esperados else None,
        rr=(1 / rango if rango else 0.0) if esperados else None,
        dist_top=res[0][0] if res else None,
        encontrados=" | ".join(f"{m['titulo'][:40]} ({d:.2f})" for d, _, m in res),
        contexto=contexto,
        ctx_chars=sum(len(v["content"]) for v in contexto.values()),
    )


# ==========================================
# LLM
# ==========================================
def responder(modelo: str, system_prompt: str, q: dict, contexto: dict, num_ctx: int) -> dict:
    mensajes = [{"role": r, "content": t} for r, t in q.get("historial", [])]
    mensajes.append({"role": "user", "content": q["pregunta"]})
    system = {"role": "system", "content": system_prompt + "\n\n" + llm.armar_contexto(contexto)}

    t = time.perf_counter()
    r = llm.cliente.chat(
        model=modelo, messages=[system, *mensajes], think=False, keep_alive="10m",
        options={"temperature": 0.2, "num_ctx": num_ctx, "num_predict": 300},
    )
    total = time.perf_counter() - t
    texto = r["message"]["content"].strip()
    tn = norm(texto)
    debe = [norm(x) for x in q.get("debe", [])]
    no_debe = [norm(x) for x in q.get("no_debe", [])]
    ok = (not debe or any(x in tn for x in debe)) and not any(x in tn for x in no_debe)
    eval_s = (r.get("eval_duration") or 0) / NS
    return dict(
        llm_s=total,
        carga_s=(r.get("load_duration") or 0) / NS,
        prompt_tok=r.get("prompt_eval_count") or 0,
        prompt_s=(r.get("prompt_eval_duration") or 0) / NS,
        resp_tok=r.get("eval_count") or 0,
        tok_s=(r.get("eval_count") or 0) / eval_s if eval_s else 0,
        ok=int(ok),
        respuesta=texto.replace("\n", " ⏎ "),
    )


def descargar(modelo: str):
    try:
        llm.cliente.generate(model=modelo, prompt="", keep_alive=0)
    except Exception:
        pass


# ==========================================
# MAIN
# ==========================================
def main():
    ap = argparse.ArgumentParser(description="Benchmark del chatbot Biaani")
    ap.add_argument("--llm", nargs="+", default=[llm.OLLAMA_MODEL], help="modelos de chat")
    ap.add_argument("--embed", nargs="+", default=[rag.EMBED_MODEL], help="modelos de embeddings")
    ap.add_argument("--conocimiento", nargs="+", default=[f"actual={conocimiento_default()}"],
                    help="carpetas de .md, como nombre=ruta")
    ap.add_argument("--prompt", nargs="+", default=["actual=-"],
                    help="prompts del sistema, como nombre=archivo.txt ('-' = el de app/llm.py)")
    ap.add_argument("--excluir", nargs="*", default=["05_alumnos_inscritos.md"],
                    help="archivos .md que no se indexan (default: el de inscritos)")
    ap.add_argument("--k", type=int, default=rag.TOP_K, help="fragmentos por pregunta")
    ap.add_argument("--num-ctx", type=int, default=6144)
    ap.add_argument("--rep", type=int, default=1, help="repeticiones de cada pregunta (para promediar tiempos)")
    ap.add_argument("--embed-cpu", action="store_true", help="forzar embeddings en CPU")
    ap.add_argument("--solo-rag", action="store_true", help="solo medir la búsqueda, sin LLM")
    ap.add_argument("--tipo", nargs="*", help="solo preguntas de estos tipos")
    args = ap.parse_args()

    preguntas = [q for q in PREGUNTAS if not args.tipo or q["tipo"] in args.tipo]
    prompts = [(n, llm.SYSTEM_PROMPT if f == "-" else Path(f).read_text(encoding="utf-8").strip())
               for n, f in pares(args.prompt, "prompt")]
    RESULTADOS.mkdir(exist_ok=True)
    sello = datetime.now().strftime("%Y-%m-%d_%H%M")
    filas, resumen = [], []

    for nombre_con, carpeta in pares(args.conocimiento, "conocimiento"):
        for emb in args.embed:
            print(f"\n=== Conocimiento '{nombre_con}' · embeddings {emb}{' (CPU)' if args.embed_cpu else ''}")
            idx_s = preparar_rag(emb, carpeta, nombre_con, args.excluir, args.embed_cpu)
            rag_res = {q["id"]: [evaluar_rag(q, args.k) for _ in range(args.rep)] for q in preguntas}
            # métricas de recuperación (no dependen del LLM)
            prim = [v[0] for v in rag_res.values()]
            con_esp = [r for r in prim if r["hitk"] is not None]
            base = dict(
                conocimiento=nombre_con, embed=emb, k=args.k,
                fragmentos=rag._collection.count(), indexar_s=round(idx_s, 1),
                hit1=st.mean(r["hit1"] for r in con_esp) if con_esp else None,
                hitk=st.mean(r["hitk"] for r in con_esp) if con_esp else None,
                mrr=st.mean(r["rr"] for r in con_esp) if con_esp else None,
                rag_ms_p50=p([r["rag_ms"] for v in rag_res.values() for r in v], .5),
                ctx_chars=st.mean(r["ctx_chars"] for r in prim),
            )
            fallos = [q["id"] for q in preguntas if rag_res[q["id"]][0]["hitk"] == 0]
            print(f"   RAG: hit@1={base['hit1']:.0%} hit@{args.k}={base['hitk']:.0%} MRR={base['mrr']:.2f} "
                  f"búsqueda p50={base['rag_ms_p50']:.0f} ms" + (f"  · no encontró: {', '.join(fallos)}" if fallos else ""))

            if args.solo_rag:
                resumen.append(base | dict(llm="-", prompt="-"))
                for q in preguntas:
                    r = rag_res[q["id"]][0]
                    filas.append(base | dict(llm="-", prompt="-", id=q["id"], tipo=q["tipo"],
                                             rango=r["rango"], dist_top=r["dist_top"], encontrados=r["encontrados"]))
                continue

            for modelo in args.llm:
                for nombre_p, texto_p in prompts:
                    print(f"   → {modelo} · prompt '{nombre_p}'", end="", flush=True)
                    responder(modelo, texto_p, preguntas[0], {}, args.num_ctx)  # calentar (carga a VRAM)
                    res = []
                    for q in preguntas:
                        for rep in range(args.rep):
                            r_rag = rag_res[q["id"]][rep]
                            r = responder(modelo, texto_p, q, r_rag["contexto"], args.num_ctx)
                            total = r_rag["rag_ms"] / 1000 + r["llm_s"]
                            res.append(r | dict(total_s=total))
                            filas.append(base | dict(
                                llm=modelo, prompt=nombre_p, id=q["id"], tipo=q["tipo"], rep=rep,
                                rango=r_rag["rango"], dist_top=r_rag["dist_top"], encontrados=r_rag["encontrados"],
                                rag_ms=round(r_rag["rag_ms"]), **{k: (round(v, 3) if isinstance(v, float) else v)
                                                                   for k, v in r.items()}, total_s=round(total, 2)))
                        print(".", end="", flush=True)
                    resumen.append(base | dict(
                        llm=modelo, prompt=nombre_p,
                        correctas=st.mean(r["ok"] for r in res),
                        total_p50=p([r["total_s"] for r in res], .5),
                        total_p90=p([r["total_s"] for r in res], .9),
                        prompt_s_p50=p([r["prompt_s"] for r in res], .5),
                        tok_s=st.mean(r["tok_s"] for r in res if r["tok_s"]),
                        resp_tok=st.mean(r["resp_tok"] for r in res),
                    ))
                    malas = sorted({f["id"] for f in filas if f.get("llm") == modelo and f.get("prompt") == nombre_p
                                    and f.get("conocimiento") == nombre_con and f.get("embed") == emb and f.get("ok") == 0})
                    u = resumen[-1]
                    print(f"\n     correctas={u['correctas']:.0%}  total p50={u['total_p50']:.2f}s p90={u['total_p90']:.2f}s  "
                          f"{u['tok_s']:.0f} tok/s" + (f"  · fallaron: {', '.join(malas)}" if malas else ""))
                descargar(modelo)

    # ---------- Guardar ----------
    csv_path = RESULTADOS / f"{sello}.csv"
    campos = sorted({k for f in filas for k in f}, key=lambda k: list(filas[0]).index(k) if k in filas[0] else 999)
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=campos)
        w.writeheader()
        w.writerows(filas)

    def f(v, fmt):
        return "-" if v is None or (isinstance(v, float) and v != v) else format(v, fmt)

    lineas = [f"# Benchmark {sello}", "", f"Preguntas: {len(preguntas)} · repeticiones: {args.rep} · k={args.k} · "
              f"num_ctx={args.num_ctx} · embeddings en {'CPU' if args.embed_cpu else 'GPU'}", "",
              "| conocimiento | embed | llm | prompt | hit@1 | hit@k | MRR | búsqueda ms | correctas | total p50 s | total p90 s | tok/s |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in resumen:
        lineas.append(f"| {r['conocimiento']} | {r['embed']} | {r['llm']} | {r['prompt']} | {f(r['hit1'], '.0%')} | "
                      f"{f(r['hitk'], '.0%')} | {f(r['mrr'], '.2f')} | {f(r['rag_ms_p50'], '.0f')} | "
                      f"{f(r.get('correctas'), '.0%')} | {f(r.get('total_p50'), '.2f')} | {f(r.get('total_p90'), '.2f')} | "
                      f"{f(r.get('tok_s'), '.0f')} |")
    md_path = RESULTADOS / f"{sello}.md"
    md_path.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lineas[4:]))
    print(f"\nDetalle: {csv_path}\nResumen: {md_path}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nInterrumpido.")
