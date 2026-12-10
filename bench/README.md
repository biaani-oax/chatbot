# Benchmark · rama `benchmark`

Prueba, con las **mismas 18 preguntas**, combinaciones de:

| Eje | En `bench/matriz.toml` | Ejemplos |
|---|---|---|
| Modelo de chat | `[[modelos]]` | `qwen2.5:3b-instruct`, `qwen3:4b` (con `think = false`, opcional `sufijo_sistema = " /no_think"`) |
| Prompt del sistema | `[[prompts]]` | `actual` (el de `app/llm.py`), `corto`, `ejemplos` (en `bench/prompts/`) |
| Parámetros de generación | `[[parametros]]` | `temperature`, `num_ctx`, `num_predict`, `top_p`, `seed`… cualquier opción de Ollama |
| Conocimiento (.md) | `[[conocimiento]]` | el submódulo actual, o una variante en `bench/variantes/ia/` |
| Vectorización | `[[embeddings]]` | modelo de embeddings, partición (`h3` por `###` o `h2` por `##`), `k`, `max_dist`, prefijos, CPU/GPU |

y genera un **reporte** con toda la configuración usada, las métricas de salida y una **calificación 0-100 por aspecto** más un **total ponderado**.

**No toca la app**: el bot puede seguir corriendo. Cada combinación de conocimiento × vectorización tiene su propio índice en `bench/.chroma/`; el `chroma_db/` del bot no se toca. Para medir tiempos finos, mejor detener el bot (`sudo systemctl stop biaani-bot`), porque comparten la GPU.

## Uso

```bash
cd /home/biaani/projects/chatbot && source .venv/bin/activate
ollama pull qwen3:4b                    # si no lo tienes

python -m app.verificar_modelo qwen3:4b qwen2.5:3b-instruct   # ¿se apaga el thinking? (segundos)
python -m bench.run --plan              # qué va a correr y cuánto tardaría, sin correr nada
python -m bench.run                     # la matriz completa (default: 8 combinaciones ≈ 15-25 min)
python -m bench.run --rapido            # 1 repetición y un eje a la vez (para probar rápido)
python -m bench.run --solo-rag          # solo la búsqueda (embeddings/partición/k), en segundos
python -m bench.run --llm qwen3:4b --tipo precio seguimiento --rep 1
python -m bench.run --matriz bench/mi_matriz.toml
```

Para correrlo de noche sin quedarte conectado: `nohup python -m bench.run > bench.log 2>&1 &` (o dentro de `tmux`). Ctrl+C a la mitad guarda lo que alcanzó a correr.

Resultados en `bench/resultados/<fecha>/`:

| Archivo | Qué tiene |
|---|---|
| `reporte.md` | El reporte: ganador, calificaciones, métricas, thinking, modelos (VRAM), configuración, fallos y el texto de los prompts |
| `resumen.csv` | Una fila por combinación con calificaciones y métricas (para Sheets/Excel) |
| `respuestas.csv` | Una fila por respuesta: pregunta, fragmentos encontrados, respuesta, tokens, tiempos y qué revisión falló |
| `datos.json` | Todo lo anterior junto (para mostrarlo después en el panel web) |

## Thinking (qwen3)

`qwen3:4b` es "híbrido": puede razonar en un bloque `<think>` antes de contestar, lo que multiplica tokens y tiempo. Antes de la corrida, el benchmark le hace una pregunta trivial a cada modelo de cuatro formas (en este orden) y lo anota en el reporte:

| Modo | Qué se manda |
|---|---|
| `api` | `think=False` en la llamada a Ollama (lo que ya usa `app/llm.py`) |
| `api+texto` | las dos juntas |
| `texto` | `/no_think` al final del prompt del sistema, sin el parámetro |
| `ninguno` | nada (para ver si el modelo piensa por default) |

Si `api` sale ✅, no hace falta nada más. La misma prueba está en `app/verificar_modelo.py` para correrla al arrancar el bot o al cambiar de modelo (`verificar(modelo)` devuelve `ok_api` y el modo recomendado).

## Calificaciones

Cada aspecto va de 0 a 100. Todas las revisiones son automáticas y deterministas (no usa otro LLM como juez), así que los mismos datos dan la misma calificación.

