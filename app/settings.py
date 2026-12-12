"""
╭──────────────────────────────────────────────────────────────────────╮
│  settings.py · Ajustes en vivo (modelo, temperatura, prompt...)  ⭐   │
╰──────────────────────────────────────────────────────────────────────╯
El archivo más largo y el más delicado: si solo quieres cambiar un valor,
hazlo desde la página o /admin, no aquí.

Ajustes del bot que se cambian EN VIVO, sin reiniciar el servicio.

Una sola fuente: la tabla `bot_ajustes` (versiones). La escriben
- la página web (plataforma → pestaña "Chatbot"), que solo INSERTA versiones, y
- la API `/admin` de este bot (app/admin.py), que también inserta una versión.
El bot usa siempre la versión más reciente; la revisa cada AJUSTES_CADA s.
Sin versiones (o si la base falla) se usan los valores del `.env` / código.

`.env` → secretos e infraestructura (tokens, DATABASE_URL, OLLAMA_HOST por
defecto, EMBED_MODEL, LLM_API_KEY...). Cambiarlos sí requiere reiniciar.

Cómo se evita cortar respuestas:
- Cada mensaje toma una FOTO de los ajustes (`turno()`) al empezar y la usa
  hasta el final. Un cambio solo afecta a los mensajes que llegan después.
- Cambiar parámetros (temperatura, prompt, memoria...) es instantáneo.
- Cambiar de MODELO, MÁQUINA (host) o PROVEEDOR corre antes la autoprueba.
  Mientras tanto los mensajes nuevos esperan (no se pierden) y los que ya se
  estaban contestando terminan con el modelo anterior. Si la autoprueba falla,
  se queda la versión anterior y `GET /admin/estado` dice por qué.
"""
import asyncio
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field, fields, replace
from typing import Literal, Optional

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from app.logs import nivel_llm

load_dotenv()

log = logging.getLogger("biaani.ajustes")

AJUSTES_CADA = float(os.getenv("AJUSTES_CADA", "10"))   # segundos entre lecturas de bot_ajustes
# Cuánto espera un mensaje entrante a que termine la autoprueba antes de
# contestarse de todos modos (con los ajustes que estén activos).
ESPERA_MAX = float(os.getenv("AUTOPRUEBA_ESPERA_MAX", "600"))
# 0 = no correr la autoprueba al arrancar (útil en Windows / depuración rápida)
AUTOPRUEBA_AL_ARRANCAR = os.getenv("AUTOPRUEBA_AL_ARRANCAR", "1") != "0"
# No los edita la página: solo .env
REPEAT_PENALTY = float(os.getenv("LLM_REPEAT_PENALTY", "1.1"))


# ==========================================
# 1. QUÉ SE PUEDE CAMBIAR (mismas claves que la página: plataforma/app/ajustes_bot.py)
# ==========================================
@dataclass(frozen=True)
class Config:
    """Foto inmutable de los ajustes. Nadie la modifica: se reemplaza entera."""
    piloto_automatico: bool
    proveedor: str          # ollama · openai (cualquier API compatible)
    host: str               # vacío = OLLAMA_HOST del .env
    modelo: str
    temperatura: float
    top_p: float
    num_ctx: int
    num_predict: int
    keep_alive: str
    historial: int
    rag_top_k: int
    rag_max_dist: float
    system_prompt: str
    # Lo demás no se edita en la página
    repeat_penalty: float = REPEAT_PENALTY
    log_llm: int = field(default_factory=nivel_llm)   # --debug / LOG_LLM
    # Lo decide la autoprueba con app/verificar_modelo.py:
    # api = think=False · api+texto = además /no_think (Qwen3) · texto · ninguno
    modo_thinking: str = "api"
    version: Optional[int] = None   # id en bot_ajustes (None = valores del .env)


