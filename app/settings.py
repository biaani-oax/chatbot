"""
Configuración que se cambia EN VIVO, sin reiniciar el servicio.

Reparto:
- `.env`  → secretos e infraestructura (tokens, DATABASE_URL, OLLAMA_HOST,
            EMBED_MODEL...). Cambiarlos sí requiere reiniciar.
- Postgres (tabla bot_config) → lo que se ajusta desde la página de admin:
            modelo de Ollama, temperatura, prompt del sistema, historial, RAG...
            En la tabla solo se guardan los valores que cambiaste; lo demás
            sale de los defaults (del .env si existe la variable, si no del código).

Cómo se evita cortar respuestas:
- Cada mensaje toma una FOTO de la configuración (`actual()`) al empezar y la
  usa hasta el final. Un cambio solo afecta a los mensajes que llegan después.
- Cambiar parámetros (temperatura, prompt...) es instantáneo.
- Cambiar de MODELO corre antes la autoprueba con el modelo nuevo. Mientras
  tanto los mensajes nuevos esperan (no se pierden) y los que ya se estaban
  contestando terminan con el modelo anterior. Si la autoprueba falla, se
  queda el modelo anterior y la página de admin ve el error.
"""
import asyncio
import json
import logging
import os
import re
import time
from dataclasses import dataclass, fields, replace
from typing import Optional

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

load_dotenv()

log = logging.getLogger("biaani.config")

# Cuánto espera un mensaje entrante a que termine la autoprueba antes de
# contestarse de todos modos (con el modelo que esté activo).
ESPERA_MAX = float(os.getenv("AUTOPRUEBA_ESPERA_MAX", "600"))
# 0 = no correr la autoprueba al arrancar (útil en Windows / depuración rápida)
AUTOPRUEBA_AL_ARRANCAR = os.getenv("AUTOPRUEBA_AL_ARRANCAR", "1") != "0"


# ==========================================
# 1. QUÉ SE PUEDE CAMBIAR
# ==========================================
@dataclass(frozen=True)
class Config:
    """Foto inmutable de la configuración. Nadie la modifica: se reemplaza entera."""
    ollama_model: str
    temperature: float
    top_p: float
    repeat_penalty: float
    num_ctx: int
    num_predict: int
    keep_alive: str
    system_prompt: str
    max_history_messages: int
    rag_top_k: int
    rag_max_dist: float
    log_llm: int
    # No se edita: lo decide la autoprueba. True si el modelo solo deja de
    # "pensar" con el interruptor /no_think de Qwen3 en el prompt.
    no_think_en_prompt: bool = False


class CambiosConfig(BaseModel):
    """Lo que acepta PATCH /admin/config. Todo opcional; lo que no mandes no cambia."""
    model_config = ConfigDict(extra="forbid")

    ollama_model: Optional[str] = Field(None, min_length=1, max_length=200,
                                        description="Nombre exacto en Ollama, p. ej. qwen3:4b")
    temperature: Optional[float] = Field(None, ge=0, le=2)
    top_p: Optional[float] = Field(None, gt=0, le=1)
    repeat_penalty: Optional[float] = Field(None, ge=0.5, le=2)
    num_ctx: Optional[int] = Field(None, ge=512, le=131072, description="Ventana de contexto (tokens)")
    num_predict: Optional[int] = Field(None, ge=16, le=4096, description="Máximo de tokens de respuesta")
    keep_alive: Optional[str] = Field(None, pattern=r"^-?\d+[smh]?$",
                                      description="Tiempo en VRAM sin mensajes: 30m, 2h, -1 (siempre)")
    system_prompt: Optional[str] = Field(None, min_length=20, max_length=20000)
    max_history_messages: Optional[int] = Field(None, ge=1, le=100,
                                                description="Incluye el mensaje actual")
    rag_top_k: Optional[int] = Field(None, ge=0, le=20)
    rag_max_dist: Optional[float] = Field(None, ge=0, le=2)
    log_llm: Optional[int] = Field(None, ge=0, le=2)


EDITABLES = tuple(CambiosConfig.model_fields)


