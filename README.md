# Chatbot Biaani (WhatsApp + Telegram + web)

Asistente de la academia Biaani: contesta dudas de clientes por WhatsApp (Meta Cloud API), Telegram y la burbuja de chat de la página, con un LLM local (Ollama) o una API compatible con OpenAI. Solo usa la información oficial de los `.md` del repo de conocimiento.

---

## 📍 Dónde estoy: `memoria-resumen` (encima de `limpieza-debug`)

| | |
|---|---|
| **Objetivo** | Que el modelo chico reciba un **resumen** de la conversación + solo los últimos mensajes, en vez de todo el historial. Y comentarios didácticos en el código. |
| **Estado** | En PR, probado con Postgres real y un LLM simulado. Falta probar en el servidor con Ollama. |
| **Termina cuando** | Después de 10 mensajes con el bot, `python -m app.memoria --ver ID` muestra un resumen que tiene sentido, y el bot sigue recordando el nombre del cliente. |

### Pendientes
- [ ] Fusionar primero `limpieza-debug` (PR #9) y retargetear este PR a `main`
- [ ] `git pull` y `./deploy/instalar.sh` (o copiar a mano `biaani-memoria.service` y `.timer`, ver "Memoria larga")
- [ ] Platicar 10+ mensajes con el bot y revisar el resumen; ajustar `INSTRUCCIONES` en `app/memoria.py` si hace falta

### Qué cambió
- Nuevo `app/memoria.py`: resumen automático cada `RESUMEN_CADA` mensajes (en segundo plano) y repaso nocturno (`python -m app.memoria`, timer de systemd a las 3:00).
- `conversation.py` manda resumen + mensajes que el resumen no cubre (mínimo `RESUMEN_RECIENTES`). Columna nueva `conversations.resumen_hasta` (se crea sola al arrancar).
- `llm.py`: `completar()` para tareas sueltas como resumir; la llamada al modelo quedó en `_chat()`.
- Comentarios con leyenda ⭐ 🔧 📦 en `api.py`, `conversation.py`, `llm.py`, `memoria.py`, `telegram_bot.py`, `rag.py` y `database/`.

### Antes: `limpieza-debug` (PR #9)
`python -m app --debug N`, limpieza de `api.py` y `llm.py`.

### Qué se unió antes (en `main`)
- **#7 (ajustes desde la página + canal web)** y **#5/#8 (configuración en vivo)** hacían lo mismo con dos tablas distintas (`bot_ajustes` y `bot_config`). Quedó **una**: `bot_ajustes`, la que ya usa la página. `app/ajustes.py` se reemplazó por `app/settings.py`, que agrega lo que faltaba: foto por mensaje, autoprueba al cambiar modelo/máquina/proveedor y espera de mensajes mientras tanto.
- `app/admin.py` (API `/admin`) ahora escribe versiones en `bot_ajustes`, con las **mismas claves** que la página.
- La autoprueba usa `verificar()` de `app/verificar_modelo.py` (benchmark, #6).
- Nueva tabla `bot_autopruebas` con el resultado de cada autoprueba.

---

## 🗺️ Ramas (pendientes del proyecto)

Una rama = una mejora. Cada rama actualiza la sección **"Dónde estoy"** de este README.

| Rama | Para qué | Estado |
|---|---|---|
| `minirag` | RAG con Chroma + webhook limpio | ✅ En `main` (PR #1) |
| `instalacion-base-datos` | Script `python -m app.database.setup` y base `biaani_chatbot` | ✅ En `main` (PR #2) |
| `memoria-resumen` | Memoria larga: `conversations.summary` se llena solo cada 10 mensajes y cada noche; el LLM recibe resumen + últimos mensajes. Ver **Memoria larga** | En PR |
| `tailscale-systemd` | Funnel en lugar de ngrok + servicio systemd | ✅ En `main` (PR #3) |
| `limpieza-debug` | Limpieza de `api.py`/`llm.py` y `python -m app --debug N` | En PR |
| `logs-funnel` | Logs con `LOG_LEVEL`, aviso al arrancar si Tailscale Funnel no publica el puerto, e instalador `deploy/instalar.sh` | ✅ En `main` (PR #4) |
| `config-en-vivo` | Configuración en vivo con autoprueba de thinking al arrancar y al cambiar de modelo, API `/admin` | ✅ En `main` (PR #5 + #8) |
| `claude/project-thread-d4p077` | Ajustes del bot desde la página (`bot_ajustes`), piloto automático y canal web (burbuja de chat) | ✅ En `main` (PR #7) |
| `benchmark` | `python -m bench.run`: matriz de modelos, prompts, parámetros, conocimiento y embeddings con reporte calificado | ✅ En `main` (PR #6) |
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

### Opción rápida: `deploy/instalar.sh`

Hace todo de una vez: submódulo, `.venv` + dependencias, modelos de Ollama, base de datos, Tailscale Funnel en el puerto 8000, instala el servicio `biaani-bot` con **tu usuario y la ruta donde clonaste**, lo habilita, lo arranca y te muestra el log de arranque. Se puede repetir cuando quieras (después de un `git pull`, por ejemplo): solo crea lo que falta.

```bash
git clone --recurse-submodules https://github.com/biaani-oax/chatbot.git
cd chatbot
nano .env        # primero el .env (ver "Archivo .env")
./deploy/instalar.sh --admin-url postgresql://postgres:CLAVE_ADMIN@localhost:5432/postgres
# Las siguientes veces basta con:  ./deploy/instalar.sh
```

Córrelo con tu usuario normal (no con `sudo`); pide la clave de sudo solo para Funnel y systemd. Opciones: `--puerto N`, `--sin-funnel`, `--sin-modelos`, `--help`.

> **¿Por qué Funnel va en el instalador y no en el servicio?** `tailscale funnel --bg` guarda la configuración dentro de `tailscaled`, que ya es su propio servicio y la restaura en cada reinicio; basta con correrlo una vez. Ponerlo en `ExecStartPre` del servicio obligaría a correr esa parte como root cada vez que arranca el bot, y si Tailscale tarda en conectar tras un reinicio, el bot (y Telegram con él) no arrancaría. En su lugar, el bot **revisa** Funnel al arrancar y deja un `WARNING` en el log si no está.

### Paso a paso (lo mismo que hace el script)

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
sudo tailscale funnel --bg 8000      # ver "Exponer el webhook"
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

Plantilla lista para el dominio: `cp .env.example .env`. Referencia de cada variable:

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
BIAANI_DEBUG=            # 0-3, igual que --debug (ver "Nivel de depuración"); si se usa, ignora los dos de abajo
LOG_LEVEL=INFO           # sin --debug: DEBUG · INFO · WARNING · ERROR
LOG_LLM=1                # sin --debug: 0 nada · 1 resumen · 2 todo lo que recibe el LLM
APP_HOST=127.0.0.1       # dónde escucha `python -m app` (si trae --host, gana ese)
APP_PORT=8000            # puerto de uvicorn; se usa para revisar Funnel (si uvicorn trae --port, gana ese)
CHECK_FUNNEL=1           # 0 = no revisar Tailscale Funnel al arrancar (Cloudflare Tunnel, Windows, ngrok)
PUBLIC_URL=              # URL pública sin "/" final (https://bot.biaanioax.com); con CHECK_FUNNEL=0 se anota en el log
RAG_TOP_K=3              # fragmentos que se mandan al LLM
RAG_MAX_DIST=1.0         # descarta fragmentos más lejanos (0 = idéntico); calibrar
MAX_EDAD_MENSAJE=600     # segundos; mensajes más viejos no se contestan
RESUMEN_CADA=10          # memoria larga: cada cuántos mensajes nuevos se rehace el resumen
RESUMEN_RECIENTES=2      # mensajes que siempre van al LLM aunque ya estén resumidos

# Ajustes en vivo (ver "Ajustes en vivo"). OLLAMA_MODEL, OLLAMA_HOST, OLLAMA_KEEP_ALIVE,
# MAX_HISTORY_MESSAGES, RAG_TOP_K, RAG_MAX_DIST y los LLM_* de aquí son solo el DEFAULT:
# lo que se guarde desde la página o /admin (tabla bot_ajustes) gana.
LLM_PROVEEDOR=ollama     # ollama · openai (cualquier API compatible)
LLM_API_KEY=             # solo si el proveedor es "openai"; nunca va en la base ni en la página
LLM_TEMPERATURE=0.2
LLM_TOP_P=0.9
LLM_REPEAT_PENALTY=1.1   # este no se edita en la página
LLM_NUM_CTX=6144
LLM_NUM_PREDICT=300
AJUSTES_CADA=10          # segundos entre revisiones de bot_ajustes
AUTOPRUEBA_AL_ARRANCAR=1 # 0 = no probar el modelo al arrancar (depurar rápido)
AUTOPRUEBA_ESPERA_MAX=600  # segundos que un mensaje espera a la autoprueba antes de contestarse igual
ADMIN_TOKEN=             # 32+ caracteres; vacío = API /admin desactivada (la página no la necesita)
ADMIN_CORS_ORIGINS=      # solo si un navegador llama /admin directo: https://app.biaanioax.com

# Canal "web" (burbuja de chat de la página). Vacío = apagado. La MISMA llave va en
# BOT_WEB_TOKEN de webpage/plataforma/.env (plataforma/instalar.sh la pone en los dos).
WEB_CHAT_TOKEN=
WEB_RETENCION_DIAS=30    # conversaciones de la burbuja sin mensajes en N días se borran (0 = nunca)

# Pedidos desde la burbuja → WhatsApp/Telegram (app/continuar.py)
WHATSAPP_NUMERO_PUBLICO= # número que la gente ve, con lada, solo dígitos. Vacío = sin botón de WhatsApp
TELEGRAM_USUARIO=        # usuario del bot sin @ (vacío = se toma de Telegram al arrancar)
REF_VIGENCIA_DIAS=30     # días que vale la referencia WEB-XXXXXX
PEDIDO_PALABRAS=         # palabras extra que cuentan como pedido, separadas por coma

# Solo para la instalación (opcional): cuenta admin de Postgres para crear usuario y base.
# Mejor pásala con --admin-url y no la dejes guardada aquí.
# DATABASE_ADMIN_URL=postgresql://postgres:clave_admin@localhost:5432/postgres
```

### Canal web (burbuja de chat)

`POST /web/mensaje` con el encabezado `X-Biaani-Token` (= `WEB_CHAT_TOKEN`). Sin la llave responde 404, aunque Funnel publique el puerto. La llama el servidor de la página (`webpage/plataforma`), no el navegador. Los visitantes se guardan como `users.platform = 'web'`; los que no escriben en `WEB_RETENCION_DIAS` (30) se borran solos al arrancar y cada 24 h. WhatsApp y Telegram no se tocan.

**Pedidos → WhatsApp/Telegram.** Si en la burbuja alguien quiere pedir, comprar, cotizar, apartar o inscribirse (regla fija en `app/continuar.py`, sin pasar por el modelo), el bot contesta un mensaje fijo y la respuesta trae `"continuar": {"ref": "WEB-7KQ2M9", "whatsapp": "https://wa.me/…", "telegram": "https://t.me/…?start=WEB-7KQ2M9"}`. La página lo muestra como botones. Cuando esa referencia llega por WhatsApp (va en el texto prellenado) o por el `/start` de Telegram, la conversación web se copia a la de ese número (metadata `{"origen": "web"}`), así el bot y el equipo ven lo que se habló. La referencia es de un solo uso y vence en `REF_VIGENCIA_DIAS`. Tabla: `web_referencias`. Los pedidos en sí se registran en Google Sheets desde la plataforma, no en esta base.

Los ajustes del bot (modelo, temperatura, prompt, piloto automático...) se explican en **Ajustes en vivo**, más abajo.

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

### Exponer el webhook con Cloudflare Tunnel (bot.biaanioax.com)

El túnel `cloudflared` de esta máquina (lo instala `biaani-infra/playbooks/cloudflared.yml`) manda
`bot.biaanioax.com` a `http://127.0.0.1:8000`. Cloudflare pone el HTTPS.

1. En el `.env`: `PUBLIC_URL=https://bot.biaanioax.com` y `CHECK_FUNNEL=0`. Al arrancar, el log dice la URL del webhook.
2. Si antes usabas Funnel, quítalo: `sudo tailscale funnel --https=443 off`. Para instalar sin Funnel: `./deploy/instalar.sh --sin-funnel`.
3. En Meta (WhatsApp → Configuración → Webhook): `https://bot.biaanioax.com/webhook` y el mismo `META_VERIFY_TOKEN` → **Verificar y guardar**.

Igual que con Funnel, cualquiera con la URL puede hacer POST al webhook: por eso la rama `webhook-firma`.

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

Instalar a mano (una vez; `deploy/instalar.sh` ya lo hace y ajusta usuario y ruta solo. Si tu usuario o ruta no son `biaani` y `/home/biaani/projects/chatbot`, edita el archivo antes):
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
journalctl -u biaani-bot -p warning  # solo avisos y errores
journalctl -u biaani-bot -b | grep -i funnel   # ¿qué dijo del Funnel al arrancar?
sudo systemctl restart biaani-bot    # después de git pull o de cambiar el .env
sudo systemctl stop biaani-bot       # para depurar a mano con python -m app --reload
```

Depurar a mano (en VS Code): primero `sudo systemctl stop biaani-bot` (solo puede haber **un** proceso: Telegram no acepta dos con el mismo token), luego `python -m app --debug 2 --reload`, y al terminar `sudo systemctl start biaani-bot`. (`uvicorn app.api:app ...` sigue funcionando; toma el nivel de `BIAANI_DEBUG` o de `LOG_LEVEL`/`LOG_LLM`.)

#### Nivel de depuración (`--debug`)

El servidor se arranca con `python -m app [--debug N] [--host 127.0.0.1] [--port 8000] [--reload]`. El chat de consola acepta lo mismo: `python -m app.main --debug 2`.

| `--debug` | Qué se ve |
|---|---|
| `0` | Solo lo normal (INFO): mensajes que entran y salen, arranque, avisos y errores |
| `1` | Lo de 0 + un resumen de cada llamada al LLM (modelo, fragmentos RAG, tokens, tiempo). **Default del servicio** |
| `2` | DEBUG del bot (JSON de cada webhook, respuestas de Meta, tiempos) + el prompt y la respuesta **completos** del LLM |
| `3` | Lo de 2 + DEBUG de librerías (httpx, telegram, uvicorn). ⚠️ httpx escribe la URL de Telegram, que lleva el token: no compartas ese log |

Sin `--debug` se usa `BIAANI_DEBUG` del `.env`, y si tampoco está, `LOG_LEVEL` y `LOG_LLM` como antes. La primera línea del log dice qué quedó activo: `Iniciando servidor Biaani (--debug 1: logs INFO, LLM 1)`.

En el servicio el nivel va en `ExecStart` (`--debug 1`). Para cambiarlo: `sudo systemctl edit --full biaani-bot`, cambia el número y `sudo systemctl restart biaani-bot`. Si instalaste el servicio antes de este cambio, vuelve a copiarlo (`sudo cp deploy/biaani-bot.service /etc/systemd/system/ && sudo systemctl daemon-reload`, o corre otra vez `deploy/instalar.sh`).

**Qué buscar en el log** (cada línea dice de dónde viene: `biaani.whatsapp`, `biaani.telegram`, `biaani.web`, `biaani.funnel`, `biaani.llm`, `biaani.rag`, `biaani.memoria`, `biaani.ajustes`):

| Línea | Qué significa |
|---|---|
| `Tailscale Funnel OK → puerto 8000. Webhook de WhatsApp: https://…/webhook` | Todo bien; esa es la URL que va en Meta |
| `Tailscale Funnel NO está configurado` | WhatsApp no recibirá nada. `sudo tailscale funnel --bg 8000` |
| `… solo dentro de la tailnet (serve, no funnel)` | Se usó `tailscale serve` en vez de `funnel`. Mismo comando de arriba |
| `Verificación del webhook rechazada: hub.verify_token no coincide` | El token en Meta ≠ `META_VERIFY_TOKEN` del `.env` |
| `← 52155… (Nombre): texto` / `→ enviado a …` | Mensaje entrante / respuesta enviada |
| `Meta rechazó el envío … HTTP 401` | `META_ACCESS_TOKEN` vencido |
| `Meta no pudo entregar el mensaje … 131030` | El número no está en la lista de destinatarios de prueba de Meta |
| Nunca aparece `Webhook:` al escribir por WhatsApp | Meta no llega al servidor: revisar Funnel y la URL del webhook en Meta |
| `Autoprueba OK: … (modo de thinking: api)` | El modelo pasó; con qué forma se apaga el thinking |
| `Autoprueba FALLÓ con …` | El modelo no está descargado, Ollama no responde o el modelo siempre "piensa". Sigue la versión anterior |
| `Mensaje en espera: probando …` | Llegó un mensaje durante la autoprueba; se contesta al terminar |
| `piloto automático APAGADO` | Se guardó el mensaje y no se contesta (lo apagaron en la página) |

Probar sin WhatsApp ni Postgres: `python -m app.main` (chat en consola con el RAG).

---

## 🧠 Memoria larga (resumen de cada conversación)

Un modelo de 3-4 B se alenta y se confunde con mucho historial. Por eso cada conversación tiene un **resumen** (`conversations.summary`) y el bot le manda al LLM el resumen + solo los mensajes que el resumen aún no cubre:

| Momento | Qué recibe el LLM |
|---|---|
| Conversación nueva (sin resumen) | Los últimos mensajes (hasta `historial`, 10 por defecto), como antes |
| Al juntar `RESUMEN_CADA` (10) mensajes sin resumir | Se hace el resumen en segundo plano; el cliente no espera |
| Después | Resumen + mensajes posteriores (mínimo `RESUMEN_RECIENTES`, 2, para no perder el hilo) |
| Cada noche a las 3:00 | `biaani-memoria.timer` actualiza todas las conversaciones con mensajes nuevos; si no hay, no hace nada |

`conversations.resumen_hasta` guarda el id del último mensaje que ya está dentro del resumen.

```bash
python -m app.memoria             # actualizar ya todas las conversaciones con algo nuevo
python -m app.memoria --ver 12    # ver el resumen de la conversación 12
systemctl list-timers biaani-memoria
journalctl -u biaani-memoria      # qué hizo anoche
```

Instalar el timer a mano (`deploy/instalar.sh` ya lo hace; ajusta usuario y ruta si no son `biaani` y `/home/biaani/projects/chatbot`):
```bash
sudo cp deploy/biaani-memoria.service deploy/biaani-memoria.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now biaani-memoria.timer
```

Qué guarda el resumen lo deciden las `INSTRUCCIONES` en `app/memoria.py` (ahí hay variantes para probar). Usa el mismo modelo y máquina que el bot (ajustes en vivo).

### Cómo leer los comentarios del código

| Marca | Significa |
|---|---|
| ⭐ | Lo interesante: aquí se decide cómo se comporta el bot |
| 🔧 | Perilla para probar: cambia el valor y compara (a mano o con el benchmark) |
| 📦 | Estándar (FastAPI, Postgres, Telegram, systemd...): se escribe igual en cualquier proyecto, no hace falta moverle |

Para entender el bot, lee en este orden: `app/conversation.py` → `app/memoria.py` → `app/llm.py` → `app/rag.py` → `app/api.py`.

## 🎛️ Ajustes en vivo (página y API `/admin`)

**`.env` vs. base.** El `.env` es para secretos e infraestructura (tokens, `DATABASE_URL`, `EMBED_MODEL`, `LLM_API_KEY`): cambiarlo **sí** requiere `sudo systemctl restart biaani-bot`. Lo que se ajusta seguido vive en Postgres, en la tabla **`bot_ajustes`**, y se cambia **sin reiniciar**:

- **Desde la página** (`/plataforma/admin/chatbot`, repo `webpage`): cada "Guardar" inserta una versión nueva. El bot revisa cada `AJUSTES_CADA` s (10) y usa la más reciente.
- **Desde la API `/admin`** de este bot: hace lo mismo (inserta una versión) y la aplica al instante; además da el estado de la autoprueba y la lista de modelos.
- Sin versiones (o si la base falla) se usan los valores del `.env` / código.

Ajustes (mismas claves en la página y en `/admin`): `piloto_automatico`, `proveedor` (`ollama`/`openai`), `host`, `modelo`, `temperatura`, `top_p`, `num_ctx`, `num_predict`, `keep_alive`, `historial`, `rag_top_k`, `rag_max_dist`, `system_prompt`.

**Por qué no se corta nada.** Cada mensaje toma una *foto* de los ajustes al llegar y la usa hasta el final. Un cambio solo afecta a los mensajes que llegan después.

| Qué cambias | Qué pasa |
|---|---|
| Temperatura, prompt, memoria, RAG, contexto... | Instantáneo (en la siguiente revisión, ≤ 10 s). |
| **Piloto automático** apagado | Los mensajes se guardan pero nadie contesta (para tomar el control a mano). |
| **Modelo, máquina (`host`) o proveedor** | 1) Los mensajes nuevos **esperan** (no se pierden). 2) Los que ya se estaban contestando terminan con el modelo anterior. 3) Se libera la VRAM del modelo anterior y corre la **autoprueba** con el nuevo. 4) Si pasa, se activa esa versión y se sueltan los mensajes. Si falla, sigue la versión anterior, el log y `GET /admin/estado` dicen por qué, y esa versión no se vuelve a intentar sola (guarda otra para reintentar). |
| Algo del `.env` | Reiniciar el servicio. |

**Autoprueba** (al arrancar, al cambiar modelo/máquina/proveedor y con `POST /admin/autoprueba`): revisa que el modelo esté descargado en esa máquina y lo carga. Luego corre `verificar()` de `app/verificar_modelo.py` (la misma prueba del benchmark): una pregunta trivial en cada modo, `api` (`think=false`) → `api+texto` (además `/no_think` de Qwen3 en el prompt) → `texto` (solo `/no_think`) → `ninguno`, y se queda con el **primero que no piense** (`modo_thinking`). Si ninguno lo apaga, falla: es una variante *thinking* y hay que usar una *instruct*. Al final hace dos preguntas reales con el prompt y el RAG y guarda tiempos y tokens/s en `bot_autopruebas`. Además, `llm.py` quita cualquier `<think>…</think>` que se cuele. Con proveedor `openai` solo se hacen las preguntas reales.

**Seguridad de `/admin`.** Funnel publica el puerto 8000 completo, así que `/admin` también es alcanzable desde internet; por eso exige `ADMIN_TOKEN` de 32+ caracteres (sin él, responde 503). Úsala desde el servidor (`curl`) o desde el backend de la página, nunca con el token en el navegador. Generar un token:
```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

**API** (documentación interactiva en `http://127.0.0.1:8000/docs`). Todas llevan `Authorization: Bearer $ADMIN_TOKEN`; `X-Admin-Usuario` (opcional) queda como autor de la versión (`api:<usuario>`).

| Ruta | Para qué |
|---|---|
| `GET /admin/config` | Cada ajuste con `valor` y `default`, la versión activa y el estado |
| `PATCH /admin/config` | Cambia uno o varios ajustes (JSON) → versión nueva. Valida rangos; un nombre desconocido da 422 |
| `DELETE /admin/config/{clave}` | Regresa un ajuste a su default → versión nueva |
| `GET /admin/estado` | `listo` · `probando` · `error`, versión activa/rechazada y la última autoprueba |
| `POST /admin/autoprueba` | Vuelve a probar el modelo activo (p. ej. tras actualizar Ollama) |
| `GET /admin/modelos` | Modelos descargados en la máquina activa |
| `GET /admin/historial` | Últimas versiones de `bot_ajustes` (quién y cuándo) y autopruebas |

```bash
T="Authorization: Bearer $(grep ^ADMIN_TOKEN .env | cut -d= -f2)"
curl -s -H "$T" localhost:8000/admin/config | python -m json.tool
curl -s -X PATCH -H "$T" -H "Content-Type: application/json" -d '{"temperatura": 0.4, "rag_top_k": 4}' localhost:8000/admin/config
curl -s -X PATCH -H "$T" -H "Content-Type: application/json" -d '{"modelo": "qwen3:4b"}' localhost:8000/admin/config
curl -s -H "$T" localhost:8000/admin/estado | python -m json.tool     # repetir hasta "listo" o "error"
curl -s -X DELETE -H "$T" localhost:8000/admin/config/system_prompt   # prompt de vuelta al del código
```

**Límites.** Funciona con **un** proceso de uvicorn (el servicio actual). El modelo de *embeddings* sigue en el `.env`: cambiarlo obliga a reindexar (el benchmark lo compara). `python -m app.main` (chat de consola) no lee la base: usa los defaults del `.env` o `--model` (y `--debug N`).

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
    web_chat.py       Canal web: POST /web/mensaje (burbuja de la página)
    conversation.py   Guarda mensajes en Postgres, busca en el RAG y llama al LLM
    rag.py            Indexado y búsqueda en Chroma
    llm.py            Prompt del sistema (default) + llamada a Ollama o API compatible con OpenAI
    settings.py       Ajustes en vivo (bot_ajustes) + autoprueba del modelo
    admin.py          API /admin (ajustes, estado de la autoprueba, modelos)
    verificar_modelo.py  ¿El modelo "piensa"? (lo usan la autoprueba y el benchmark)
    main.py           Chat de prueba en consola
    database/         Conexión, tablas (initialize.py) e instalación de la base (setup.py)
  bench/              Benchmark: python -m bench.run (ver bench/README.md)
  conocimiento/       Submódulo con los .md de la academia
  sql/                Esquema y datos iniciales
  ```