class CambiosConfig(BaseModel):
    """Lo que acepta PATCH /admin/config. Mismos rangos que la página."""
    model_config = ConfigDict(extra="forbid")

    piloto_automatico: Optional[bool] = None
    proveedor: Optional[Literal["ollama", "openai"]] = None
    host: Optional[str] = Field(None, max_length=200, pattern=r"^$|^https?://[\w.\-:\[\]]+(/[\w.\-/]*)?$")
    modelo: Optional[str] = Field(None, min_length=1, max_length=200)
    temperatura: Optional[float] = Field(None, ge=0, le=2)
    top_p: Optional[float] = Field(None, ge=0.05, le=1)
    num_ctx: Optional[int] = Field(None, ge=1024, le=32768)
    num_predict: Optional[int] = Field(None, ge=50, le=2000)
    keep_alive: Optional[str] = Field(None, pattern=r"^-?\d+[smh]?$")
    historial: Optional[int] = Field(None, ge=2, le=50)
    rag_top_k: Optional[int] = Field(None, ge=1, le=10)
    rag_max_dist: Optional[float] = Field(None, ge=0.1, le=2)
    system_prompt: Optional[str] = Field(None, min_length=50, max_length=8000)


EDITABLES = tuple(CambiosConfig.model_fields)
# Si cambia alguno de estos, hay que probar el modelo antes de usarlo
REQUIEREN_PRUEBA = ("proveedor", "host", "modelo")


def defaults() -> Config:
    """Lo que había antes del panel: variables del .env y valores del código."""
    from app.llm import SYSTEM_PROMPT
    return Config(
        piloto_automatico=True,
        proveedor=os.getenv("LLM_PROVEEDOR", "ollama"),
        host=os.getenv("OLLAMA_HOST", ""),
        modelo=os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct"),
        temperatura=float(os.getenv("LLM_TEMPERATURE", "0.2")),
        top_p=float(os.getenv("LLM_TOP_P", "0.9")),
        num_ctx=int(os.getenv("LLM_NUM_CTX", "6144")),
        # Holgura para no cortar a media frase; la brevedad la pide el prompt
        num_predict=int(os.getenv("LLM_NUM_PREDICT", "300")),
        keep_alive=os.getenv("OLLAMA_KEEP_ALIVE", "30m"),
        historial=int(os.getenv("MAX_HISTORY_MESSAGES", "10")),
        rag_top_k=int(os.getenv("RAG_TOP_K", "3")),
        rag_max_dist=float(os.getenv("RAG_MAX_DIST", "1.0")),
        system_prompt=SYSTEM_PROMPT,
    )


def de_version(datos: dict, version: Optional[int]) -> Config:
    """Ajustes de una fila de bot_ajustes sobre los defaults (vacíos/null = default)."""
    limpios = {k: v for k, v in (datos or {}).items() if k in EDITABLES and v not in (None, "")}
    return replace(defaults(), **limpios, version=version)


def requiere_prueba(a: Config, b: Config) -> bool:
    return any(getattr(a, k) != getattr(b, k) for k in REQUIEREN_PRUEBA)


# ==========================================
# 2. ESTADO EN MEMORIA
# ==========================================
_actual: Config | None = None
_listo: asyncio.Event | None = None
_lock: asyncio.Lock | None = None
_en_curso = 0                  # mensajes contestándose en este momento
_rechazada: Optional[int] = None   # versión cuya autoprueba falló (no se reintenta sola)

estado: dict = {
    "estado": "arrancando",    # arrancando · probando · listo · error
    "detalle": "",
    "desde": time.time(),
    "version_activa": None,
    "version_rechazada": None,
    "modelo_en_prueba": None,
    "ultima_autoprueba": None,
}


def actual() -> Config:
    """La foto vigente. Llamarla UNA vez por mensaje y pasarla hacia abajo."""
    global _actual
    if _actual is None:          # p. ej. el chat de consola (app.main), sin Postgres
        _actual = defaults()
    return _actual


def _activar(cfg: Config):
    global _actual
    _actual = cfg
    estado["version_activa"] = cfg.version


def _poner_estado(nombre: str, detalle: str = "", modelo_en_prueba: str | None = None):
    estado.update(estado=nombre, detalle=detalle, desde=time.time(),
                  modelo_en_prueba=modelo_en_prueba)


