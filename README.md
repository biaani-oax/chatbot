# Chatbot Biaani (WhatsApp + Telegram)

Asistente de la academia Biaani: contesta dudas de clientes por WhatsApp (Meta Cloud API) y Telegram con un LLM local (Ollama). Solo usa la información oficial de los `.md` del repo de conocimiento.

---

## 📍 Dónde estoy: rama `minirag`

| | |
|---|---|
| **Objetivo** | Que el bot conteste con la información de los `.md` (mini RAG con Chroma) y dejar de ver mensajes "fantasma" en el webhook. |
| **Estado** | Código listo. **Falta probarlo en el servidor** (RTX A400). |
| **Siguiente paso** | Correr las 10 preguntas de prueba y revisar si contesta bien sin inventar. |
| **Termina cuando** | Las 10 preguntas salen bien → Pull Request → merge a `main` → borrar la rama → actualizar la tabla de ramas. |

### Pendientes de esta rama
- [ ] `pip install -r requirements.txt` (ya incluye `chromadb`) y bajar `qwen3-embedding:0.6b`
- [ ] Arrancar y confirmar en consola: `RAG: reindexados 97 fragmentos`
- [ ] Probar la búsqueda sola: `python -m app.rag "¿cuánto cuesta la membresía?"`
- [ ] Calibrar `RAG_MAX_DIST`: con `python -m app.rag "pregunta"` ver la distancia de los fragmentos buenos vs. un "hola"
- [ ] 10 preguntas reales por WhatsApp/Telegram con `qwen2.5:3b-instruct` (incluir 2 de seguimiento, tipo "¿y cuánto cuesta?", y 2 fuera de tema)
- [x] ~~Borrar `company_knowledge` y `company_cache.py`~~ (hecho; en la base puedes correr `DROP TABLE company_knowledge;`)

### Qué cambió en esta rama
- **`app/rag.py`** (nuevo): parte cada `.md` por `###`, quita frontmatter y comentarios HTML, cambia `[COMPLETAR]` por "se confirma por WhatsApp" y guarda los fragmentos en Chroma. Por cada pregunta busca los 3 fragmentos más parecidos y solo esos van al LLM.
- **`conocimiento/`** (submódulo): el repo `biaani-oax/biaani` con los `.md` de la academia.
- **`app/api.py`**: la consola distingue **mensajes** de **estados** (`sent`, `delivered`, `read`), que eran los "fantasmas". Los mensajes de hace más de 10 min (los que Meta reintenta si el servidor estuvo apagado) se guardan pero no se contestan.
- **`app/conversation.py`**: usa `rag.buscar()` en lugar de la caché de Postgres.
- **`app/main.py`**: el chat de consola también usa el RAG (sirve para las 10 preguntas sin WhatsApp).
- **`app/llm.py`**: prompt del sistema reescrito como reglas numeradas (los modelos de 3B las siguen mejor), formato de chat sin markdown, qué hacer si falta un dato o la pregunta no es de Biaani. Los fragmentos van dentro de `<informacion_oficial>`. Un solo `ollama.Client` que lee `OLLAMA_HOST`; `keep_alive=30m` para que el modelo no se descargue entre mensajes. `num_ctx` 6144, `num_predict` 300.
- **`app/rag.py`**: la llave de cada fragmento es `archivo > título` (antes dos `### Precio` de distintos md se pisaban). Descarta fragmentos más lejanos que `RAG_MAX_DIST`. `python -m app.rag "pregunta"` muestra la distancia.
- **`app/conversation.py`**: busca en el RAG con la pregunta anterior + la actual, para que los seguimientos encuentren el tema.
- **Postgres**: se quitaron `company_knowledge`, `sql/seed.sql` y `app/services/company_cache.py`. Postgres queda solo para usuarios, conversaciones y mensajes.

---

## 🗺️ Ramas (pendientes del proyecto)

Una rama = una mejora. Cada rama actualiza la sección **"Dónde estoy"** de este README.

| Rama | Para qué | Estado |
|---|---|---|
| `minirag` | RAG con Chroma + webhook limpio | En pruebas |
| `benchmark` | `scripts/benchmark.py`: las 10 preguntas de prueba en un archivo, correrlas contra varios LLMs y prompts, y guardar respuestas + tiempos para comparar | Por iniciar (después del merge de `minirag`) |
| `resumen` | Llenar `conversations.summary` (hoy siempre está vacío): resumir cuando la charla pase de 10 mensajes | Idea |
| `handoff` | Que el bot avise a una persona cuando no sabe algo o el cliente quiere inscribirse | Idea |
| `telegram-fix` | Depurar Telegram (solo toca `app/telegram_bot.py`) | Por iniciar |

