"""Escribe el reporte del benchmark: reporte.md, resumen.csv, respuestas.csv y datos.json."""
import csv
import dataclasses
import json
from pathlib import Path

ASPECTOS = ["exactitud", "veracidad", "recuperacion", "velocidad", "formato", "concision", "consistencia"]
NOMBRES = dict(exactitud="Exactitud", veracidad="Veracidad", recuperacion="Recuperación",
               velocidad="Velocidad", formato="Formato", concision="Concisión", consistencia="Consistencia")
EXPLICA = dict(
    exactitud="% de respuestas que traen el dato esperado (`debe` en bench/preguntas.py).",
    veracidad="% de respuestas sin frases prohibidas (`no_debe`) y sin números (precios, horas, cantidades) "
              "que no aparezcan en los fragmentos, el historial o la pregunta.",
    recuperacion="40% hit@k + 40% MRR + 20% sin ruido (en saludos y fuera de tema no debería pasar ningún fragmento).",
    velocidad="Tiempo total (búsqueda + LLM): 70% el p50 y 30% el p90, escalados con los umbrales.",
    formato="Promedio de 5 revisiones por respuesta: sin markdown, sin mencionar \"el contexto\"/IA, "
            "sin <think>, no cortada por num_predict y no más larga que max_caracteres.",
    concision="Tokens promedio por respuesta, escalados con los umbrales (menos = más rápido y mejor para chat).",
    consistencia="% de preguntas que salen igual de bien/mal en todas las repeticiones (requiere repeticiones ≥ 2).",
)


def _ordenadas(datos):
    return sorted(datos["combinaciones"], key=lambda c: -(c["calificacion"].get("total") or -1))


def _f(v, d=1, pct=False):
    if v is None or (isinstance(v, float) and v != v):
        return "-"
    return f"{v:.0%}" if pct else f"{v:.{d}f}"


def _serializable(o):
    if dataclasses.is_dataclass(o):
        return dataclasses.asdict(o)
    if isinstance(o, Path):
        return str(o)
    if isinstance(o, set):
        return sorted(o)
    return str(o)


def tabla_ranking(datos) -> str:
    cab = "| # | Modelo | Prompt | Parámetros | Conocimiento | Vectorización | " + \
          " | ".join(NOMBRES[a] for a in ASPECTOS) + " | **Total** |"
    lineas = [cab, "|" + "---|" * (7 + len(ASPECTOS))]
    for i, c in enumerate(_ordenadas(datos), 1):
        s = c["calificacion"]
        lineas.append(f"| {i} | {c['modelo']} | {c['prompt']} | {c['parametros']} | {c['conocimiento']} | "
                      f"{c['vectorizacion']} | " + " | ".join(_f(s.get(a), 0) for a in ASPECTOS)
                      + f" | **{_f(s.get('total'), 1)}** |")
    return "\n".join(lineas)


def _tabla_metricas(datos) -> list[str]:
    out = ["| # | Combinación | Correctas | Veraces | hit@1 | hit@k | MRR | Búsqueda ms | Total p50 s | "
           "Total p90 s | Prompt tok | Leer prompt s | Gen. tok/s | Tok/resp | Chars/resp | Cortadas | "
           "Markdown | Think |",
           "|" + "---|" * 18]
    for i, c in enumerate(_ordenadas(datos), 1):
        r, l = c["rag"], c["llm"] or {}
        out.append(
            f"| {i} | {c['id']} | {_f(l.get('correctas'), pct=True)} | {_f(l.get('veraces'), pct=True)} | "
            f"{_f(r['hit1'], pct=True)} | {_f(r['hitk'], pct=True)} | {_f(r['mrr'], 2)} | {_f(r['rag_ms_p50'], 0)} | "
            f"{_f(l.get('total_p50'), 2)} | {_f(l.get('total_p90'), 2)} | {_f(l.get('prompt_tok'), 0)} | "
            f"{_f(l.get('prompt_s_p50'), 2)} | {_f(l.get('tok_s'), 0)} | {_f(l.get('resp_tok'), 0)} | "
            f"{_f(l.get('resp_chars'), 0)} | {l.get('cortadas', '-')} | {l.get('con_markdown', '-')} | "
            f"{l.get('con_think', '-')} |")
    return out


def _mejores(datos) -> list[str]:
    combos = [c for c in datos["combinaciones"] if c["calificacion"].get("total") is not None]
    if not combos:
        return ["(No hay combinaciones terminadas.)"]
    mejor = _ordenadas(datos)[0]
    out = [f"**Mejor en total: {mejor['id']} → {_f(mejor['calificacion']['total'])}/100**", ""]
    for a in ASPECTOS:
        con = [c for c in combos if c["calificacion"].get(a) is not None]
        if con:
            b = max(con, key=lambda c: c["calificacion"][a])
            out.append(f"- {NOMBRES[a]}: {b['id']} ({_f(b['calificacion'][a], 0)})")
    return out