def _eventos():
    global _listo, _lock
    if _listo is None:
        _listo = asyncio.Event()
        _lock = asyncio.Lock()
    return _listo, _lock


def ocupado() -> bool:
    return _eventos()[1].locked()


# ==========================================
# 3. ESPERA DE MENSAJES DURANTE LA AUTOPRUEBA
# ==========================================
class turno:
    """
    Uso en conversation.py:
        async with settings.turno() as cfg:
            ...  # cfg es la foto que se usa en todo el mensaje
    Si hay una autoprueba en curso, espera (hasta AUTOPRUEBA_ESPERA_MAX).
    """
    async def __aenter__(self) -> Config:
        global _en_curso
        listo, _ = _eventos()
        if not listo.is_set():
            log.info("Mensaje en espera: %s (%s)", estado["estado"], estado["detalle"] or "autoprueba")
            t0 = time.perf_counter()
            try:
                await asyncio.wait_for(listo.wait(), ESPERA_MAX)
                log.info("Mensaje liberado tras %.0f s de espera.", time.perf_counter() - t0)
            except asyncio.TimeoutError:
                log.warning("La autoprueba tarda más de %.0f s; se contesta con los ajustes activos.", ESPERA_MAX)
        _en_curso += 1
        return actual()

    async def __aexit__(self, *exc):
        global _en_curso
        _en_curso -= 1
        return False


async def _esperar_en_curso(limite: float = 180):
    """Deja terminar las respuestas que ya empezaron (con el modelo anterior)."""
    t0 = time.perf_counter()
    while _en_curso > 0 and time.perf_counter() - t0 < limite:
        await asyncio.sleep(0.5)
    if _en_curso:
        log.warning("Siguen %d respuestas en curso tras %.0f s; la autoprueba empieza igual.",
                    _en_curso, limite)


# ==========================================
# 4. POSTGRES
# ==========================================
async def _ultima_version():
    from app.database.connection import get_pool
    fila = await get_pool().fetchrow("SELECT id, datos FROM bot_ajustes ORDER BY id DESC LIMIT 1")
    if not fila:
        return None, {}
    datos = fila["datos"] if isinstance(fila["datos"], dict) else json.loads(fila["datos"])
    return fila["id"], datos


async def guardar_version(datos: dict, autor: str) -> int:
    """Inserta una versión nueva en bot_ajustes (como lo hace la página)."""
    from app.database.connection import get_pool
    return await get_pool().fetchval(
        "INSERT INTO bot_ajustes (datos, autor) VALUES ($1::jsonb, $2) RETURNING id",
        json.dumps(datos, ensure_ascii=False), autor)


async def _guardar_autoprueba(resultado: dict, motivo: str):
    from app.database.connection import get_pool
    try:
        await get_pool().execute(
            "INSERT INTO bot_autopruebas (modelo, ok, motivo, detalle) VALUES ($1, $2, $3, $4::jsonb)",
            resultado["modelo"], resultado["ok"], motivo,
            json.dumps(resultado, ensure_ascii=False, default=str))
    except Exception as e:
        log.warning("No se pudo guardar la autoprueba: %r", e)


def editables(cfg: Config) -> dict:
    return {k: getattr(cfg, k) for k in EDITABLES}


def vista(cfg: Config | None = None) -> dict:
    """Para la API: valor efectivo y default de cada ajuste."""
    cfg = cfg or actual()
    base = defaults()
    datos = {k: {"valor": getattr(cfg, k), "default": getattr(base, k)} for k in EDITABLES}
    datos["modo_thinking"] = {"valor": cfg.modo_thinking, "default": "api"}
    datos["version"] = {"valor": cfg.version, "default": None}
    return datos