def defaults() -> Config:
    """Valores de fábrica: variable del .env si existe, si no el del código."""
    from app.llm import SYSTEM_PROMPT
    return Config(
        ollama_model=os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct"),
        temperature=float(os.getenv("LLM_TEMPERATURE", "0.2")),
        top_p=float(os.getenv("LLM_TOP_P", "0.9")),
        repeat_penalty=float(os.getenv("LLM_REPEAT_PENALTY", "1.1")),
        num_ctx=int(os.getenv("LLM_NUM_CTX", "6144")),
        # Holgura para no cortar a media frase; la brevedad la pide el prompt
        num_predict=int(os.getenv("LLM_NUM_PREDICT", "300")),
        keep_alive=os.getenv("OLLAMA_KEEP_ALIVE", "30m"),
        system_prompt=SYSTEM_PROMPT,
        max_history_messages=int(os.getenv("MAX_HISTORY_MESSAGES", "10")),
        rag_top_k=int(os.getenv("RAG_TOP_K", "3")),
        rag_max_dist=float(os.getenv("RAG_MAX_DIST", "1.0")),
        log_llm=int(os.getenv("LOG_LLM", "1")),
    )


# ==========================================
# 2. ESTADO EN MEMORIA
# ==========================================
_actual: Config | None = None
_overrides: dict = {}          # lo que está guardado en bot_config
_listo: asyncio.Event | None = None
_lock: asyncio.Lock | None = None
_en_curso = 0                  # mensajes contestándose en este momento

estado: dict = {
    "estado": "arrancando",    # arrancando · probando · listo · error
    "detalle": "",
    "desde": time.time(),
    "modelo_en_prueba": None,
    "ultima_autoprueba": None,
}


def actual() -> Config:
    """La foto vigente. Llamarla UNA vez por mensaje y pasarla hacia abajo."""
    global _actual
    if _actual is None:          # p. ej. el chat de consola (app.main), sin Postgres
        _actual = defaults()
    return _actual


def _poner_estado(nombre: str, detalle: str = "", modelo_en_prueba: str | None = None):
    estado.update(estado=nombre, detalle=detalle, desde=time.time(),
                  modelo_en_prueba=modelo_en_prueba)


def _eventos():
    global _listo, _lock
    if _listo is None:
        _listo = asyncio.Event()
        _lock = asyncio.Lock()
    return _listo, _lock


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
                log.warning("La autoprueba tarda más de %.0f s; se contesta con el modelo activo.", ESPERA_MAX)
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
async def _leer_overrides(conn) -> dict:
    rows = await conn.fetch("SELECT clave, valor FROM bot_config")
    datos = {r["clave"]: json.loads(r["valor"]) for r in rows}
    desconocidas = set(datos) - set(EDITABLES)
    if desconocidas:
        log.warning("Claves en bot_config que ya no existen (se ignoran): %s", ", ".join(desconocidas))
    return {k: v for k, v in datos.items() if k in EDITABLES}


async def _historial(conn, evento: str, detalle: dict, autor: str | None):
    await conn.execute(
        "INSERT INTO bot_config_historial (evento, detalle, autor) VALUES ($1, $2::jsonb, $3)",
        evento, json.dumps(detalle, ensure_ascii=False, default=str), autor,
    )


def _combinar(overrides: dict, no_think_en_prompt: bool = False) -> Config:
    return replace(defaults(), **overrides, no_think_en_prompt=no_think_en_prompt)


def vista(cfg: Config | None = None) -> dict:
    """Para la API: valor efectivo, default y si viene de la base."""
    cfg = cfg or actual()
    base = defaults()
    return {
        k: {
            "valor": getattr(cfg, k),
            "default": getattr(base, k),
            "personalizado": k in _overrides,
        }
        for k in EDITABLES
    } | {"no_think_en_prompt": {"valor": cfg.no_think_en_prompt, "default": False,
                                "personalizado": False}}


# ==========================================
# 5. ARRANQUE
# ==========================================
async def cargar():
    """Lee bot_config y lanza la autoprueba en segundo plano (no bloquea el arranque)."""
    global _actual, _overrides
    from app.database.connection import get_pool
    listo, _ = _eventos()

    async with get_pool().acquire() as conn:
        _overrides = await _leer_overrides(conn)
    _actual = _combinar(_overrides)
    log.info("Configuración: modelo %s · %d valores personalizados desde la base (%s)",
             _actual.ollama_model, len(_overrides), ", ".join(_overrides) or "ninguno")

    if not AUTOPRUEBA_AL_ARRANCAR:
        log.info("AUTOPRUEBA_AL_ARRANCAR=0: se contesta sin probar el modelo.")
        _poner_estado("listo", "sin autoprueba")
        listo.set()
        return None
    return asyncio.create_task(_autoprueba_de_arranque(), name="autoprueba-arranque")


