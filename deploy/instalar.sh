#!/usr/bin/env bash
# Instalador del chatbot Biaani en un servidor Linux (una sola vez; se puede repetir sin miedo).
#
#   ./deploy/instalar.sh                         # todo, con la cuenta de DATABASE_URL
#   ./deploy/instalar.sh --admin-url postgresql://postgres:CLAVE@localhost:5432/postgres
#
# Opciones:
#   --admin-url URL   cuenta admin de Postgres para crear el usuario y la base (primera vez)
#   --puerto N        puerto local de uvicorn (default 8000)
#   --sin-funnel      no tocar Tailscale Funnel
#   --sin-modelos     no descargar los modelos de Ollama
#
# Qué hace (cada paso es idempotente):
#   1. submódulo conocimiento/   2. .venv + requirements.txt   3. modelos de Ollama
#   4. base de datos (python -m app.database.setup)            5. Tailscale Funnel → puerto
#   6. servicio systemd biaani-bot (con tu usuario y esta ruta), habilitado y arrancado,
#      y el timer biaani-memoria (resúmenes de conversación cada noche)
#   7. muestra el log de arranque
#
# Correr como tu usuario normal (no root); pide sudo solo para Funnel y systemd.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
USUARIO="$(id -un)"
PUERTO=8000
ADMIN_URL=""
FUNNEL=1
MODELOS=1
SERVICIO=biaani-bot

while [[ $# -gt 0 ]]; do
  case "$1" in
    --admin-url)   ADMIN_URL="$2"; shift 2 ;;
    --admin-url=*) ADMIN_URL="${1#*=}"; shift ;;
    --puerto)      PUERTO="$2"; shift 2 ;;
    --puerto=*)    PUERTO="${1#*=}"; shift ;;
    --sin-funnel)  FUNNEL=0; shift ;;
    --sin-modelos) MODELOS=0; shift ;;
    -h|--help)     sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "Opción desconocida: $1 (usa --help)"; exit 2 ;;
  esac
done