# ==========================================
# 5. ARRANQUE Y REVISIÓN PERIÓDICA
# ==========================================
async def cargar():
    """Lee la última versión y lanza (en segundo plano) la autoprueba y la revisión periódica."""
    listo, _ = _eventos()
    try:
        vid, datos = await _ultima_version()
    except Exception as e:
        log.warning("No se pudo leer bot_ajustes (%r); uso los valores del .env.", e)
        vid, datos = None, {}
    _activar(de_version(datos, vid))
    cfg = actual()
    log.info("Ajustes: versión %s · %s %s%s", vid or "(.env)", cfg.proveedor, cfg.modelo,
             f" en {cfg.host}" if cfg.host else "")

    tareas = [asyncio.create_task(_revisar_cada(), name="ajustes-revisar")]
    if not AUTOPRUEBA_AL_ARRANCAR:
        log.info("AUTOPRUEBA_AL_ARRANCAR=0: se contesta sin probar el modelo.")
        _poner_estado("listo", "sin autoprueba")
        listo.set()
    else:
        tareas.append(asyncio.create_task(_probar_y_activar(cfg, "arranque", inicial=True),
                                          name="autoprueba-arranque"))
    return tareas


async def _revisar_cada():
    """Cada AJUSTES_CADA s mira si la página (o /admin) guardó una versión nueva."""
    while True:
        await asyncio.sleep(AJUSTES_CADA)
        try:
            await revisar_version()
        except Exception as e:
            log.warning("No se pudo revisar bot_ajustes (%s); sigo con la versión %s.",
                        e.__class__.__name__, actual().version)


async def revisar_version(autor: str = "página") -> dict:
    """Aplica la versión más reciente si es nueva. Devuelve qué pasó."""
    global _rechazada
    if ocupado():
        return {"aplicado": False, "autoprueba": "en curso"}
    vid, datos = await _ultima_version()
    if vid == actual().version or (vid is not None and vid == _rechazada):
        return {"aplicado": False, "autoprueba": None}
    nuevo = de_version(datos, vid)
    if not requiere_prueba(actual(), nuevo):
        cambios = [k for k in EDITABLES if getattr(nuevo, k) != getattr(actual(), k)]
        _activar(replace(nuevo, modo_thinking=actual().modo_thinking))
        if estado["estado"] == "error" and estado["version_rechazada"]:
            # Una versión más nueva reemplaza a la que falló: ya no hay nada pendiente
            _rechazada = estado["version_rechazada"] = None
            _poner_estado("listo", f"versión {vid} aplicada")
        log.info("Ajustes: versión %s (%s) aplicada al instante: %s", vid, autor,
                 ", ".join(cambios) or "sin cambios")
        return {"aplicado": True, "autoprueba": None, "version": vid}
    asyncio.create_task(_probar_y_activar(nuevo, f"versión {vid} ({autor})"), name="autoprueba-cambio")
    # Para que una segunda llamada inmediata no lance otra prueba de la misma versión
    await asyncio.sleep(0)
    return {"aplicado": False, "autoprueba": "en curso", "version": vid, "modelo": nuevo.modelo}


async def reprobar() -> dict:
    """POST /admin/autoprueba: vuelve a probar los ajustes activos (p. ej. tras actualizar Ollama)."""
    if ocupado():
        raise CambioEnCurso(estado["detalle"] or "autoprueba en curso")
    asyncio.create_task(_probar_y_activar(actual(), "manual"), name="autoprueba-manual")
    await asyncio.sleep(0)
    return {"autoprueba": "en curso", "modelo": actual().modelo}


