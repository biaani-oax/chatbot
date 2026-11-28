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
| `memoria` | Memoria larga: llenar `conversations.summary` (hoy siempre vacío) y guardar datos del usuario (nombre, intereses) en una tabla `perfil`, para que los recuerde aunque pasen más de 20 mensajes o días | **Prioridad media** (la memoria corta ya funciona con el historial de 20) |
| `catalogo` | Postgres como fuente de datos que cambian: precios, promociones, talleres especiales, fechas. Ver **Plan: catálogo y datos de alumnos** | **Prioridad alta** (después de `benchmark`) |
| `alumnos` | Datos de cada alumno (membresía, pagos, contacto, evaluaciones, guías) y qué puede consultar el bot de ellos | Después de `catalogo` |
| `pedidos` | Registro y seguimiento de pedidos del Maker Space en Postgres (cliente, producto, estatus, anticipo, fecha de entrega). El bot puede contestar "¿cómo va mi pedido?" solo al dueño de ese pedido | Después de `catalogo` |
| `panel` | App web para el dueño (celular/iPad) para editar precios, promociones, talleres y pedidos sin entrar al servidor ni a GitHub. Ver **Plan: panel de administración** | Junto con `catalogo`/`pedidos` |
| `formatos` | Generar automáticamente, a partir del `.md` humano, versiones para IA (md compacto / JSON / CSV) al hacer push en `biaani`, y medir con `benchmark` cuál responde mejor | Después de `benchmark` |
| `nextcloud` | Ligar los archivos de Nextcloud (imágenes, videos, logos, carteles, documentos) con la base y poder enviarlos por WhatsApp/Telegram | Después de `alumnos` |
| `admin` | Modo admin: el bot reconoce el número del dueño y acepta órdenes (consultas de alumnos, enviar archivos, guiones, tareas en Notion). Ver **Plan: modo admin** | Después de `nextcloud` (requiere `webhook-firma`) |
| `webhook-firma` | Verificar la firma `X-Hub-Signature-256` de Meta en `/webhook` (hoy cualquiera con la URL de ngrok puede mandar un mensaje falso) | **Antes de `admin`**; es corta |
| `handoff` | Que el bot avise a una persona cuando no sabe algo o el cliente quiere inscribirse | Idea |
| `telegram-fix` | Depurar Telegram (solo toca `app/telegram_bot.py`) | Por iniciar |

> Regla: **máximo 2 ramas abiertas a la vez.** Las ramas nuevas salen de `main` ya actualizado.

### Plan: catálogo y datos de alumnos

**Reparto de la información**
- **`.md` (RAG)**: lo que casi no cambia y se explica con texto: qué es Biaani, metodología, descripción de cada taller, reglas, preguntas frecuentes.
- **Postgres**: lo que cambia seguido o es por persona: precios, promociones con vigencia, fechas y cupo de talleres especiales, membresías, pagos, evaluaciones.
- En los `.md`, el precio se deja como referencia ("ver precio vigente") para que no haya dos versiones del mismo dato.

**Cómo llega al bot (catálogo)**
- Tablas `productos` / `servicios` / `promociones` con `activo`, `vigente_desde`, `vigente_hasta`.
- El bot **no escribe SQL**: unas funciones fijas en Python (`precio_de(...)`, `promociones_vigentes()`, `proximos_talleres()`) arman un bloque `<catalogo_vigente>` que se agrega al prompt junto con los fragmentos del RAG.
- Caché en memoria de pocos minutos (o recargar al cambiar algo) para no consultar la base en cada mensaje.
- Editar precios: al principio directo en la base (DBeaver/pgAdmin); después, un panel admin sencillo.

**Datos de alumnos: reglas de acceso (antes de escribir código)**
- El bot se conecta con un **usuario de Postgres de solo lectura** (`biaani_bot`) con `GRANT SELECT` solo en las tablas o vistas que necesita. La cuenta admin nunca va en el `.env` del bot.
- Un usuario solo puede ver **sus propios** datos: se filtra por el número de WhatsApp o el id de Telegram de quien escribe, en el código, nunca porque el LLM lo pida. Hay que ligar `users` (plataforma) con `alumnos` (un tutor puede tener varios hijos).
- Evaluaciones, guías y notas internas: decidir por tabla qué es visible por chat y qué solo para el equipo.
- Lo que se manda al LLM se queda en el servidor (Ollama local), pero se guarda en `messages`: no meter datos sensibles que no hagan falta.
- Respaldos automáticos de Postgres (`pg_dump` diario) antes de guardar datos reales de alumnos.

### Plan: archivos en Nextcloud

