"""
Benchmark del chatbot: prueba combinaciones de modelo de chat, prompt del sistema,
parámetros de generación, conocimiento (.md) y vectorización (embeddings,
partición, k) con las mismas preguntas, y genera un reporte con calificaciones.

Qué combinaciones se prueban y cómo se califican está en bench/matriz.toml.
No modifica la app ni su índice (chroma_db/): usa sus propios índices en bench/.chroma/.

Uso (desde la raíz del repo, con el venv activo):
    python -m bench.run --plan                     # qué va a correr y cuánto tardaría
    python -m bench.run                            # corre bench/matriz.toml
    python -m bench.run --matriz bench/mi.toml     # otra matriz
    python -m bench.run --llm qwen3:4b             # solo ese modelo (de la matriz o nuevo)
    python -m bench.run --solo-rag                 # solo la búsqueda (rápido, sin LLM)
    python -m bench.run --tipo precio seguimiento --rep 1
    python -m bench.run --rapido                   # 1 repetición, modo por_factor

Resultados en bench/resultados/<fecha>/: reporte.md, resumen.csv, respuestas.csv, datos.json
"""
import argparse
import os
import platform
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import ollama

from app import llm, rag
from app.verificar_modelo import campo, verificar
from bench import calificar as cal
from bench import reporte
from bench.config import Modelo, cargar
from bench.indice import Indice
from bench.preguntas import PREGUNTAS

BENCH_DIR = Path(__file__).resolve().parent
RESULTADOS = BENCH_DIR / "resultados"
NS = 1e9  # Ollama reporta duraciones en nanosegundos


# ==========================================
# RAG
# ==========================================
def consulta_de(q: dict) -> str:
    # Igual que conversation.py: pregunta anterior del usuario + la actual
    previas = [t for r, t in q.get("historial", []) if r == "user"]
    return "\n".join(previas[-1:] + [q["pregunta"]])


def evaluar_rag(indice: Indice, q: dict) -> dict:
    res, ms = indice.buscar(consulta_de(q))
    claves = [cal.norm(f"{m['archivo']} > {m['titulo']}") for _, _, m in res]
    esperados = [cal.norm(e) for e in q.get("esperados", [])]
    rango = next((i + 1 for i, c in enumerate(claves) if any(e in c for e in esperados)), None)
    contexto = {
        f"{m['archivo']} > {m['titulo']}": {"category": m["archivo"], "content": doc}
        for d, doc, m in res if d <= indice.emb.max_dist
    }
    return dict(
        id=q["id"], rag_ms=ms, rango=rango,
        hit1=int(rango == 1) if esperados else None,
        hitk=int(rango is not None) if esperados else None,
        rr=(1 / rango if rango else 0.0) if esperados else None,
        dist_top=round(res[0][0], 3) if res else None,
        usados=len(contexto),
        encontrados=" | ".join(f"{m['titulo'][:40]} ({d:.2f})" for d, _, m in res),
        contexto=contexto,
        ctx_chars=sum(len(v["content"]) for v in contexto.values()),
    )


# ==========================================
# LLM
# ==========================================
def llamar(modelo: Modelo, system: str, mensajes: list, opciones: dict):
    kwargs = dict(model=modelo.nombre, messages=[{"role": "system", "content": system}, *mensajes],
                  keep_alive="10m", options=opciones)
    if modelo.think != "omitir":
        kwargs["think"] = bool(modelo.think)
    try:
        return llm.cliente.chat(**kwargs)
    except ollama.ResponseError as e:
        if "think" in kwargs and "think" in str(e).lower():  # modelo sin soporte de thinking
            kwargs.pop("think")
            return llm.cliente.chat(**kwargs)
        raise


