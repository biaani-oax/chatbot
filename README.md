# Chatbot Biaani (WhatsApp + Telegram)

Asistente de la academia Biaani: contesta dudas de clientes por WhatsApp (Meta Cloud API) y Telegram con un LLM local (Ollama). Solo usa la información oficial de los `.md` del repo de conocimiento.

---

## 📍 Dónde estoy: rama `benchmark`

| | |
|---|---|
| **Objetivo** | Medir qué combinación de modelo, prompt, parámetros, conocimiento y vectorización contesta mejor y más rápido, con un reporte calificado (0-100 por aspecto + total ponderado). |
| **Estado** | Código listo y probado con un Ollama simulado. **Falta correrlo en el servidor.** |
| **Termina cuando** | Hay un reporte con `qwen2.5:3b-instruct` vs `qwen3:4b` y se decide la configuración → PR → merge. |

### Pendientes de esta rama
Ver `bench/README.md` (uso, calificaciones y pendientes).

### Qué cambia
- **`bench/matriz.toml`** (nuevo): qué se prueba (modelos, prompts, parámetros, conocimiento, embeddings) y pesos/umbrales de la calificación.
- **`bench/run.py`**: corre la matriz; `--plan`, `--rapido`, `--solo-rag`, `--llm`, `--tipo`, `--rep`.
- **`bench/indice.py`**, **`bench/calificar.py`**, **`bench/reporte.py`** (nuevos): índices de prueba, revisiones y calificaciones, reporte (`reporte.md`, CSV y JSON).
- **`app/verificar_modelo.py`** (nuevo): comprueba que un modelo no esté en modo thinking (`think=False` vs `/no_think`). `python -m app.verificar_modelo qwen3:4b`.
- **`bench/prompts/ejemplos.txt`** (nuevo): prompt con ejemplos de estilo.

### Pendientes de `tailscale-systemd` (ya en `main`)

| | |
|---|---|
| **Objetivo** | Quitar ngrok: exponer el webhook con **Tailscale Funnel** y correr el bot como **servicio systemd** (arranca solo, se reinicia si falla). |
| **Estado** | Archivo de servicio listo y rama al día con `main` (incluye el script de la base). Falta instalar en el servidor y cambiar la URL del webhook en Meta. |
| **Termina cuando** | WhatsApp y Telegram contestan con el servicio activo, después de un `sudo reboot` sin tocar nada → PR → merge. |

- [ ] Activar Funnel en la consola de Tailscale (ver **Exponer el webhook**)
- [ ] `tailscale funnel --bg 8000` y abrir `https://<tu-maquina>.<tailnet>.ts.net/` en el navegador del celular (fuera de la tailnet)
- [ ] Instalar el servicio (ver **Servicio**) y detener el uvicorn manual
- [ ] Cambiar la URL del webhook en Meta y verificar
- [ ] Mensaje de prueba por WhatsApp y Telegram
- [ ] `sudo reboot` y confirmar que todo vuelve solo
- [ ] Apagar/borrar ngrok

### Qué cambia
- **`deploy/biaani-bot.service`** (nuevo): unidad de systemd. Uvicorn escucha solo en `127.0.0.1:8000`, sin `--reload`.
- **README**: Tailscale Funnel en lugar de ngrok, y cómo manejar el servicio.

---

## 🗺️ Ramas (pendientes del proyecto)

Una rama = una mejora. Cada rama actualiza la sección **"Dónde estoy"** de este README.

