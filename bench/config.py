"""Lee bench/matriz.toml y arma la lista de combinaciones a probar."""
import hashlib
import itertools
from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # pip install tomli

EJES = ("modelos", "prompts", "parametros", "conocimiento", "embeddings")

PESOS_DEFAULT = dict(exactitud=30, veracidad=25, recuperacion=15, velocidad=12,
                     formato=8, concision=5, consistencia=5)
UMBRALES_DEFAULT = dict(latencia_p50_s=[2.0, 10.0], latencia_p90_s=[4.0, 15.0],
                        tokens_respuesta=[60, 250], max_caracteres=500)


def _hash(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()[:8]


@dataclass
class Modelo:
    nombre: str
    think: object = False          # False | True | "omitir"
    sufijo_sistema: str = ""
    etiqueta: str = ""

    def __post_init__(self):
        self.etiqueta = self.etiqueta or self.nombre


@dataclass
class Prompt:
    nombre: str
    archivo: str = "-"
    texto: str = ""

    def cargar(self, raiz: Path, prompt_app: str):
        if self.archivo == "-":
            self.texto = prompt_app
        else:
            ruta = Path(self.archivo).expanduser()
            self.texto = (ruta if ruta.is_absolute() else raiz / ruta).read_text(encoding="utf-8").strip()

    @property
    def huella(self):
        return _hash(self.texto)


@dataclass
class Parametros:
    nombre: str
    opciones: dict = field(default_factory=dict)


@dataclass
class Conocimiento:
    nombre: str
    carpeta: str = ""
    excluir: list = field(default_factory=list)


@dataclass
class Embedding:
    nombre: str
    modelo: str
    particion: str = "h3"
    prefijo_pregunta: str = "app"
    prefijo_documento: str = ""
    k: int = 3
    max_dist: float = 1.0
    cpu: bool = False


@dataclass
class Combinacion:
    modelo: Modelo
    prompt: Prompt
    parametros: Parametros
    conocimiento: Conocimiento
    embedding: Embedding

    @property
    def id(self):
        return " · ".join((self.modelo.etiqueta, self.prompt.nombre, self.parametros.nombre,
                           self.conocimiento.nombre, self.embedding.nombre))

    @property
    def clave_indice(self):
        return (self.conocimiento.nombre, self.embedding.nombre)


@dataclass
class Matriz:
    general: dict
    modelos: list
    prompts: list
    parametros: list
    conocimiento: list
    embeddings: list
    pesos: dict
    umbrales: dict
    archivo: str = ""

    def combinaciones(self) -> list[Combinacion]:
        ejes = [getattr(self, e) for e in EJES]
        if self.general.get("modo", "completo") == "por_factor":
            base = [e[0] for e in ejes]
            combos = [tuple(base)]
            for i, eje in enumerate(ejes):
                for alt in eje[1:]:
                    c = list(base)
                    c[i] = alt
                    combos.append(tuple(c))
        else:
            combos = list(itertools.product(*ejes))
        # Orden que minimiza recargas: índice (conocimiento+embeddings) → modelo → resto
        combos.sort(key=lambda c: (self.conocimiento.index(c[3]), self.embeddings.index(c[4]),
                                   self.modelos.index(c[0]), self.prompts.index(c[1]),
                                   self.parametros.index(c[2])))
        return [Combinacion(*c) for c in combos]


def _lista(datos: dict, clave: str, fabrica) -> list:
    entradas = datos.get(clave) or []
    if not entradas:
        raise ValueError(f"La matriz no tiene ninguna entrada en [[{clave}]].")
    return [fabrica(dict(e)) for e in entradas]


def _parametros(e: dict) -> Parametros:
    nombre = e.pop("nombre")
    return Parametros(nombre=nombre, opciones=e)


def cargar(archivo: str | Path, raiz: Path, prompt_app: str) -> Matriz:
    archivo = Path(archivo)
    datos = tomllib.loads(archivo.read_text(encoding="utf-8"))
    m = Matriz(
        general=datos.get("general", {}),
        modelos=_lista(datos, "modelos", lambda e: Modelo(**e)),
        prompts=_lista(datos, "prompts", lambda e: Prompt(**e)),
        parametros=_lista(datos, "parametros", _parametros),
        conocimiento=_lista(datos, "conocimiento", lambda e: Conocimiento(**e)),
        embeddings=_lista(datos, "embeddings", lambda e: Embedding(**e)),
        pesos=PESOS_DEFAULT | datos.get("pesos", {}),
        umbrales=UMBRALES_DEFAULT | datos.get("umbrales", {}),
        archivo=str(archivo),
    )
    for p in m.prompts:
        p.cargar(raiz, prompt_app)
    for e in m.embeddings:
        if e.particion not in ("h3", "h2"):
            raise ValueError(f"Embedding '{e.nombre}': particion debe ser 'h3' o 'h2'.")
    for eje in EJES:
        nombres = [getattr(x, "etiqueta", None) or x.nombre for x in getattr(m, eje)]
        if len(set(nombres)) != len(nombres):
            raise ValueError(f"Hay nombres repetidos en [[{eje}]]: {nombres}. Usa 'etiqueta' o 'nombre' distintos.")
    return m