async def _probar_y_activar(candidato: Config, motivo: str, inicial: bool = False):
    global _rechazada
    listo, lock = _eventos()
    anterior = actual()
    async with lock:
        listo.clear()   # desde aquí los mensajes nuevos esperan
        try:
            _poner_estado("probando", f"{motivo}: terminando respuestas en curso", candidato.modelo)
            log.info("Autoprueba (%s) con %s. Mensajes nuevos en espera.", motivo, candidato.modelo)
            if not inicial:
                await _esperar_en_curso()
                if anterior.proveedor == "ollama" and requiere_prueba(anterior, candidato):
                    # Libera la VRAM del modelo anterior para que la prueba mida lo real
                    await asyncio.to_thread(descargar_modelo, anterior)
            _poner_estado("probando", motivo, candidato.modelo)
            resultado = await asyncio.to_thread(autoprueba, candidato)
            estado["ultima_autoprueba"] = resultado
            await _guardar_autoprueba(resultado, motivo)

            if resultado["ok"]:
                _activar(replace(candidato, modo_thinking=resultado["modo_thinking"] or "api"))
                _rechazada = None
                estado["version_rechazada"] = None
                _poner_estado("listo", f"{candidato.modelo} probado ({motivo})")
                log.info("Autoprueba OK: %s en %.0f s (modo de thinking: %s).",
                         candidato.modelo, resultado["segundos"], resultado["modo_thinking"])
            else:
                log.error("Autoprueba FALLÓ con %s: %s", candidato.modelo, resultado["error"])
                if inicial or candidato.version == anterior.version:
                    # Arranque o prueba manual: no hay "anterior" mejor; se contesta igual
                    _poner_estado("error", resultado["error"])
                else:
                    _rechazada = candidato.version
                    estado["version_rechazada"] = candidato.version
                    _poner_estado("error", f"La versión {candidato.version} ({candidato.modelo}) no pasó "
                                           f"la autoprueba; sigue la {anterior.version or '(.env)'} con "
                                           f"{anterior.modelo}. {resultado['error']}")
        except Exception as e:  # nunca dejar los mensajes esperando para siempre
            log.exception("Error en la autoprueba")
            _poner_estado("error", f"{e!r}; sigue {anterior.modelo}")
        finally:
            listo.set()


class CambioEnCurso(Exception):
    pass


# ==========================================
# 6. AUTOPRUEBA (corre en un hilo; usa el cliente síncrono de Ollama)
# ==========================================
_RE_THINK = re.compile(r"<think>.*?(</think>|$)", re.DOTALL | re.IGNORECASE)


def tiene_thinking(response) -> bool:
    msg = response.get("message") or {}
    return bool((msg.get("thinking") or "").strip()) or "<think>" in (msg.get("content") or "").lower()


def quitar_thinking(texto: str) -> str:
    return _RE_THINK.sub("", texto).strip()


def descargar_modelo(cfg: Config):
    from app.llm import cliente_de
    try:
        cliente_de(cfg.host).generate(model=cfg.modelo, prompt="", keep_alive=0)
        log.info("Modelo %s descargado de la VRAM.", cfg.modelo)
    except Exception as e:
        log.debug("No se pudo descargar %s: %r", cfg.modelo, e)