def responder(combo, q: dict, r_rag: dict, umbrales: dict) -> dict:
    mensajes = [{"role": r, "content": t} for r, t in q.get("historial", [])]
    mensajes.append({"role": "user", "content": q["pregunta"]})
    contexto_txt = llm.armar_contexto(r_rag["contexto"])
    system = combo.prompt.texto + "\n\n" + contexto_txt + combo.modelo.sufijo_sistema

    t = time.perf_counter()
    try:
        r = llamar(combo.modelo, system, mensajes, combo.parametros.opciones)
        error = None
    except Exception as e:  # una falla no tira toda la corrida
        r, error = {}, str(e)
    llm_s = time.perf_counter() - t

    msg = campo(r, "message")
    texto = (campo(msg, "content") or "").strip()
    pensamiento = (campo(msg, "thinking") or "").strip()
    eval_s = (campo(r, "eval_duration") or 0) / NS
    prompt_s = (campo(r, "prompt_eval_duration") or 0) / NS
    prompt_tok = campo(r, "prompt_eval_count") or 0
    resp_tok = campo(r, "eval_count") or 0
    fuente = contexto_txt + "\n" + " ".join(t for _, t in q.get("historial", [])) + "\n" + q["pregunta"]
    revision = cal.revisar(q, texto, fuente, campo(r, "done_reason"), pensamiento, umbrales)
    if error:
        revision.update(ok=0 if q.get("debe") else None, veraz=0, formato=0)
    return dict(
        llm_s=llm_s,
        total_s=r_rag["rag_ms"] / 1000 + llm_s,
        carga_s=(campo(r, "load_duration") or 0) / NS,
        prompt_tok=prompt_tok, prompt_s=prompt_s,
        prompt_tok_s=prompt_tok / prompt_s if prompt_s else 0,
        resp_tok=resp_tok, tok_s=resp_tok / eval_s if eval_s else 0,
        done_reason=campo(r, "done_reason"),
        respuesta=texto, pensamiento=pensamiento[:500], error=error,
        **revision,
    )


def descargar(nombre: str):
    try:
        llm.cliente.generate(model=nombre, prompt="", keep_alive=0)
    except Exception:
        pass


# ==========================================
# INFO DEL ENTORNO
# ==========================================
def _cmd(*args) -> str | None:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=10).stdout.strip() or None
    except Exception:
        return None


def info_entorno() -> dict:
    import httpx
    host = os.getenv("OLLAMA_HOST") or "http://localhost:11434"
    if "://" not in host:
        host = "http://" + host
    try:
        version = httpx.get(host.rstrip("/") + "/api/version", timeout=5).json().get("version")
    except Exception:
        version = None
    raiz = str(rag.PROJECT_ROOT)
    return dict(
        fecha=datetime.now().isoformat(timespec="seconds"),
        host=platform.node(), python=platform.python_version(),
        ollama_host=host, ollama_version=version,
        gpu=_cmd("nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"),
        commit=_cmd("git", "-C", raiz, "rev-parse", "--short", "HEAD"),
        rama=_cmd("git", "-C", raiz, "rev-parse", "--abbrev-ref", "HEAD"),
        cambios_sin_commit=bool(_cmd("git", "-C", raiz, "status", "--porcelain", "--untracked-files=no")),
    )


def info_modelo(nombre: str) -> dict:
    try:
        s = llm.cliente.show(nombre)
    except Exception as e:
        return dict(error=str(e))
    d = campo(s, "details")
    mi = campo(s, "modelinfo") or {}
    ctx = next((v for k, v in (mi.items() if isinstance(mi, dict) else []) if k.endswith(".context_length")), None)
    return dict(familia=campo(d, "family"), parametros=campo(d, "parameter_size"),
                cuantizacion=campo(d, "quantization_level"), formato=campo(d, "format"),
                contexto_max=ctx, capacidades=list(campo(s, "capabilities") or []))


def memoria_cargada(nombre: str) -> dict:
    """Cuánto ocupa el modelo y cuánto quedó en GPU (si no cabe, parte va a CPU y es lento)."""
    try:
        for m in campo(llm.cliente.ps(), "models") or []:
            if (campo(m, "model") or campo(m, "name")) == nombre:
                total, vram = campo(m, "size") or 0, campo(m, "size_vram") or 0
                return dict(memoria_gb=round(total / 1e9, 2), vram_gb=round(vram / 1e9, 2),
                            en_gpu=round(100 * vram / total) if total else None)
    except Exception:
        pass
    return {}


# ==========================================
# MAIN
# ==========================================
def plan(combos, preguntas, rep, matriz, solo_rag):
    indices = sorted({c.clave_indice for c in combos})
    llamadas = 0 if solo_rag else len(combos) * len(preguntas) * rep
    seg = matriz.general.get("segundos_por_llamada", 3)
    print(f"Matriz: {matriz.archivo} · modo {matriz.general.get('modo', 'completo')}")
    print(f"Preguntas: {len(preguntas)} · repeticiones: {rep}")
    for eje in ("modelos", "prompts", "parametros", "conocimiento", "embeddings"):
        print(f"  {eje:13} {', '.join(getattr(x, 'etiqueta', None) or x.nombre for x in getattr(matriz, eje))}")
    print(f"Índices (conocimiento × vectorización): {len(indices)}")
    print(f"Combinaciones con LLM: {0 if solo_rag else len(combos)} → {llamadas} respuestas "
          f"≈ {llamadas * seg / 60:.0f} min (a ~{seg} s por respuesta, más carga de modelos)")


