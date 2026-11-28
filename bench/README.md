# Benchmark · rama `benchmark`

Compara, con las **mismas preguntas**, combinaciones de:

| Qué | Opción | Ejemplo |
|---|---|---|
| Modelo de chat | `--llm` | `qwen2.5:3b-instruct qwen3.5:2b` |
| Modelo de embeddings | `--embed` | `qwen3-embedding:0.6b qwen3-embedding:4b` |
| Versión del conocimiento | `--conocimiento nombre=carpeta` | `humano=~/biaani/base-conocimiento ia=bench/variantes/ia` |
| Prompt del sistema | `--prompt nombre=archivo` | `actual=- corto=bench/prompts/corto.txt` (`-` = el de `app/llm.py`) |
| Embeddings en CPU | `--embed-cpu` | para comparar contra GPU (default) |
| Fragmentos por pregunta | `--k` | `--k 2` |

**No toca la app**: importa `app/rag.py` y `app/llm.py` y cambia sus variables solo en memoria. Cada combinación usa su propio índice en `bench/.chroma/`; el `chroma_db/` del bot no se toca. Puedes correrlo con el servicio activo (comparten la GPU, así que los tiempos salen un poco peor; para medir fino: `sudo systemctl stop biaani-bot`).

## Uso

```bash
bot   # alias: cd + venv
python -m bench.run                                   # la configuración actual del .env
python -m bench.run --solo-rag --embed qwen3-embedding:0.6b qwen3-embedding:4b   # solo búsqueda, rápido
python -m bench.run --llm qwen2.5:3b-instruct qwen3.5:2b --rep 3
python -m bench.run --conocimiento humano=~/biaani/base-conocimiento   # md más nuevos sin actualizar el submódulo
python -m bench.run --tipo precio seguimiento memoria                   # solo algunos tipos de pregunta
```

Resultados en `bench/resultados/<fecha>.md` (resumen) y `.csv` (cada respuesta, ábrelo en Sheets/Excel para leerlas).

## Qué significa cada columna

| Columna | Qué mide | Bueno |
|---|---|---|
| `hit@1` / `hit@k` | % de preguntas donde el fragmento correcto salió 1º / entre los k | ≥ 90% en hit@k |
| `MRR` | qué tan arriba sale el correcto (1 = siempre primero) | cerca de 1 |
| `búsqueda ms` | tiempo de embedding de la pregunta + búsqueda en Chroma | GPU: < 50 ms |
| `correctas` | % de respuestas que contienen el dato esperado y ningún invento | lo más alto |
| `total p50 / p90` | tiempo total típico / del 10% más lento (búsqueda + LLM) | |
| `tok/s` | velocidad de generación del LLM | |

En el CSV además: `prompt_tok` y `prompt_s` (cuánto tarda en *leer* el prompt: crece con el contexto) y `resp_tok` (largo de la respuesta: más tokens = más tiempo).

## Hipótesis a comprobar (de dónde salen los 3–6 s)

1. **La mayor parte es el LLM generando**, no el RAG. Tiempo ≈ `prompt_s` (leer reglas + fragmentos + historial) + `resp_tok / tok_s`. Palancas: respuestas más cortas, menos contexto (`--k 2`), modelo más chico o más rápido.
2. **Embeddings en CPU vs GPU**: `--embed-cpu` vs default. Con 0.6B en GPU debería bajar a decenas de ms.
3. **Embeddings más grandes (4B/8B)**: más VRAM y más lentos en cada pregunta; con ~100 fragmentos la mejora suele ser chica. Mirar si sube `hit@k` lo suficiente para que valga. Ojo: la RTX A400 tiene **4 GB**; 4B de embeddings + un LLM de 3B probablemente no caben juntos y Ollama empezará a cargar y descargar (muy lento). `ollama ps` lo muestra.
4. **Modelos "thinking" (qwen3.x)**: se llaman con `think=False`; si aun así razonan, lo verás en `resp_tok` alto y respuestas lentas.
5. **Formato del conocimiento**: md humano vs md compacto para IA (`bench/variantes/`). Menos texto = `prompt_s` menor, pero puede bajar `hit@k`.

## Preguntas de prueba

En `bench/preguntas.py`: precios, horarios, taller del mes, productos, seguimiento ("¿y cuánto cuesta?"), memoria (nombre del usuario), datos que no existen, fuera de tema y saludo. Cada una dice qué fragmento debe encontrar y qué texto debe venir en la respuesta. Agrega las preguntas reales que te hagan los clientes.

## Variantes del conocimiento

`bench/variantes/<nombre>/` con los mismos `.md` reescritos (deben conservar los `###`, que es como se parten). Ejemplo: copiar `base-conocimiento/` a `bench/variantes/ia/` y compactar algunos archivos a mano para ver si mejora antes de automatizarlo (rama `formatos`).

## Pendientes de esta rama
- [ ] Correr la línea base: `python -m bench.run --rep 3` y guardar el resultado
- [ ] Embeddings: `--solo-rag --embed qwen3-embedding:0.6b qwen3-embedding:4b` y GPU vs `--embed-cpu`
- [ ] LLMs: instruct actual vs qwen3.5 (y el tamaño que quepa en 4 GB)
- [ ] Prompts: actual vs `bench/prompts/corto.txt`
- [ ] Una variante `ia/` de 1 o 2 archivos para ver si vale la pena la rama `formatos`
- [ ] Decidir la configuración y dejarla en el `.env`; anotar la decisión aquí