- Los archivos viven en Nextcloud; Postgres solo guarda la **referencia**: tabla `archivos` (`ruta_nextcloud`, `tipo`, `titulo`, `etiquetas`, `evento_id` / `taller_id` / `alumno_id`, `publico`).
- Acceso por **WebDAV** con un usuario/contraseña de aplicación de Nextcloud solo para el bot (en el `.env`, solo lectura salvo la carpeta donde el bot guarde lo que genere).
- Para mandar un archivo: el bot lo descarga de Nextcloud y lo sube a WhatsApp (`/media`) o Telegram (`send_photo` / `send_document`). Límites de WhatsApp: imagen 5 MB, video 16 MB, documento 100 MB.
- `publico = true`: cualquier cliente puede pedirlo (cartel de un evento, temario). `false`: solo en modo admin (evaluaciones, documentos de alumnos).
- Más adelante: indexar los documentos de texto (PDF, docx) en el RAG, en otra colección.

### Plan: modo admin

**Quién es admin**
- `ADMIN_WHATSAPP` y `ADMIN_TELEGRAM_ID` en el `.env`; se compara con el remitente **en el código**, nunca porque el mensaje diga "soy el admin".
- El número es confiable solo si el webhook verifica la firma de Meta (rama `webhook-firma`); en Telegram el id de usuario lo pone Telegram y no se puede falsificar.
- Riesgo que queda: alguien con tu teléfono desbloqueado o un robo de SIM. Mitigación: las acciones que **cambian o envían** cosas (crear tareas, mandar datos de alumnos a otro número) piden confirmación "¿Confirmas? sí/no"; las consultas no. Opcional después: un PIN para lo más sensible.
- Se guarda un registro de cada orden de admin (`admin_log`: fecha, orden, resultado).

**Cómo funciona**
- Si el remitente es admin, se usa otro prompt y el LLM elige entre **herramientas fijas** (tool calling de Ollama), nunca SQL libre:
  - `consultar_alumno(nombre)` → membresía, próxima fecha de pago, adeudo
  - `pagos_proximos(dias)` → quién paga en los próximos días
  - `enviar_archivo(descripcion)` → busca en `archivos` y te lo manda a ti
  - `crear_tarea_notion(titulo, fecha, persona)` → API de Notion (token de integración en el `.env`)
  - `guion_video(tema)` → genera un guion (para HyperFrames) y lo guarda en Nextcloud
- Modelo: un 3B se equivoca eligiendo herramientas; para admin conviene un modelo más grande (o uno de API) aunque tarde más. Se mide en `benchmark`.
- Recordatorios automáticos ("avísame cada lunes quién paga esta semana"): tarea programada que manda un mensaje al admin. Ojo: WhatsApp solo deja escribir libremente dentro de las 24 h desde tu último mensaje; fuera de eso hace falta una plantilla aprobada por Meta (Telegram no tiene esa limitación).

### Plan: panel de administración (precios, talleres, pedidos)

**Decisión: Postgres es la única fuente de verdad** de precios, promociones, talleres con fecha y pedidos. Los `.md` se quedan con lo descriptivo (qué es, qué incluye, reglas) y dicen "precio vigente" en lugar del número.

Opciones para editarlo desde el celular/iPad, de la más simple a la más propia:

| Opción | Pros | Contras |
|---|---|---|
| **Google Sheets** como formulario + sincronización a Postgres cada X min | Rapidísimo de tener; ya sabes usarlo | Dos fuentes de verdad (hay que sincronizar), dependes de Google, la sincronización puede pisar datos |
| **AppSheet / Looker** sobre Sheets | App "nativa" sin programar | Igual que arriba + límites del plan gratuito; para conectarse directo a Postgres necesitaría exponer el puerto 5432 a internet (no) |
| **Panel web propio (PWA) servido solo por Tailscale** | Sin terceros, una sola fuente de verdad, se instala en la pantalla de inicio del iPhone/iPad como app, solo entran tus dispositivos de la tailnet | Hay que programarlo (FastAPI + HTML sencillo; es poco código) |

**Recomendación:** el panel web propio (PWA) por Tailscale, **sin** Funnel (privado, no público). Empezar con 3 pantallas: precios/promociones, talleres del mes, pedidos (lista + cambiar estatus). Si se necesita algo ya, Sheets como paso intermedio *de solo entrada* (formulario → Postgres), nunca como fuente de verdad.

Tablas mínimas (rama `catalogo`/`pedidos`): `productos(id, nombre, categoria, precio, unidad, activo)`, `promociones(id, producto_id, descuento, vigente_desde, vigente_hasta)`, `talleres(id, nombre, fecha, hora, cupo, precio)`, `pedidos(id, cliente_user_id, producto_id, detalle, estatus, anticipo, total, fecha_entrega, creado)`, `pedido_eventos(pedido_id, estatus, nota, fecha)` (historial de cambios de estatus).

### Plan: formatos para IA (rama `formatos`)

- El **único archivo que editas a mano** es el `.md` humano en `biaani/base-conocimiento/`.
- Un script (o una GitHub Action en `biaani`) genera al hacer push: `ia/*.md` compacto (sin tablas decorativas, frases cortas, datos clave primero), `json/` y `csv/`. Se generan una vez por cambio, no al vuelo.
- El bot lee la variante que mejor salga en `benchmark` (`--conocimiento humano=... ia=...`).
- Ojo: "compacto" no siempre es mejor; los embeddings entienden mejor frases naturales que claves crípticas. Por eso se mide antes de adoptarlo.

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