paso()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
ok()    { printf '\033[32m[OK]\033[0m %s\n' "$*"; }
aviso() { printf '\033[33m[AVISO]\033[0m %s\n' "$*"; }
error() { printf '\033[31m[ERROR]\033[0m %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] && error "No lo corras como root: el servicio quedaría con User=root. Úsalo con tu usuario (pedirá sudo)."
cd "$REPO"

# ---------- 0. Requisitos ----------
paso "Revisando requisitos"
command -v python3 >/dev/null || error "Falta python3 (sudo apt install python3 python3-venv)"
command -v git >/dev/null     || error "Falta git"
command -v systemctl >/dev/null || error "Este sistema no usa systemd"
[[ -f .env ]] || error "Falta $REPO/.env. Créalo primero (ver README, sección 'Archivo .env')."
ok "python3, git, systemd y .env"

# ---------- 1. Submódulo ----------
paso "Submódulo conocimiento/"
git submodule update --init
ok "conocimiento/ al día"

# ---------- 2. venv ----------
paso "Entorno virtual y dependencias"
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv || error "No se pudo crear .venv (sudo apt install python3-venv)"
fi
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt
ok ".venv con requirements.txt"

env_o_default() {  # lee una variable del .env con python-dotenv (respeta comillas y comentarios)
  .venv/bin/python -c 'import sys; from dotenv import dotenv_values; print(dotenv_values(".env").get(sys.argv[1]) or sys.argv[2])' "$1" "$2"
}

# ---------- 3. Ollama ----------
if [[ $MODELOS -eq 1 ]]; then
  paso "Modelos de Ollama"
  if command -v ollama >/dev/null; then
    for m in "$(env_o_default OLLAMA_MODEL qwen2.5:3b-instruct)" "$(env_o_default EMBED_MODEL qwen3-embedding:0.6b)"; do
      ollama pull "$m" >/dev/null && ok "$m" || aviso "No se pudo descargar $m (¿está corriendo 'ollama serve'?)"
    done
  else
    aviso "No se encontró 'ollama'. Instálalo (https://ollama.com) o pon OLLAMA_HOST en el .env."
  fi
fi

# ---------- 4. Base de datos ----------
paso "Base de datos (python -m app.database.setup)"
setup_args=()
[[ -n "$ADMIN_URL" ]] && setup_args=(--admin-url "$ADMIN_URL")
if ! .venv/bin/python -m app.database.setup "${setup_args[@]}"; then
  error "Falló la base de datos. Si es la primera vez, repite con:
  ./deploy/instalar.sh --admin-url postgresql://postgres:CLAVE_ADMIN@localhost:5432/postgres"
fi

# ---------- 5. Tailscale Funnel ----------
if [[ $FUNNEL -eq 1 ]]; then
  paso "Tailscale Funnel → 127.0.0.1:$PUERTO"
  if ! command -v tailscale >/dev/null; then
    aviso "No está instalado Tailscale: WhatsApp no recibirá mensajes (Telegram sí). https://tailscale.com/download"
  # Si Funnel no está permitido en la tailnet, tailscale imprime un enlace para activarlo y espera.
  elif sudo tailscale funnel --bg "$PUERTO"; then
    ok "Funnel activo (queda guardado en tailscaled y sobrevive reinicios)"
    tailscale funnel status || true
  else
    aviso "No se pudo activar Funnel. Revisa 'tailscale status' y vuelve a correr: sudo tailscale funnel --bg $PUERTO"
  fi
fi

# ---------- 6. Servicio systemd ----------
paso "Servicio systemd $SERVICIO"
# Solo puede haber un proceso con el token de Telegram: avisar si hay un uvicorn manual
if ! systemctl is-active --quiet "$SERVICIO" && command -v ss >/dev/null \
   && ss -ltn "sport = :$PUERTO" | grep -q LISTEN; then
  error "Algo ya escucha en el puerto $PUERTO (¿un uvicorn manual?). Detenlo y vuelve a correr el instalador."
fi

unidad="$(mktemp)"
# La plantilla trae usuario 'biaani', la ruta /home/biaani/projects/chatbot y el puerto 8000
sed -e "s|/home/biaani/projects/chatbot|$REPO|g" \
    -e "s|^User=.*|User=$USUARIO|" \
    -e "s|--port 8000|--port $PUERTO|" \
    deploy/biaani-bot.service > "$unidad"
sudo install -m 644 "$unidad" "/etc/systemd/system/$SERVICIO.service"
rm -f "$unidad"
sudo systemctl daemon-reload
sudo systemctl enable "$SERVICIO" >/dev/null
inicio="$(date '+%Y-%m-%d %H:%M:%S')"
sudo systemctl restart "$SERVICIO"
ok "Instalado en /etc/systemd/system/$SERVICIO.service (usuario $USUARIO, puerto $PUERTO)"

# Repaso nocturno de la memoria (python -m app.memoria a las 3:00)
for u in biaani-memoria.service biaani-memoria.timer; do
  sed -e "s|/home/biaani/projects/chatbot|$REPO|g" -e "s|^User=.*|User=$USUARIO|" \
      "deploy/$u" | sudo tee "/etc/systemd/system/$u" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now biaani-memoria.timer >/dev/null
ok "Resumen nocturno de conversaciones: biaani-memoria.timer (systemctl list-timers biaani-memoria)"

# ---------- 7. Primer arranque ----------
paso "Primer arranque (log de los últimos segundos)"
sleep 8
sudo journalctl -u "$SERVICIO" --since "$inicio" --no-pager -o cat || true
if systemctl is-active --quiet "$SERVICIO"; then
  ok "El servicio está corriendo. En vivo: journalctl -u $SERVICIO -f"
else
  error "El servicio no quedó activo. Revisa: journalctl -u $SERVICIO -n 50"
fi