def _por_tipo(datos) -> list[str]:
    tipos = list(dict.fromkeys(q["tipo"] for q in datos["preguntas"]))
    combos = _ordenadas(datos)[:8]
    if not datos["respuestas"] or not combos:
        return []
    out = ["| Combinación | " + " | ".join(tipos) + " |", "|" + "---|" * (len(tipos) + 1)]
    for c in combos:
        celdas = []
        for t in tipos:
            oks = [r["ok"] for r in datos["respuestas"] if r["combinacion"] == c["id"] and r["tipo"] == t
                   and r["ok"] is not None]
            celdas.append(_f(sum(oks) / len(oks), pct=True) if oks else "-")
        out.append(f"| {c['id']} | " + " | ".join(celdas) + " |")
    return out


def _fallos(datos, combo) -> list[str]:
    preg = {q["id"]: q for q in datos["preguntas"]}
    out = []
    for r in datos["respuestas"]:
        if r["combinacion"] != combo["id"] or r["rep"] != 0:
            continue
        motivos = []
        if r["ok"] == 0:
            motivos.append(f"falta uno de {preg[r['id']].get('debe')}")
        if r["prohibidas"]:
            motivos.append(f"dice {r['prohibidas']}")
        if r["numeros_sin_respaldo"]:
            motivos.append(f"números que no están en los .md: {r['numeros_sin_respaldo']}")
        for k, txt in (("cortada", "cortada"), ("markdown", "markdown"), ("meta", "menciona contexto/IA"),
                       ("think", "<think>"), ("larga", "muy larga")):
            if r.get(k):
                motivos.append(txt)
        if r.get("error"):
            motivos.append(f"error: {r['error']}")
        if motivos:
            resp = r["respuesta"].replace("\n", " ⏎ ").replace("|", "/")
            out.append(f"| {r['id']} | {r['pregunta']} | {'; '.join(motivos)} | {resp[:300]} |")
    if not out:
        return ["Sin fallos en la primera repetición."]
    return ["| Pregunta | Texto | Problema | Respuesta |", "|---|---|---|---|", *out]


def _thinking(datos) -> list[str]:
    if not datos["thinking"]:
        return ["(No se verificó.)"]
    out = ["| Modelo | think=False (API) | API + /no_think | /no_think (texto) | Sin nada | Recomendado |",
           "|---|---|---|---|---|---|"]
    for mod, v in datos["thinking"].items():
        celdas = []
        for modo in ("api", "api+texto", "texto", "ninguno"):
            r = v["modos"].get(modo, {})
            if "error" in r:
                celdas.append("error")
            elif r:
                celdas.append(("✅ no piensa" if r["ok"] else "⚠ piensa") + f" ({r['tokens']} tok, {r['segundos']} s)")
            else:
                celdas.append("-")
        out.append(f"| {mod} | " + " | ".join(celdas) + f" | {v['recomendado'] or '⚠ ninguno'} |")
    return out