| Aspecto | Peso default | Cómo se mide |
|---|---|---|
| **Exactitud** | 30 | % de respuestas con el dato esperado (`debe` en `bench/preguntas.py`) |
| **Veracidad** | 25 | % de respuestas sin frases prohibidas (`no_debe`) **y** sin números (precios, horas, cantidades) que no estén en los fragmentos, el historial o la pregunta |
| **Recuperación** | 15 | 40% hit@k + 40% MRR + 20% "sin ruido" (en un "hola" o una pregunta fuera de tema no debería pasar ningún fragmento) |
| **Velocidad** | 12 | tiempo total (búsqueda + LLM): 70% p50 y 30% p90. p50 ≤ 2 s vale 100, ≥ 10 s vale 0 |
| **Formato** | 8 | sin markdown, sin mencionar "el contexto"/IA, sin `<think>`, no cortada por `num_predict`, ≤ 500 caracteres |
| **Concisión** | 5 | tokens por respuesta: ≤ 60 vale 100, ≥ 250 vale 0 |
| **Consistencia** | 5 | % de preguntas que salen igual en todas las repeticiones (con `repeticiones ≥ 2`) |

**Total** = Σ (calificación × peso) ÷ Σ pesos. Si un aspecto no se puede medir (p. ej. consistencia con 1 repetición), su peso se reparte entre los demás.

Por qué esos pesos: para un bot que atiende clientes, dar el dato correcto y **no inventar** precios o fechas es lo que más daño hace si falla (55 de 100 entre los dos). La recuperación pesa menos porque ya se refleja en la exactitud. La velocidad importa, pero 3 s vs 5 s en WhatsApp se tolera mejor que un precio falso. Formato, concisión y consistencia son detalles que se notan pero no rompen nada. Cambia los pesos y umbrales en `[pesos]` y `[umbrales]` de la matriz; el reporte anota los que se usaron.

Limitaciones: la revisión es por texto, así que una respuesta correcta con otras palabras puede contar como falla (revísala en `respuestas.csv`), y un número "sin respaldo" puede ser una cuenta válida (p. ej. 2 × 350 = 700). Por eso el reporte lista los fallos con la respuesta completa.

## Métricas de salida (además de las calificaciones)

| Métrica | Qué mide |
|---|---|
| `hit@1` / `hit@k` / `MRR` | si el fragmento correcto salió 1º / entre los k / qué tan arriba |
| búsqueda ms | embedding de la pregunta + búsqueda en Chroma |
| total p50 / p90 | tiempo típico / del 10% más lento |
| prompt tok · leer prompt s | tamaño del prompt (reglas + fragmentos + historial) y cuánto tarda en procesarlo |
| gen. tok/s · tok/resp | velocidad de generación y largo de la respuesta. Tiempo ≈ leer prompt + tok/resp ÷ tok/s |
| cortadas · markdown · think | respuestas con esos problemas |
| memoria GB · % en GPU | si el modelo no cabe en los 4 GB de la A400, parte corre en CPU y todo se vuelve lento |

## Preguntas de prueba

En `bench/preguntas.py`: precios, horarios, taller del mes, productos, seguimiento ("¿y cuánto cuesta?"), memoria (nombre del usuario), datos que no existen, fuera de tema y saludo. Cada una dice qué fragmento debe encontrar el RAG (`esperados`), qué texto debe traer la respuesta (`debe`) y qué no (`no_debe`). Si cambian los `.md`, actualízalas; agrega las preguntas reales que te hagan los clientes.

## Variantes del conocimiento

`bench/variantes/<nombre>/` con los mismos `.md` reescritos (deben conservar los `###`). Agrégala como otro `[[conocimiento]]` en la matriz.

## Pendientes de esta rama
- [ ] `python -m app.verificar_modelo qwen3:4b qwen2.5:3b-instruct` y confirmar que `api` apaga el thinking
- [ ] `python -m bench.run --solo-rag` para ver la vectorización (h3 vs h2, k)
- [ ] Correr la matriz default (2 modelos × 2 prompts × 2 vectorizaciones) y guardar el reporte
- [ ] Probar `ejemplos.txt`, otros parámetros (`num_ctx` 4096, `num_predict` 200) y otro modelo de embeddings
- [ ] Decidir la configuración y dejarla en el `.env` / panel; anotar la decisión aquí