| Rama | Para qué | Estado |
|---|---|---|
| `minirag` | RAG con Chroma + webhook limpio | ✅ En `main` (PR #1) |
| `instalacion-base-datos` | Script `python -m app.database.setup` y base `biaani_chatbot` | ✅ En `main` (PR #2) |
| `tailscale-systemd` | Funnel en lugar de ngrok + servicio systemd | En revisión (PR) |
| `benchmark` | `python -m bench.run`: matriz de modelos, prompts, parámetros, conocimiento y embeddings con reporte calificado | En pruebas (PR) |
| `memoria` | Memoria larga: llenar `conversations.summary` (hoy siempre vacío) y guardar datos del usuario (nombre, intereses) en una tabla `perfil`, para que los recuerde aunque pasen más de 20 mensajes o días | **Prioridad media** (la memoria corta ya funciona con el historial de 20) |
| `catalogo` | Postgres como fuente de datos que cambian: precios, promociones, talleres especiales, fechas. Ver **Plan: catálogo y datos de alumnos** | **Prioridad alta** (después de `benchmark`) |
| `alumnos` | Datos de cada alumno (membresía, pagos, contacto, evaluaciones, guías) y qué puede consultar el bot de ellos | Después de `catalogo` |
| `pedidos` | Registro y seguimiento de pedidos del Maker Space en Postgres (cliente, producto, estatus, anticipo, fecha de entrega). El bot puede contestar "¿cómo va mi pedido?" solo al dueño de ese pedido | Después de `catalogo` |
| `panel` | App web para el dueño (celular/iPad) para editar precios, promociones, talleres y pedidos sin entrar al servidor ni a GitHub. Ver **Plan: panel de administración** | Junto con `catalogo`/`pedidos` |
| `formatos` | Generar automáticamente, a partir del `.md` humano, versiones para IA (md compacto / JSON / CSV) al hacer push en `biaani`, y medir con `benchmark` cuál responde mejor | Después de `benchmark` |
| `nextcloud` | Ligar los archivos de Nextcloud (imágenes, videos, logos, carteles, documentos) con la base y poder enviarlos por WhatsApp/Telegram | Después de `alumnos` |
| `admin` | Modo admin: el bot reconoce el número del dueño y acepta órdenes (consultas de alumnos, enviar archivos, guiones, tareas en Notion). Ver **Plan: modo admin** | Después de `nextcloud` (requiere `webhook-firma`) |
| `webhook-firma` | Verificar la firma `X-Hub-Signature-256` de Meta en `/webhook` (hoy cualquiera con la URL pública puede mandar un mensaje falso) | **Antes de `admin`**; es corta |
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
gh repo clone biaani-oax/chatbot -- --recurse-submodules
cd chatbot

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
git clone --recurse-submodules https://github.com/biaani-oax/chatbot.git
cd chatbot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
ollama pull qwen2.5:3b-instruct
ollama pull qwen3-embedding:0.6b
# primera vez: crear el .env (ver abajo) y la base biaani_chatbot
python -m app.database.setup --admin-url postgresql://postgres:CLAVE_ADMIN@localhost:5432/postgres
# Para dejarlo corriendo: ver "Servicio (systemd)"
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
DATABASE_URL=postgresql://biaani:clave@localhost:5432/biaani_chatbot
OLLAMA_MODEL=qwen2.5:3b-instruct

# Opcionales (estos son los valores por defecto)
OLLAMA_HOST=http://localhost:11434
OLLAMA_KEEP_ALIVE=30m    # tiempo que el modelo se queda en VRAM sin mensajes
EMBED_MODEL=qwen3-embedding:0.6b
EMBED_NUM_GPU=           # vacío = GPU (default); 0 = forzar CPU
MAX_HISTORY_MESSAGES=10  # mensajes previos (usuario + bot) que se mandan al LLM
LOG_LLM=1                # 0 nada · 1 resumen · 2 todo lo que recibe el LLM (journalctl)
RAG_TOP_K=3              # fragmentos que se mandan al LLM
RAG_MAX_DIST=1.0         # descarta fragmentos más lejanos (0 = idéntico); calibrar
MAX_EDAD_MENSAJE=600     # segundos; mensajes más viejos no se contestan

# Solo para la instalación (opcional): cuenta admin de Postgres para crear usuario y base.
# Mejor pásala con --admin-url y no la dejes guardada aquí.
# DATABASE_ADMIN_URL=postgresql://postgres:clave_admin@localhost:5432/postgres
```

### Base de datos (PostgreSQL)

El chatbot usa la base **`biaani_chatbot`**. El servidor crea las tablas solo al arrancar, pero **no crea la base de datos**; para eso está el script de instalación:

```powershell
# Primera vez: con la cuenta admin de Postgres (la que pusiste al instalar PostgreSQL).
# Crea el usuario y la clave de DATABASE_URL, la base biaani_chatbot y las tablas.
python -m app.database.setup --admin-url postgresql://postgres:CLAVE_ADMIN@localhost:5432/postgres

# Después (o si el usuario de DATABASE_URL ya puede crear bases): sin admin
python -m app.database.setup
```

- Lee `DATABASE_URL` del `.env`; el nombre de la base sale de ahí (la parte después de `:5432/`).
- Se puede correr las veces que quieras: solo crea lo que falta, **no borra datos**.
- Para revisar que todo quedó bien: `python -m app.database.test_postgresql` (lista tablas y cuenta usuarios, conversaciones y mensajes).
- Si la clave tiene caracteres especiales (`@`, `:`, `/`, `#`), escríbelos codificados en la URL: `@` → `%40`, `:` → `%3A`, `/` → `%2F`, `#` → `%23`.

Hacerlo a mano en `psql` (equivalente al script):

```sql
CREATE ROLE biaani LOGIN PASSWORD 'clave';
CREATE DATABASE biaani_chatbot OWNER biaani ENCODING 'UTF8' TEMPLATE template0;
```

Luego `python -m app.database.setup` (o arrancar el servidor) crea las tablas de `sql/schema.sql`.

#### Errores comunes

| Mensaje | Causa | Solución |
|---|---|---|
| `database "biaani_chatbot" does not exist` | La base no se ha creado | `python -m app.database.setup --admin-url postgresql://postgres:CLAVE_ADMIN@localhost:5432/postgres` |
| `password authentication failed for user "biaani"` | El usuario no existe o la clave no coincide con el `.env` | Mismo comando con `--admin-url` (crea el usuario). Si ya existía con otra clave, en psql: `ALTER ROLE biaani PASSWORD 'clave';` |
| `permission denied to create database` | El usuario de la app no puede crear bases | Correr con `--admin-url`, o en psql: `ALTER ROLE biaani CREATEDB;` |
| `permission denied for schema public` | En Postgres 15+ solo el dueño crea tablas en `public` | En psql como admin: `ALTER DATABASE biaani_chatbot OWNER TO biaani;` y, conectado a esa base, `ALTER SCHEMA public OWNER TO biaani;` |
| `Connect call failed` / `connection refused` | Postgres no está corriendo o el puerto es otro | Windows: `services.msc` → iniciar `postgresql-x64-NN`. Linux: `sudo systemctl start postgresql`. Revisar el puerto en `DATABASE_URL` |
| `No se encontró DATABASE_URL` | Falta el `.env` o la variable | Crear `.env` en la raíz (ver arriba) |

> Si ya tenías datos en la base vieja `biaani`, no se pasan solos. Después de correr el script, copia solo los datos: `pg_dump -U postgres --data-only --no-owner biaani | psql -U biaani -d biaani_chatbot` (el aviso de `company_knowledge` se puede ignorar).

### Exponer el webhook (Tailscale Funnel)

Meta necesita una URL **pública con HTTPS**. Funnel la da con el nombre de la máquina en tu tailnet (`https://rtxa400.<tailnet>.ts.net`) y certificado válido, sin correr nada aparte: lo maneja `tailscaled`, que ya es un servicio.

1. En la consola de Tailscale (admin → Access controls) permite Funnel para esta máquina. La primera vez, `tailscale funnel` te da un enlace para activarlo.
2. En el servidor (una sola vez; con `--bg` se queda guardado y sobrevive reinicios):
   ```bash
   sudo tailscale funnel --bg 8000
   tailscale funnel status
   ```
3. En Meta (WhatsApp → Configuración → Webhook): URL de devolución de llamada `https://rtxa400.<tailnet>.ts.net/webhook` y el mismo `META_VERIFY_TOKEN`. Clic en **Verificar y guardar**; los campos suscritos (`messages`) se conservan.

Para quitarlo: `sudo tailscale funnel --https=443 off`.

> Funnel hace pública **solo** esa URL; el resto de la máquina sigue privado en la tailnet. Aun así, cualquiera que conozca la URL puede hacer POST al webhook: por eso la rama `webhook-firma`.

### Servicio (systemd)

Instalar (una vez; si tu usuario o ruta no son `biaani` y `/home/biaani/projects/chatbot`, edita el archivo antes):
```bash
sudo cp deploy/biaani-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now biaani-bot
```

Uso diario:
```bash
systemctl status biaani-bot          # ¿está corriendo?
journalctl -u biaani-bot -f          # ver la consola en vivo (Ctrl+C para salir)
journalctl -u biaani-bot --since "1 hour ago"
sudo systemctl restart biaani-bot    # después de git pull o de cambiar el .env
sudo systemctl stop biaani-bot       # para depurar a mano con uvicorn --reload
```

Depurar a mano (en VS Code): primero `sudo systemctl stop biaani-bot` (solo puede haber **un** proceso: Telegram no acepta dos con el mismo token), luego `uvicorn app.api:app --reload --host 127.0.0.1 --port 8000`, y al terminar `sudo systemctl start biaani-bot`.

Probar sin WhatsApp ni Postgres: `python -m app.main` (chat en consola con el RAG).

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
# 4. sudo systemctl restart biaani-bot: si los md cambiaron, se reindexan solos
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
    database/         Conexión, tablas (initialize.py) e instalación de la base (setup.py)
  conocimiento/       Submódulo con los .md de la academia
  sql/                Esquema y datos iniciales
  ```