async def _autoprueba_de_arranque():
    listo, lock = _eventos()
    async with lock:
        cfg = actual()
        try:
            _poner_estado("probando", "arranque", cfg.ollama_model)
            resultado = await asyncio.to_thread(autoprueba, cfg)
            await _cerrar_autoprueba(cfg, resultado, "arranque", None)
        except Exception as e:
            log.exception("Error en la autoprueba de arranque")
            _poner_estado("error", f"{e!r}")
        finally:
            listo.set()   # aunque falle, no dejar los mensajes esperando para siempre


async def _cerrar_autoprueba(cfg: Config, resultado: dict, motivo: str, autor: str | None) -> bool:
    """Guarda el resultado; si pasó, activa cfg. Devuelve si pasó."""
    global _actual
    from app.database.connection import get_pool
    estado["ultima_autoprueba"] = resultado
    async with get_pool().acquire() as conn:
        await _historial(conn, "autoprueba", resultado | {"motivo": motivo}, autor)

    if resultado["ok"]:
        _actual = replace(cfg, no_think_en_prompt=resultado["no_think_en_prompt"])
        _poner_estado("listo", f"{cfg.ollama_model} probado ({motivo})")
        log.info("Autoprueba OK: %s en %.0f s.", cfg.ollama_model, resultado["segundos"])
    else:
        _poner_estado("error", resultado["error"])
        log.error("Autoprueba FALLÓ con %s: %s", cfg.ollama_model, resultado["error"])
    return resultado["ok"]


# ==========================================
# 6. CAMBIOS DESDE LA PÁGINA DE ADMIN
# ==========================================
async def actualizar(cambios: dict, autor: str | None = None, restablecer: list[str] = ()) -> dict:
    """
    Aplica cambios (ya validados con CambiosConfig) y/o regresa claves a su default.
    - Sin cambio de modelo: se aplica al instante.
    - Con cambio de modelo: devuelve {"autoprueba": "en curso"} y la corre en
      segundo plano; los cambios se guardan solo si el modelo nuevo pasa.
    """
    listo, lock = _eventos()
    if lock.locked():
        raise CambioEnCurso(estado["detalle"] or "autoprueba en curso")

    nuevos = {k: v for k, v in _overrides.items() if k not in restablecer} | cambios
    candidato = _combinar(nuevos)
    cambia_modelo = candidato.ollama_model != actual().ollama_model

    if not cambia_modelo:
        await _guardar(nuevos, cambios, restablecer, autor)
        global _actual
        _actual = replace(candidato, no_think_en_prompt=actual().no_think_en_prompt)
        log.info("Configuración cambiada por %s: %s", autor or "?", _resumen(cambios, restablecer))
        return {"aplicado": True, "autoprueba": None}

    asyncio.create_task(_cambiar_modelo(candidato, nuevos, cambios, restablecer, autor),
                        name="autoprueba-cambio")
    return {"aplicado": False, "autoprueba": "en curso", "modelo": candidato.ollama_model}


async def reprobar(autor: str | None = None) -> dict:
    """POST /admin/autoprueba: vuelve a probar el modelo activo (p. ej. tras actualizar Ollama)."""
    _, lock = _eventos()
    if lock.locked():
        raise CambioEnCurso(estado["detalle"] or "autoprueba en curso")
    asyncio.create_task(_cambiar_modelo(actual(), dict(_overrides), {}, [], autor, solo_prueba=True),
                        name="autoprueba-manual")
    return {"autoprueba": "en curso", "modelo": actual().ollama_model}


