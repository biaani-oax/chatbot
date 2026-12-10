"""
Revisiones de cada respuesta y calificaciones 0-100 por aspecto.

Todo es automático y determinista (sin otro LLM de juez), para que dos corridas
con los mismos datos den la misma calificación. Ver bench/README.md.
"""
import re
import statistics as st
import unicodedata

META = ("informacion_oficial", "informacion oficial", "el contexto", "los documentos",
        "modelo de lenguaje", "como ia", "como una ia", "soy una ia")
RE_MARKDOWN = re.compile(r"\*\*|__|^\s*#{1,6}\s|^\s*\|.*\|\s*$|```", re.MULTILINE)
RE_NUMERO = re.compile(r"\$?\s?\d[\d,.:]*")


def norm(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def percentil(lista, q):
    lista = sorted(x for x in lista if x is not None)
    if not lista:
        return None
    return lista[min(len(lista) - 1, int(round(q * (len(lista) - 1))))]


def media(lista):
    lista = [x for x in lista if x is not None]
    return st.mean(lista) if lista else None


def escala(valor, bueno, malo):
    """valor → 0-100: 'bueno' o mejor vale 100, 'malo' o peor vale 0, lineal en medio."""
    if valor is None:
        return None
    if bueno == malo:
        return 100.0 if valor <= bueno else 0.0
    x = (malo - valor) / (malo - bueno)
    return round(100 * max(0.0, min(1.0, x)), 1)


def _numeros(texto: str) -> set[str]:
    """Números 'de dato' (precios, horas, cantidades). Ignora 0-10 sueltos (listas, '2 hijos')."""
    out = set()
    for m in RE_NUMERO.findall(texto):
        n = m.replace("$", "").replace(" ", "").rstrip(".,:")
        n = n.replace(",", "")
        n = n[:-3] if n.endswith((".00", ":00")) else n  # 1,200.00 = 1200 · 11:00 = 11
        if not n:
            continue
        if not m.startswith("$") and ":" not in n and n.replace(".", "").isdigit() and float(n) <= 10:
            continue
        out.add(n)
    return out


def revisar(q: dict, texto: str, fuente: str, done_reason: str | None, pensamiento: str, umbrales: dict) -> dict:
    """Revisiones de UNA respuesta. 'fuente' = fragmentos + historial + pregunta."""
    tn = norm(texto)
    debe = [norm(x) for x in q.get("debe", [])]
    no_debe = [norm(x) for x in q.get("no_debe", [])]
    numeros_fuente = _numeros(fuente)
    sin_respaldo = sorted(n for n in _numeros(texto) if n not in numeros_fuente)
    prohibidas = [x for x in no_debe if x in tn]
    cortada = done_reason == "length"
    markdown = bool(RE_MARKDOWN.search(texto))
    meta = any(m in tn for m in META)
    think = bool(pensamiento) or "<think>" in texto
    larga = len(texto) > umbrales["max_caracteres"]
    return dict(
        ok=int(any(x in tn for x in debe)) if debe else None,
        prohibidas=prohibidas,
        numeros_sin_respaldo=sin_respaldo,
        veraz=int(not prohibidas and not sin_respaldo),
        cortada=int(cortada), markdown=int(markdown), meta=int(meta), think=int(think), larga=int(larga),
        formato=1 - (cortada + markdown + meta + think + larga) / 5,
    )


def metricas_rag(resultados: list[dict]) -> dict:
    """resultados: una entrada por pregunta (primera repetición)."""
    con_esp = [r for r in resultados if r["hitk"] is not None]
    sin_esp = [r for r in resultados if r["hitk"] is None]
    return dict(
        hit1=media([r["hit1"] for r in con_esp]),
        hitk=media([r["hitk"] for r in con_esp]),
        mrr=media([r["rr"] for r in con_esp]),
        # En saludos / fuera de tema no debería pasar ningún fragmento el filtro max_dist
        ruido=media([int(r["usados"] > 0) for r in sin_esp]),
        rag_ms_p50=percentil([r["rag_ms"] for r in resultados], .5),
        ctx_chars=media([r["ctx_chars"] for r in resultados]),
        no_encontro=[r["id"] for r in con_esp if r["hitk"] == 0],
    )


def metricas_llm(filas: list[dict]) -> dict:
    """filas: una por respuesta (todas las preguntas y repeticiones de una combinación)."""
    por_pregunta: dict[str, list] = {}
    for f in filas:
        por_pregunta.setdefault(f["id"], []).append(f["ok"])
    con_rep = [v for v in por_pregunta.values() if len(v) > 1 and None not in v]
    return dict(
        correctas=media([f["ok"] for f in filas]),
        veraces=media([f["veraz"] for f in filas]),
        formato=media([f["formato"] for f in filas]),
        cortadas=sum(f["cortada"] for f in filas),
        con_markdown=sum(f["markdown"] for f in filas),
        con_think=sum(f["think"] for f in filas),
        consistencia=media([int(len(set(v)) == 1) for v in con_rep]) if con_rep else None,
        total_p50=percentil([f["total_s"] for f in filas], .5),
        total_p90=percentil([f["total_s"] for f in filas], .9),
        llm_p50=percentil([f["llm_s"] for f in filas], .5),
        prompt_tok=media([f["prompt_tok"] for f in filas]),
        prompt_s_p50=percentil([f["prompt_s"] for f in filas], .5),
        resp_tok=media([f["resp_tok"] for f in filas]),
        resp_chars=media([len(f["respuesta"]) for f in filas]),
        tok_s=media([f["tok_s"] or None for f in filas]),
        prompt_tok_s=media([f["prompt_tok_s"] or None for f in filas]),
        fallaron=sorted({f["id"] for f in filas if f["ok"] == 0}),
        inventos=sorted({f["id"] for f in filas if not f["veraz"]}),
    )


def calificar(rag_m: dict, llm_m: dict | None, pesos: dict, umbrales: dict) -> dict:
    """Calificaciones 0-100 por aspecto + total ponderado."""
    def pct(x):
        return None if x is None else round(100 * x, 1)

    rec = None
    if rag_m.get("hitk") is not None:
        partes = [(rag_m["hitk"], .4), (rag_m["mrr"], .4)]
        if rag_m.get("ruido") is not None:
            partes.append((1 - rag_m["ruido"], .2))
        rec = round(100 * sum(v * w for v, w in partes) / sum(w for _, w in partes), 1)

    s = dict(recuperacion=rec)
    if llm_m:
        b50, m50 = umbrales["latencia_p50_s"]
        b90, m90 = umbrales["latencia_p90_s"]
        v50, v90 = escala(llm_m["total_p50"], b50, m50), escala(llm_m["total_p90"], b90, m90)
        bt, mt = umbrales["tokens_respuesta"]
        s.update(
            exactitud=pct(llm_m["correctas"]),
            veracidad=pct(llm_m["veraces"]),
            velocidad=None if v50 is None else round(.7 * v50 + .3 * (v90 if v90 is not None else v50), 1),
            formato=pct(llm_m["formato"]),
            concision=escala(llm_m["resp_tok"], bt, mt),
            consistencia=pct(llm_m["consistencia"]),
        )
    usados = {k: v for k, v in s.items() if v is not None and pesos.get(k, 0) > 0}
    total = (sum(v * pesos[k] for k, v in usados.items()) / sum(pesos[k] for k in usados)) if usados else None
    s["total"] = None if total is None else round(total, 1)
    s["pesos_usados"] = {k: pesos[k] for k in usados}
    return s
