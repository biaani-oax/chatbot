"""
Verifica que un modelo de Ollama NO esté "pensando" (thinking) antes de usarlo.

Los modelos qwen3 (y otros "híbridos") razonan en un bloque <think> antes de
responder. Eso multiplica los tokens y el tiempo. Hay dos formas de apagarlo:
  - api:   el parámetro think=False de Ollama (lo que usa app/llm.py)
  - texto: el interruptor "/no_think" al final del prompt del sistema (propio de qwen3)
  - api+texto: las dos juntas

Este módulo prueba cada forma con una pregunta trivial y dice si se coló
razonamiento. Lo usa el benchmark y se puede llamar al arrancar el bot o al
cambiar de modelo:

    python -m app.verificar_modelo qwen3:4b qwen2.5:3b-instruct
"""
import sys
import time

import ollama

PREGUNTA = "¿Cuánto es 17 por 3? Contesta solo con el número."
SISTEMA = "Eres un asistente breve. Responde en español."
# Una respuesta sin razonamiento a la pregunta de arriba cabe en muy pocos tokens.
MAX_TOKENS_SIN_THINK = 40

MODOS = {
    # nombre: (valor de think que se manda a Ollama, sufijo para el prompt del sistema)
    "api": (False, ""),
    "api+texto": (False, " /no_think"),
    "texto": (None, " /no_think"),
    "ninguno": (None, ""),
}


def campo(obj, nombre, default=None):
    """Lee un campo de una respuesta de Ollama (objeto o dict)."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(nombre, default)
    return getattr(obj, nombre, default)


def _cliente():
    from app.llm import cliente
    return cliente


def probar(modelo: str, modo: str = "api", cliente=None) -> dict:
    """Corre una pregunta trivial y devuelve si hubo razonamiento."""
    cliente = cliente or _cliente()
    think, sufijo = MODOS[modo]
    kwargs = dict(
        model=modelo,
        messages=[{"role": "system", "content": SISTEMA + sufijo},
                  {"role": "user", "content": PREGUNTA}],
        options={"temperature": 0, "num_predict": 400, "seed": 1},
        keep_alive="10m",
    )
    if think is not None:
        kwargs["think"] = think
    t = time.perf_counter()
    try:
        r = cliente.chat(**kwargs)
    except ollama.ResponseError as e:
        # Modelos sin soporte de thinking pueden rechazar el parámetro: no piensan.
        if think is not None and "think" in str(e).lower():
            kwargs.pop("think")
            r = cliente.chat(**kwargs)
        else:
            return dict(modelo=modelo, modo=modo, ok=False, error=str(e))
    segundos = time.perf_counter() - t
    msg = campo(r, "message")
    contenido = (campo(msg, "content") or "").strip()
    pensamiento = (campo(msg, "thinking") or "").strip()
    tokens = campo(r, "eval_count") or 0
    motivos = []
    if pensamiento:
        motivos.append(f"campo thinking con {len(pensamiento)} caracteres")
    if "<think>" in contenido or "</think>" in contenido:
        motivos.append("etiqueta <think> en la respuesta")
    if tokens > MAX_TOKENS_SIN_THINK:
        motivos.append(f"{tokens} tokens para una respuesta de 2 cifras")
    return dict(
        modelo=modelo, modo=modo, ok=not motivos, motivos=motivos,
        tokens=tokens, segundos=round(segundos, 2), respuesta=contenido[:120],
        correcta="51" in contenido,
    )


def verificar(modelo: str, modos=("api", "api+texto", "texto", "ninguno"), cliente=None) -> dict:
    """Prueba varios modos. 'recomendado' = el primer modo sin thinking."""
    resultados = {m: probar(modelo, m, cliente) for m in modos}
    recomendado = next((m for m, r in resultados.items() if r.get("ok")), None)
    return dict(modelo=modelo, modos=resultados, recomendado=recomendado,
                ok_api=resultados.get("api", {}).get("ok"))


if __name__ == "__main__":
    modelos = sys.argv[1:]
    if not modelos:
        from app.settings import defaults
        modelos = [defaults().modelo]
    for m in modelos:
        v = verificar(m)
        print(f"\n{m}")
        for modo, r in v["modos"].items():
            if "error" in r:
                print(f"  {modo:9} ERROR {r['error']}")
                continue
            estado = "OK, sin thinking" if r["ok"] else "PIENSA: " + "; ".join(r["motivos"])
            print(f"  {modo:9} {estado:45} {r['tokens']:4} tok  {r['segundos']:5.2f} s  → {r['respuesta']!r}")
        print(f"  Recomendado: {v['recomendado'] or 'ninguno apaga el thinking'}")