async def _cambiar_modelo(candidato: Config, nuevos: dict, cambios: dict, restablecer,
                          autor, solo_prueba: bool = False):
    listo, lock = _eventos()
    anterior = actual()
    async with lock:
        listo.clear()   # desde aquí los mensajes nuevos esperan
        try:
            motivo = "manual" if solo_prueba else f"cambio {anterior.ollama_model} → {candidato.ollama_model}"
            _poner_estado("probando", f"{motivo}: terminando respuestas en curso", candidato.ollama_model)
            log.info("Autoprueba (%s) pedida por %s. Mensajes nuevos en espera.", motivo, autor or "?")
            await _esperar_en_curso()

            if not solo_prueba:
                # Libera la VRAM del modelo anterior para que la prueba mida lo real
                await asyncio.to_thread(descargar_modelo, anterior.ollama_model)
            _poner_estado("probando", motivo, candidato.ollama_model)
            resultado = await asyncio.to_thread(autoprueba, candidato)
            ok = await _cerrar_autoprueba(candidato, resultado, motivo, autor)

            if ok and not solo_prueba:
                await _guardar(nuevos, cambios, restablecer, autor)
                log.info("Configuración cambiada por %s: %s", autor or "?", _resumen(cambios, restablecer))
            elif not ok and not solo_prueba:
                # Se queda el anterior; el estado "error" lo ve la página de admin
                estado["detalle"] = (f"{candidato.ollama_model} no pasó la autoprueba; "
                                     f"sigue {anterior.ollama_model}. {resultado['error']}")
        except Exception as e:  # nunca dejar los mensajes esperando para siempre
            log.exception("Error en la autoprueba")
            _poner_estado("error", f"{e!r}; sigue {anterior.ollama_model}")
        finally:
            listo.set()


async def _guardar(nuevos: dict, cambios: dict, restablecer, autor):
    global _overrides
    from app.database.connection import get_pool
    async with get_pool().acquire() as conn:
        async with conn.transaction():
            for clave in restablecer:
                await conn.execute("DELETE FROM bot_config WHERE clave = $1", clave)
            for clave, valor in cambios.items():
                await conn.execute(
                    """INSERT INTO bot_config (clave, valor, updated_by) VALUES ($1, $2::jsonb, $3)
                       ON CONFLICT (clave) DO UPDATE
                       SET valor = EXCLUDED.valor, updated_by = EXCLUDED.updated_by, updated_at = NOW()""",
                    clave, json.dumps(valor, ensure_ascii=False), autor,
                )
            antes = {k: _overrides.get(k) for k in list(cambios) + list(restablecer)}
            await _historial(conn, "cambio", {"antes": antes, "despues": cambios,
                                              "restablecidos": list(restablecer)}, autor)
    _overrides = nuevos


def _resumen(cambios: dict, restablecer) -> str:
    partes = [f"{k}={'(texto de ' + str(len(v)) + ' chars)' if k == 'system_prompt' else v}"
              for k, v in cambios.items()]
    partes += [f"{k}=default" for k in restablecer]
    return ", ".join(partes) or "nada"


class CambioEnCurso(Exception):
    pass


# ==========================================
# 7. AUTOPRUEBA (corre en un hilo; usa el cliente síncrono de Ollama)
# ==========================================
_RE_THINK = re.compile(r"<think>.*?(</think>|$)", re.DOTALL | re.IGNORECASE)


def tiene_thinking(response) -> bool:
    msg = response["message"]
    return bool((msg.get("thinking") or "").strip()) or "<think>" in (msg.get("content") or "").lower()


def quitar_thinking(texto: str) -> str:
    return _RE_THINK.sub("", texto).strip()


def descargar_modelo(modelo: str):
    from app.llm import cliente
    try:
        cliente.generate(model=modelo, prompt="", keep_alive=0)
        log.info("Modelo %s descargado de la VRAM.", modelo)
    except Exception as e:
        log.debug("No se pudo descargar %s: %r", modelo, e)