def _md(datos) -> str:
    e, m = datos["entorno"], datos["matriz"]
    L = [f"# Benchmark del chatbot · {e['fecha']}", "",
         f"Servidor `{e['host']}` · GPU: {e['gpu'] or 'no detectada'} · Ollama {e['ollama_version'] or '?'} · "
         f"Python {e['python']} · repo `{e['rama']}@{e['commit']}`"
         + (" (con cambios sin commit)" if e["cambios_sin_commit"] else ""),
         f"Matriz `{m.archivo}` (modo {m.general.get('modo', 'completo')}) · {len(datos['preguntas'])} preguntas × "
         f"{datos['repeticiones']} repeticiones · {len(datos['combinaciones'])} combinaciones · "
         f"{datos.get('duracion_min', '?')} min", "",
         "## Resultado", "", *_mejores(datos), "",
         "## Calificaciones (0-100)", "", tabla_ranking(datos), "",
         "Pesos: " + ", ".join(f"{NOMBRES[a]} {m.pesos.get(a, 0)}" for a in ASPECTOS)
         + ". Cómo se calcula cada una: al final.", "",
         "## Métricas de salida", "", *_tabla_metricas(datos), "",
         "- *Leer prompt s*: lo que tarda el modelo en procesar reglas + fragmentos + historial (crece con el contexto).",
         "- *Gen. tok/s*: velocidad de generación. Tiempo ≈ leer prompt + tok/resp ÷ tok/s.",
         "- *Cortadas*: respuestas que llegaron al límite `num_predict`.", "",
         "## Thinking", "", *_thinking(datos), "",
         "## Modelos", "",
         "| Modelo | Familia | Tamaño | Cuantización | Contexto máx. | Memoria GB | % en GPU | Carga s |",
         "|---|---|---|---|---|---|---|---|"]
    for n, i in datos["modelos"].items():
        L.append(f"| {n} | {i.get('familia') or '-'} | {i.get('parametros') or '-'} | {i.get('cuantizacion') or '-'} | "
                 f"{i.get('contexto_max') or '-'} | {i.get('memoria_gb', '-')} | {i.get('en_gpu', '-')} | "
                 f"{i.get('carga_s', '-')} |")
    L += ["", "Si *% en GPU* es menor a 100, el modelo no cabe en la VRAM y parte corre en CPU (mucho más lento).", "",
          "## Configuración probada", "", "### Prompts del sistema", "",
          "| Nombre | Archivo | Caracteres | Huella |", "|---|---|---|---|"]
    for p in m.prompts:
        L.append(f"| {p.nombre} | `{'app/llm.py' if p.archivo == '-' else p.archivo}` | {len(p.texto)} | `{p.huella}` |")
    L += ["", "### Parámetros de generación", "", "| Nombre | Opciones de Ollama |", "|---|---|"]
    for p in m.parametros:
        L.append(f"| {p.nombre} | `{json.dumps(p.opciones, ensure_ascii=False)}` |")
    L += ["", "### Modelos de chat", "", "| Etiqueta | Modelo | think | Sufijo del sistema |", "|---|---|---|---|"]
    for x in m.modelos:
        L.append(f"| {x.etiqueta} | {x.nombre} | {x.think} | `{x.sufijo_sistema or '-'}` |")
    L += ["", "### Conocimiento y vectorización", "",
          "| Índice | Carpeta | Commit | Archivos | Fragmentos | Chars totales | Chars/fragmento | Embeddings | "
          "Partición | Dimensiones | k | max_dist | Prefijo pregunta | CPU |",
          "|" + "---|" * 14]
    for n, i in datos["indices"].items():
        emb = i["embedding"]
        pref = "instrucción de app/rag.py" if emb["prefijo_pregunta"] == "app" else (emb["prefijo_pregunta"] or "-")
        L.append(f"| {n} | `{i['carpeta']}` | {i.get('commit') or '-'} | {len(i['archivos'])} | {i['fragmentos']} | "
                 f"{i['caracteres']} | {i['chars_por_fragmento']} | {emb['modelo']} | {emb['particion']} | "
                 f"{i.get('dimensiones') or '-'} | {emb['k']} | {emb['max_dist']} | {pref} | {'sí' if emb['cpu'] else 'no'} |")
    tipo = _por_tipo(datos)
    if tipo:
        L += ["", "## Exactitud por tipo de pregunta (8 mejores)", "", *tipo]
    if datos["respuestas"]:
        mejor = _ordenadas(datos)[0]
        L += ["", f"## Fallos de la mejor combinación ({mejor['id']})", "", *_fallos(datos, mejor)]
    L += ["", "## Cómo se calcula", "",
          "Cada aspecto va de 0 a 100. El **total** es el promedio ponderado con los pesos de `[pesos]` en la matriz; "
          "si un aspecto no se pudo medir, su peso se reparte entre los demás.", "",
          "| Aspecto | Peso | Qué mide |", "|---|---|---|"]
    for a in ASPECTOS:
        L.append(f"| {NOMBRES[a]} | {m.pesos.get(a, 0)} | {EXPLICA[a]} |")
    u = m.umbrales
    L += ["", f"Umbrales (vale 100 → vale 0): latencia p50 {u['latencia_p50_s']} s, p90 {u['latencia_p90_s']} s, "
              f"tokens por respuesta {u['tokens_respuesta']}, máximo {u['max_caracteres']} caracteres.", "",
          "## Anexo: texto de los prompts", ""]
    for p in m.prompts:
        L += [f"### {p.nombre}", "", "```text", p.texto, "```", ""]
    return "\n".join(L) + "\n"


def _csv(ruta: Path, filas: list[dict]):
    if not filas:
        return
    campos = list(dict.fromkeys(k for f in filas for k in f))
    with ruta.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=campos)
        w.writeheader()
        for f in filas:
            w.writerow({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else
                            round(v, 3) if isinstance(v, float) else v) for k, v in f.items()})


def guardar(datos: dict, salida: Path) -> list[Path]:
    rutas = [salida / "reporte.md", salida / "resumen.csv", salida / "respuestas.csv", salida / "datos.json"]
    rutas[0].write_text(_md(datos), encoding="utf-8")
    resumen = []
    for i, c in enumerate(_ordenadas(datos), 1):
        fila = dict(lugar=i, combinacion=c["id"], modelo=c["modelo"], prompt=c["prompt"],
                    parametros=c["parametros"], conocimiento=c["conocimiento"], vectorizacion=c["vectorizacion"])
        fila |= {f"cal_{a}": c["calificacion"].get(a) for a in ASPECTOS + ["total"]}
        fila |= {k: v for k, v in c["rag"].items() if not isinstance(v, list)}
        fila |= {k: v for k, v in (c["llm"] or {}).items() if not isinstance(v, list)}
        resumen.append(fila)
    _csv(rutas[1], resumen)
    _csv(rutas[2], datos["respuestas"] or datos["rag"])
    rutas[3].write_text(json.dumps(datos, ensure_ascii=False, indent=1, default=_serializable), encoding="utf-8")
    return rutas