def main():
    ap = argparse.ArgumentParser(description="Benchmark del chatbot Biaani")
    ap.add_argument("--matriz", default=str(BENCH_DIR / "matriz.toml"))
    ap.add_argument("--llm", nargs="+", help="solo estos modelos de chat (reemplaza [[modelos]])")
    ap.add_argument("--rep", type=int, help="repeticiones (reemplaza general.repeticiones)")
    ap.add_argument("--tipo", nargs="*", help="solo preguntas de estos tipos")
    ap.add_argument("--solo-rag", action="store_true", help="solo medir la búsqueda, sin LLM")
    ap.add_argument("--rapido", action="store_true", help="1 repetición y modo por_factor")
    ap.add_argument("--plan", action="store_true", help="mostrar qué correría y salir")
    ap.add_argument("--sin-verificar", action="store_true", help="no probar thinking antes")
    args = ap.parse_args()

    m = cargar(args.matriz, rag.PROJECT_ROOT, llm.SYSTEM_PROMPT)
    if args.llm:
        previos = {x.nombre: x for x in m.modelos}
        m.modelos = [previos.get(n) or Modelo(nombre=n) for n in args.llm]
    if args.rapido:
        m.general["modo"] = "por_factor"
        m.general["repeticiones"] = 1
    rep = args.rep or m.general.get("repeticiones", 1)
    tipos = args.tipo if args.tipo is not None else m.general.get("tipos") or []
    preguntas = [q for q in PREGUNTAS if not tipos or q["tipo"] in tipos]
    if not preguntas:
        sys.exit(f"No hay preguntas de los tipos {tipos}.")
    combos = m.combinaciones()

    plan(combos, preguntas, rep, m, args.solo_rag)
    if args.plan:
        return

    sello = datetime.now().strftime("%Y-%m-%d_%H%M")
    salida = RESULTADOS / sello
    salida.mkdir(parents=True, exist_ok=True)
    datos = dict(entorno=info_entorno(), matriz=m, preguntas=preguntas, repeticiones=rep,
                 modelos={}, thinking={}, indices={}, combinaciones=[], respuestas=[], rag=[])
    print(f"\nOllama {datos['entorno']['ollama_version'] or '?'} en {datos['entorno']['ollama_host']} · "
          f"GPU: {datos['entorno']['gpu'] or 'no detectada'}")

    # ---------- 1. Modelos: info y prueba de thinking ----------
    if not args.solo_rag:
        for mod in {x.nombre: x for x in m.modelos}.values():
            datos["modelos"][mod.nombre] = info_modelo(mod.nombre)
            if "error" in datos["modelos"][mod.nombre]:
                sys.exit(f"No encuentro el modelo {mod.nombre} en Ollama: ¿ollama pull {mod.nombre}?")
            if m.general.get("verificar_thinking", True) and not args.sin_verificar:
                print(f"Verificando thinking de {mod.nombre}…", end=" ", flush=True)
                v = verificar(mod.nombre)
                datos["thinking"][mod.nombre] = v
                print("OK (think=False lo apaga)" if v["ok_api"] else
                      f"⚠ think=False NO lo apaga; recomendado: {v['recomendado'] or 'ninguno'}")
                descargar(mod.nombre)

    # ---------- 2. Recorrer índices y combinaciones ----------
    indices: dict = {}
    emb_cargado = None
    t_inicio = time.perf_counter()
    try:
        for i, combo in enumerate(combos):
            clave = combo.clave_indice
            if clave not in indices:
                if emb_cargado and emb_cargado != combo.embedding.modelo:
                    descargar(emb_cargado)  # libera VRAM para el siguiente modelo de embeddings
                emb_cargado = combo.embedding.modelo
                print(f"\n=== Conocimiento '{clave[0]}' · vectorización '{clave[1]}' ({combo.embedding.modelo}, "
                      f"{combo.embedding.particion}, k={combo.embedding.k})")
                ind = Indice(combo.conocimiento, combo.embedding, llm.cliente)
                ind.preparar()
                rag_res = {q["id"]: [evaluar_rag(ind, q) for _ in range(rep)] for q in preguntas}
                rag_m = cal.metricas_rag([v[0] for v in rag_res.values()])
                indices[clave] = (ind, rag_res)
                datos["indices"][f"{clave[0]} · {clave[1]}"] = ind.info | dict(
                    embedding=vars(combo.embedding), metricas=rag_m)
                for v in rag_res.values():
                    datos["rag"].append({k: x for k, x in v[0].items() if k != "contexto"}
                                        | dict(conocimiento=clave[0], vectorizacion=clave[1]))
                print(f"   {ind.info['fragmentos']} fragmentos · hit@1={_pct(rag_m['hit1'])} "
                      f"hit@k={_pct(rag_m['hitk'])} MRR={_f(rag_m['mrr'])} búsqueda p50={_f(rag_m['rag_ms_p50'], 0)} ms"
                      + (f" · no encontró: {', '.join(rag_m['no_encontro'])}" if rag_m["no_encontro"] else ""))
                if args.solo_rag:
                    datos["combinaciones"].append(dict(
                        id=f"RAG · {clave[0]} · {clave[1]}", modelo="-", prompt="-", parametros="-",
                        conocimiento=clave[0], vectorizacion=clave[1], rag=rag_m, llm=None,
                        calificacion=cal.calificar(rag_m, None, m.pesos, m.umbrales)))
                    continue
            if args.solo_rag:
                continue

            ind, rag_res = indices[clave]
            # Cambió de modelo: descargar el anterior y calentar el nuevo (mide la carga)
            previo = combos[i - 1].modelo.nombre if i else None
            carga = {}
            if previo != combo.modelo.nombre:
                if previo:
                    descargar(previo)
                t = time.perf_counter()
                responder(combo, preguntas[0], rag_res[preguntas[0]["id"]][0], m.umbrales)
                carga = dict(carga_s=round(time.perf_counter() - t, 2)) | memoria_cargada(combo.modelo.nombre)
                datos["modelos"][combo.modelo.nombre].update(carga)
            print(f"   → [{i + 1}/{len(combos)}] {combo.id}", end="", flush=True)

            filas = []
            for q in preguntas:
                for r_i in range(rep):
                    r_rag = rag_res[q["id"]][r_i]
                    r = responder(combo, q, r_rag, m.umbrales)
                    filas.append(dict(
                        combinacion=combo.id, modelo=combo.modelo.etiqueta, prompt=combo.prompt.nombre,
                        parametros=combo.parametros.nombre, conocimiento=clave[0], vectorizacion=clave[1],
                        id=q["id"], tipo=q["tipo"], rep=r_i, pregunta=q["pregunta"],
                        rango=r_rag["rango"], dist_top=r_rag["dist_top"], encontrados=r_rag["encontrados"],
                        rag_ms=round(r_rag["rag_ms"], 1)) | r)
                print(".", end="", flush=True)
            rag_m = datos["indices"][f"{clave[0]} · {clave[1]}"]["metricas"]
            llm_m = cal.metricas_llm(filas)
            nota = cal.calificar(rag_m, llm_m, m.pesos, m.umbrales)
            datos["respuestas"] += filas
            datos["combinaciones"].append(dict(
                id=combo.id, modelo=combo.modelo.etiqueta, prompt=combo.prompt.nombre,
                parametros=combo.parametros.nombre, conocimiento=clave[0], vectorizacion=clave[1],
                rag=rag_m, llm=llm_m, calificacion=nota))
            print(f"\n     total={_f(nota['total'], 0)}/100 · correctas={_pct(llm_m['correctas'])} "
                  f"veraces={_pct(llm_m['veraces'])} · p50={_f(llm_m['total_p50'], 2)} s "
                  f"· {_f(llm_m['tok_s'], 0)} tok/s · {_f(llm_m['resp_tok'], 0)} tok/resp"
                  + (f" · fallaron {len(llm_m['fallaron'])}: {', '.join(llm_m['fallaron'][:6])}"
                     + ("…" if len(llm_m["fallaron"]) > 6 else "") if llm_m["fallaron"] else ""))
    except KeyboardInterrupt:
        print("\nInterrumpido: guardo lo que alcanzó a correr.")
    finally:
        if not args.solo_rag and combos:
            descargar(combos[-1].modelo.nombre)

    datos["duracion_min"] = round((time.perf_counter() - t_inicio) / 60, 1)
    rutas = reporte.guardar(datos, salida)
    print("\n" + reporte.tabla_ranking(datos))
    print("\nArchivos:\n  " + "\n  ".join(str(r) for r in rutas))


def _f(v, d=2):
    return "-" if v is None else f"{v:.{d}f}"


def _pct(v):
    return "-" if v is None else f"{v:.0%}"


if __name__ == "__main__":
    main()