def autoprueba(cfg: Config) -> dict:
    """
    1. El modelo existe en Ollama (si no: 'ollama pull ...').
    2. Carga en VRAM (mide cuánto tarda).
    3. Con think=False, una pregunta que invita a razonar NO debe traer
       thinking ni <think>. Si lo trae, se reintenta con /no_think en el
       prompt (interruptor de Qwen3); si así sí funciona, se usa siempre.
    4. Dos preguntas reales de Biaani con el prompt y el RAG de verdad:
       respuesta no vacía, sin <think>, y tiempos/tokens por segundo.
    """
    from app.llm import cliente, generate_response_detalle
    t_inicio = time.perf_counter()
    r = {"ok": False, "modelo": cfg.ollama_model, "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
         "capacidades": None, "no_think_en_prompt": False, "pruebas": [], "error": "", "segundos": 0}

    def prueba(nombre, ok, segundos, resp=None, nota=""):
        p = {"nombre": nombre, "ok": ok, "segundos": round(segundos, 2), "nota": nota}
        if resp is not None:
            p |= _metricas(resp)
        r["pruebas"].append(p)
        log.info("autoprueba · %-22s %s %.1f s %s", nombre, "OK " if ok else "MAL", segundos, nota)
        return ok

    def fallar(msg):
        r["error"] = msg
        r["segundos"] = round(time.perf_counter() - t_inicio, 1)
        return r

    # 1. ¿Existe?
    try:
        info = cliente.show(cfg.ollama_model)
        r["capacidades"] = list(info.get("capabilities") or [])
    except Exception as e:
        if getattr(e, "status_code", None) == 404:
            return fallar(f"El modelo {cfg.ollama_model} no está descargado: ollama pull {cfg.ollama_model}")
        return fallar(f"Ollama no responde ({e!r})")
    log.info("autoprueba · %s · capacidades: %s", cfg.ollama_model, ", ".join(r["capacidades"]) or "?")

    opciones = {"temperature": 0, "num_ctx": cfg.num_ctx, "num_predict": 512}

    # 2. Carga
    t0 = time.perf_counter()
    try:
        resp = cliente.chat(model=cfg.ollama_model, think=False, keep_alive=cfg.keep_alive,
                            messages=[{"role": "user", "content": "Hola"}],
                            options=opciones | {"num_predict": 8})
    except Exception as e:
        return fallar(f"No se pudo cargar {cfg.ollama_model}: {e!r}")
    prueba("carga", True, time.perf_counter() - t0, resp,
           f"carga en VRAM {(resp.get('load_duration') or 0) / 1e9:.1f} s")

    # 3. Thinking apagado
    pregunta = [{"role": "user", "content":
                 "Una tienda vende 3 kits a 17 pesos y 4 kits a 23 pesos. ¿Cuánto cobra en total? "
                 "Responde solo con el número."}]
    for no_think in (False, True):
        msgs = pregunta if not no_think else [{"role": "system", "content": "/no_think"}, *pregunta]
        t0 = time.perf_counter()
        try:
            resp = cliente.chat(model=cfg.ollama_model, think=False, keep_alive=cfg.keep_alive,
                                messages=msgs, options=opciones)
        except Exception as e:
            return fallar(f"Falló la prueba de thinking: {e!r}")
        contenido = quitar_thinking(resp["message"].get("content") or "")
        piensa = tiene_thinking(resp)
        nota = ("pensó pese a think=false" if piensa else "sin thinking") + \
               (" (con /no_think en el prompt)" if no_think else "") + \
               ("" if "143" in contenido else f"; respuesta inesperada: {contenido[:60]!r}")
        prueba("thinking apagado" + (" +/no_think" if no_think else ""),
               not piensa and bool(contenido), time.perf_counter() - t0, resp, nota)
        if not piensa and contenido:
            r["no_think_en_prompt"] = no_think
            break
    else:
        return fallar(f"{cfg.ollama_model} sigue pensando aun con think=false y /no_think. "
                      "Probablemente es una variante 'thinking' (que no se puede apagar): "
                      "usa una variante instruct.")

    # 4. Preguntas reales (prompt + RAG + historial vacío)
    cfg_prueba = replace(cfg, no_think_en_prompt=r["no_think_en_prompt"], log_llm=0)
    for texto in ("Hola, ¿qué talleres tienen?", "¿Cuánto cuesta y qué horarios hay?"):
        t0 = time.perf_counter()
        try:
            from app import rag
            contexto = rag.buscar(texto, k=cfg.rag_top_k, max_dist=cfg.rag_max_dist)
        except Exception as e:
            log.warning("autoprueba · RAG no disponible (%r); se prueba sin contexto.", e)
            contexto = None
        try:
            respuesta, resp = generate_response_detalle(
                [{"role": "user", "content": texto}], company_context=contexto, cfg=cfg_prueba)
        except Exception as e:
            return fallar(f"Falló una respuesta real: {e!r}")
        ok = bool(respuesta) and not tiene_thinking(resp)
        prueba(f"real: {texto[:20]}", ok, time.perf_counter() - t0, resp, respuesta[:120])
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