> Regla: **máximo 2 ramas abiertas a la vez.** Las ramas nuevas salen de `main` ya actualizado.

---

## ⚙️ Instalación (Windows)

```powershell
gh auth login
gh repo clone biaani-oax/whatsapp-chatbot -- --recurse-submodules
cd whatsapp-chatbot

py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install --upgrade pip
py -m pip install -r requirements.txt

ollama pull qwen2.5:3b-instruct
ollama pull qwen3-embedding:0.6b
```

Si ya lo tenías clonado sin el submódulo: `git submodule update --init`

## ⚙️ Instalación (Linux, servidor)

```bash
git clone --recurse-submodules https://github.com/biaani-oax/whatsapp-chatbot.git
cd whatsapp-chatbot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
ollama pull qwen2.5:3b-instruct
ollama pull qwen3-embedding:0.6b
uvicorn app.api:app --host 0.0.0.0 --port 8000
```

Traer una rama nueva al servidor:

```bash
git fetch origin
git checkout <rama>
git submodule update --init
pip install -r requirements.txt
```

### Archivo `.env` (en la raíz, nunca se sube)

```
META_VERIFY_TOKEN=elige_un_texto_secreto
META_ACCESS_TOKEN=token_generado_en_meta
WHATSAPP_PHONE_NUMBER_ID=id_del_numero_en_meta
TELEGRAM_TOKEN=token_de_botfather
DATABASE_URL=postgresql://usuario:clave@localhost:5432/biaani
OLLAMA_MODEL=qwen2.5:3b-instruct

# Opcionales (estos son los valores por defecto)
OLLAMA_HOST=http://localhost:11434
OLLAMA_KEEP_ALIVE=30m    # tiempo que el modelo se queda en VRAM sin mensajes
EMBED_MODEL=qwen3-embedding:0.6b
EMBED_NUM_GPU=0          # 0 = embeddings en CPU, deja la VRAM al LLM
RAG_TOP_K=3              # fragmentos que se mandan al LLM
RAG_MAX_DIST=1.0         # descarta fragmentos más lejanos (0 = idéntico); calibrar
MAX_EDAD_MENSAJE=600     # segundos; mensajes más viejos no se contestan
```

### Arrancar

1. ngrok (en una ventana de **cmd**, PowerShell falla). El authtoken va en tu `ngrok.yml`, **nunca en este README**:
   ```
   ngrok http 8000 --url https://flaky-stout-cheesy.ngrok-free.dev
   ```
2. Servidor:
   ```powershell
   uvicorn app.api:app --reload --host 0.0.0.0 --port 8000
   ```
3. Probar sin WhatsApp ni Postgres: `python -m app.main` (chat en consola, ya usa el RAG)

> Solo puede correr **un** servidor a la vez: Telegram no permite dos procesos con el mismo token y Meta manda el webhook a una sola URL.

---

## 📚 Actualizar la información de la academia

Los `.md` **se editan en su propio repo** (`biaani-oax/biaani`), nunca dentro de `conocimiento/`.

```powershell
# 1. Editar y hacer push en el repo biaani
# 2. Aquí, traer la versión nueva:
git submodule update --remote conocimiento
git add conocimiento
git commit -m "Actualiza conocimiento"
git push
# 3. En el servidor:
git pull
git submodule update --init
# 4. Reiniciar uvicorn: si los md cambiaron, se reindexan solos
```

Herramientas del RAG:
```powershell
python -m app.rag                 # lista los fragmentos que se van a indexar
python -m app.rag --reindex       # fuerza reindexar
python -m app.rag "tu pregunta"   # muestra qué fragmentos encuentra
```

---

## 🧰 Notas

- **Dependencias**: siempre `py -m pip install -r requirements.txt` después de cambiar de rama. Si agregas una librería, regístrala así (en UTF-8; PowerShell por defecto guarda UTF-16 y git lo trata como binario):
  ```powershell
  py -m pip freeze | Out-File -Encoding utf8 requirements.txt
  ```
- **Estructura**
  ```
  app/
    api.py            FastAPI: webhook de WhatsApp + arranque de Telegram
    telegram_bot.py   Bot de Telegram (polling)
    conversation.py   Guarda mensajes en Postgres, busca en el RAG y llama al LLM
    rag.py            Indexado y búsqueda en Chroma
    llm.py            Prompt del sistema + llamada a Ollama
    main.py           Chat de prueba en consola
    database/         Conexión e inicialización de Postgres
  conocimiento/       Submódulo con los .md de la academia
  sql/                Esquema y datos iniciales
  ```