def autoprueba(cfg: Config) -> dict:
    """
    Ollama:
    1. El modelo existe en esa máquina (si no: 'ollama pull ...').
    2. Carga en VRAM (mide cuánto tarda).
    3. verificar_modelo.verificar(): pregunta trivial en cada modo
       (api → api+texto → texto → ninguno); se usa el primero sin thinking.
    4. Dos preguntas reales con el prompt y el RAG de verdad.
    Proveedor openai: solo el paso 4 (la API no tiene think ni VRAM que medir).
    """
    from app.llm import cliente_de, generate_response_detalle
    t_inicio = time.perf_counter()
    r = {"ok": False, "modelo": cfg.modelo, "proveedor": cfg.proveedor, "host": cfg.host,
         "version": cfg.version, "fecha": time.strftime("%Y-%m-%d %H:%M:%S"), "capacidades": None,
         "modo_thinking": None, "pruebas": [], "error": "", "segundos": 0}

    def anotar(p):
        r["pruebas"].append(p)
        log.info("autoprueba · %-22s %s %.1f s %s", p["nombre"], "OK " if p["ok"] else "MAL",
                 p["segundos"] or 0, p["nota"])

    def fallar(msg):
        r["error"] = msg
        r["segundos"] = round(time.perf_counter() - t_inicio, 1)
        return r

    if cfg.proveedor == "ollama":
        cliente = cliente_de(cfg.host)
        donde = cfg.host or os.getenv("OLLAMA_HOST") or "localhost:11434"
        # 1. ¿Existe?
        try:
            info = cliente.show(cfg.modelo)
            r["capacidades"] = list(info.get("capabilities") or [])
        except Exception as e:
            if getattr(e, "status_code", None) == 404:
                return fallar(f"El modelo {cfg.modelo} no está descargado en {donde}: ollama pull {cfg.modelo}")
            return fallar(f"Ollama no responde en {donde} ({e!r})")
        log.info("autoprueba · %s · capacidades: %s", cfg.modelo, ", ".join(r["capacidades"]) or "?")

        # 2. Carga
        t0 = time.perf_counter()
        try:
            resp = cliente.chat(model=cfg.modelo, think=False, keep_alive=cfg.keep_alive,
                                messages=[{"role": "user", "content": "Hola"}],
                                options={"temperature": 0, "num_ctx": cfg.num_ctx, "num_predict": 8})
        except Exception as e:
            return fallar(f"No se pudo cargar {cfg.modelo}: {e!r}")
        anotar({"nombre": "carga", "ok": True, "segundos": round(time.perf_counter() - t0, 2),
                "nota": f"carga en VRAM {(resp.get('load_duration') or 0) / 1e9:.1f} s"})

        # 3. Thinking apagado: misma prueba que el benchmark (app/verificar_modelo.py)
        from app import verificar_modelo
        try:
            v = verificar_modelo.verificar(cfg.modelo, cliente=cliente)
        except Exception as e:
            return fallar(f"Falló la prueba de thinking: {e!r}")
        for modo, res in v["modos"].items():
            nota = res.get("error") or ("sin thinking" if res["ok"] else "PIENSA: " + "; ".join(res["motivos"]))
            if res.get("respuesta") and not res.get("correcta"):
                nota += f"; respuesta inesperada: {res['respuesta'][:60]!r}"
            anotar({"nombre": f"thinking · {modo}", "ok": bool(res.get("ok")),
                    "segundos": res.get("segundos", 0), "nota": nota, "tokens_salida": res.get("tokens")})
        if not v["recomendado"]:
            return fallar(f"{cfg.modelo} piensa en todos los modos (think=false, /no_think). "
                          "Probablemente es una variante 'thinking' (que no se puede apagar): "
                          "usa una variante instruct.")
        r["modo_thinking"] = v["recomendado"]
        log.info("autoprueba · modo de thinking elegido: %s", v["recomendado"])
    else:
        r["modo_thinking"] = "ninguno"

    # 4. Preguntas reales (prompt + RAG + historial vacío)
    cfg_prueba = replace(cfg, modo_thinking=r["modo_thinking"], log_llm=0)
    for texto in ("Hola, ¿qué talleres tienen?", "¿Cuánto cuesta y qué horarios hay?"):
        t0 = time.perf_counter()
        try:
            from app import rag
            contexto = rag.buscar(texto, cfg.rag_top_k, cfg.rag_max_dist)
        except Exception as e:
            log.warning("autoprueba · RAG no disponible (%r); se prueba sin contexto.", e)
            contexto = None
        try:
            respuesta, resp = generate_response_detalle(
                [{"role": "user", "content": texto}], company_context=contexto, cfg=cfg_prueba)
        except Exception as e:
            return fallar(f"Falló una respuesta real: {e!r}")
        ok = bool(respuesta) and not tiene_thinking(resp)
        anotar({"nombre": f"real: {texto[:20]}", "ok": ok, "segundos": round(time.perf_counter() - t0, 2),
                "nota": respuesta[:120]} | _metricas(resp))
        if not ok:
            return fallar(f"Respuesta real vacía o con thinking: {respuesta[:100]!r}")

    r["ok"] = True
    r["segundos"] = round(time.perf_counter() - t_inicio, 1)
    return r


def _metricas(resp) -> dict:
    ev, evd = resp.get("eval_count") or 0, resp.get("eval_duration") or 0
    return {
        "tokens_entrada": resp.get("prompt_eval_count"),
        "tokens_salida": ev,
        "tokens_por_s": round(ev / (evd / 1e9), 1) if evd else None,
    }


def como_dict(cfg: Config) -> dict:
    return {f.name: getattr(cfg, f.name) for f in fields(cfg)}
