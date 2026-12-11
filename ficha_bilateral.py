#!/usr/bin/env python3
"""Genera la ficha de comercio bilateral Argentina - <país> con datos públicos de INDEC.

Uso:
    python ficha_bilateral.py "Estados Unidos"
    python ficha_bilateral.py BR --nombre Brasil
    python ficha_bilateral.py --listar chi

Fuente: el mismo servicio que alimenta comex.indec.gob.ar (sección «Socios comerciales»).
Salidas: salidas/Ficha_Comercio_Bilateral_<Pais>.docx y un archivo _revision.md con los
controles, las cifras usadas y lo que una persona tiene que mirar antes de entregar.

No usa datos por empresa. Requiere python-docx.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Empaquetado como .exe, los archivos (plantillas, listas, fichas hechas) van junto al ejecutable.
AQUI = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
if __name__ == "__main__":   # corrido como programa: los otros módulos lo importan por su nombre
    sys.path.insert(0, str(AQUI))
    sys.modules.setdefault("ficha_bilateral", sys.modules[__name__])
PLANTILLA = AQUI / "plantilla" / "Ficha_modelo.docx"
NOMBRES = AQUI / "nombres_cortos.csv"
CACHE = AQUI / "cache"
SALIDAS = AQUI / "salidas"


def _documentos() -> Path:
    """Carpeta Documentos de Windows, aunque esté redirigida (por ejemplo a OneDrive)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    except Exception:
        pass
    return Path.home() / "Documents"


if getattr(sys, "frozen", False):
    # El programa instalado guarda las fichas donde la persona las encuentra, no al lado del ejecutable.
    import os
    import marca
    SALIDAS = _documentos() / marca.PROGRAMA
    CACHE = Path(os.environ.get("LOCALAPPDATA") or Path.home()).joinpath(*marca.CARPETA_CACHE)

API = "https://comexbe.indec.gob.ar/public-api"
SITIO = "comex.indec.gob.ar"

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
ORD_APOC = ["primer", "segundo", "tercer", "cuarto", "quinto", "sexto",
            "séptimo", "octavo", "noveno", "décimo"]
ORD = ["primero", "segundo", "tercero", "cuarto", "quinto", "sexto",
       "séptimo", "octavo", "noveno", "décimo"]

# Umbrales de redacción. Son una propuesta: cambiar acá si el equipo define otros.
ESTABLE_PCT = 3.0        # |variación| menor a esto se describe como «estable»
CONCENTRADO_PCT = 60.0   # top 10 desde este peso: «concentradas»
DIVERSIFICADO_PCT = 40.0  # top 10 hasta este peso: «diversificadas»
DIF_CONCENTRACION = 10.0  # puntos de diferencia para decir «más» o «menos» que las exportaciones
LARGO_NOMBRE = 30        # caracteres que entran en una línea de la columna «Producto» del cuadro 2
MINIMO_MUSD = 1.0        # intercambio acumulado por debajo del cual la ficha se frena
TOLERANCIA_MUSD = 0.5   # diferencia admitida entre suma mensual y acumulado publicado

ALIAS_PAIS = {
    "República Federal de Alemania": "Alemania",
    "Corea Republicana": "Corea del Sur",
    "Viet Nam": "Vietnam",
    "Corea (Sur), Rep. de": "Corea del Sur",
    "Corea (Norte), Rep. Popular Democrática de": "Corea del Norte",
    "Côte d'Ivoire (Costa de Marfil)": "Costa de Marfil",
    "Eswatini (Swazilandia)": "Eswatini",
    "Hong Kong (China)": "Hong Kong",
    "Macao (China)": "Macao",
    "Santa Sede (Vaticano)": "Santa Sede",
    "Macedonia (ex República Yugoslava de)": "Macedonia del Norte",
}

# Nombres de capítulo de hasta 19 caracteres: con « (cap. NN)*» entran en una línea del cuadro 2.
CAPITULOS = {
    1: "Animales vivos", 2: "Carnes", 3: "Pescados y mariscos", 4: "Lácteos y miel",
    5: "Otros prod. animal", 6: "Plantas y flores", 7: "Hortalizas", 8: "Frutas",
    9: "Café, té y especias", 10: "Cereales", 11: "Molinería", 12: "Oleaginosas",
    13: "Gomas y resinas", 14: "Materias trenzables", 15: "Grasas y aceites", 16: "Conservas de carne",
    17: "Azúcares", 18: "Cacao", 19: "Prep. de cereales", 20: "Conservas vegetales",
    21: "Alimentos diversos", 22: "Bebidas", 23: "Harinas y forrajes", 24: "Tabaco",
    25: "Minerales no metál.", 26: "Minerales metálicos", 27: "Otros combustibles", 28: "Quím. inorgánicos",
    29: "Químicos orgánicos", 30: "Farmacéuticos", 31: "Abonos", 32: "Pinturas y tintas",
    33: "Perfumería", 34: "Jabones y ceras", 35: "Colas y enzimas", 36: "Explosivos",
    37: "Prod. fotográficos", 38: "Químicos diversos", 39: "Plásticos", 40: "Caucho",
    41: "Pieles y cueros", 42: "Manuf. de cuero", 43: "Peletería", 44: "Madera",
    45: "Corcho", 46: "Cestería", 47: "Pasta de madera", 48: "Papel y cartón",
    49: "Impresos", 50: "Seda", 51: "Lana", 52: "Algodón",
    53: "Otras fibras veg.", 54: "Filamentos sint.", 55: "Fibras sintéticas", 56: "Fieltro y cuerdas",
    57: "Alfombras", 58: "Tejidos especiales", 59: "Tejidos técnicos", 60: "Tejidos de punto",
    61: "Prendas de punto", 62: "Otras prendas", 63: "Otros textiles", 64: "Calzado",
    65: "Sombreros", 66: "Paraguas", 67: "Flores artificiales", 68: "Manuf. de piedra",
    69: "Cerámica", 70: "Vidrio", 71: "Metales preciosos", 72: "Hierro y acero",
    73: "Manuf. de acero", 74: "Cobre", 75: "Níquel", 76: "Aluminio",
    78: "Plomo", 79: "Cinc", 80: "Estaño", 81: "Otros metales",
    82: "Herramientas", 83: "Manuf. de metal", 84: "Máquinas", 85: "Aparatos eléctricos",
    86: "Ferroviario", 87: "Vehículos", 88: "Aeronaves", 89: "Barcos",
    90: "Instr. de precisión", 91: "Relojería", 92: "Instr. musicales", 93: "Armas",
    94: "Muebles", 95: "Juguetes y deportes", 96: "Manuf. diversas", 97: "Objetos de arte",
    98: "Oper. especiales", 99: "Sin clasificar",
}


def guardar_word(doc, destino: Path) -> None:
    """Guarda en un archivo temporal y lo pone en su lugar al final: si algo se corta, la ficha anterior queda intacta."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_name("~" + destino.stem[:40] + ".tmp")
    try:
        doc.save(str(temporal))
        temporal.replace(destino)
    except PermissionError as e:
        raise Freno("Esa ficha está abierta en Word. Cerrala y volvé a intentar.") from e
    except OSError as e:
        raise Freno(f"No pude guardar la ficha en {destino.parent}. Si la carpeta tiene un nombre muy largo, "
                    "mové el programa a una carpeta más corta.") from e
    finally:
        try:
            temporal.unlink()
        except OSError:
            pass


class Freno(Exception):
    """Un control falló y la ficha no se escribe."""


# ---------------------------------------------------------------- datos INDEC

def _get(ruta: str, intentos: int = 3):
    url = f"{API}/{ruta}"
    ultimo = None
    for n in range(intentos):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ficha-bilateral/1.0", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            ultimo = e
            time.sleep(1.5 * (n + 1))
    raise Freno(f"INDEC no respondió en {url}: {ultimo}")


def sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower().strip()


def paises() -> list[dict]:
    return _get("search/countries?i18n=es&term=")


def buscar_pais(texto: str, lista: list[dict]) -> dict:
    t = sin_tildes(texto)
    exactos = [p for p in lista if t in (sin_tildes(p["name"]), sin_tildes(ALIAS_PAIS.get(p["name"], "")), p.get("iso2", "").lower(), str(p["_id"]))]
    if len(exactos) > 1 and len({p.get("iso2") for p in exactos}) == 1:
        # Zonas francas y territorios comparten ISO con el país: se toma el país.
        exactos = sorted(exactos, key=lambda p: ("(" in p["name"], int(p["_id"])))[:1]
    if len(exactos) == 1:
        return exactos[0]
    parciales = [p for p in lista if t in sin_tildes(p["name"]) or t in sin_tildes(ALIAS_PAIS.get(p["name"], ""))]
    if len(parciales) == 1:
        return parciales[0]
    opciones = ", ".join(f"{p['name']} ({p.get('iso2')})" for p in (exactos or parciales)[:15]) or "ninguna"
    raise Freno(f"«{texto}» no identifica un único país. Coincidencias: {opciones}. Usá el código ISO de dos letras.")


def total_pais(anio: int, iso: str, mes: int | None = None) -> tuple[float, float]:
    """(exportaciones FOB, importaciones CIF) en millones de dólares."""
    ruta = f"businessPartners/country/{anio}/{mes}/{iso}" if mes else f"businessPartners/country/{anio}/{iso}"
    d = _get(ruta)
    return d.get("exportsCountry", 0) / 1e6, d.get("importsCountry", 0) / 1e6


def top_productos(anio: int, iso: str) -> dict:
    d = _get(f"businessPartners/products/{anio}/{iso}")
    def limpiar(filas):
        return [{"codigo": f["idProduct"], "valor": f["amount"],
                 "descripcion": re.sub(r"\s+", " ", (f.get("description") or {}).get("es", "")).strip()} for f in filas]
    return {"expo": limpiar(d.get("exportProducts", [])), "impo": limpiar(d.get("importProducts", []))}


def ranking_destinos(anio: int, version: str, lista: list[dict]) -> list[tuple[str, float]]:
    """Exportaciones del año (acumulado disponible) a cada país, de mayor a menor. Se guarda en cache por versión de datos."""
    CACHE.mkdir(exist_ok=True)
    archivo = CACHE / f"destinos_{anio}_{re.sub(r'[^0-9]', '', version)[:8]}.json"
    if archivo.exists():
        return [tuple(x) for x in json.loads(archivo.read_text(encoding="utf-8"))]
    disponibles = set(_get(f"businessPartners/countries/{anio}").get("availableStates", []))
    # Se excluyen los códigos que no son países (confidencial, indeterminado, aprovisionamiento, etc.: código INDEC >= 900).
    isos = sorted({p["iso2"] for p in lista if p.get("iso2") in disponibles and int(p["_id"]) < 900 and p["iso2"] != "AR"})
    with ThreadPoolExecutor(max_workers=4) as ex:
        valores = list(ex.map(lambda i: total_pais(anio, i)[0], isos))
    orden = sorted(zip(isos, valores), key=lambda x: -x[1])
    archivo.write_text(json.dumps(orden), encoding="utf-8")
    for viejo in CACHE.glob(f"destinos_{anio}_*.json"):   # versiones anteriores del mismo año: no se acumulan
        if viejo != archivo:
            viejo.unlink(missing_ok=True)
    return orden


# ---------------------------------------------------------------- formato

def num(v: float) -> str:
    """Millones de dólares: sin decimales desde 10, con un decimal por debajo."""
    if abs(v) >= 10:
        s = f"{abs(v):,.0f}".replace(",", ".")
    else:
        s = f"{abs(v):.1f}".replace(".", ",")
    return ("−" if v < 0 and s.strip("0,") else "") + s


def pct(v: float | None, signo: bool = True, dec: int = 1) -> str:
    if v is None:
        return "s/d"
    s = f"{abs(v):.{dec}f}".replace(".", ",")
    if not signo:
        return s + "%"
    return ("+" if v >= 0 else "−") + s + "%"


def var(nuevo: float, viejo: float) -> float | None:
    return None if viejo <= 0 else (nuevo / viejo - 1) * 100


def periodo(mes: int, corto: bool = False) -> str:
    if corto:
        return "Ene" if mes == 1 else f"Ene-{MESES[mes - 1][:3]}"
    return "enero" if mes == 1 else f"enero-{MESES[mes - 1]}"


def cargar_nombres() -> dict[str, str]:
    if not NOMBRES.exists():
        return {}
    with NOMBRES.open(encoding="utf-8-sig", newline="") as f:
        return {r["codigo"].strip(): r["nombre_corto"].strip() for r in csv.DictReader(f, delimiter=";") if r.get("codigo")}


def es_confidencial(codigo: str) -> bool:
    return codigo.endswith("999999") or codigo.lower().endswith("cccccc")


ABREVIATURAS = ((r"\bp/\s*", "para "), (r"\bc/\s*", "con "), (r"\bs/\s*", "sin "), (r"\bexcl\.\s*", "excluido "),
                (r"\bsimil\.\s*", "similares "), (r"\bncop\b\.?", "no comprendidos en otra parte"),
                (r"\bn\.c\.o\.p\.?", "no comprendidos en otra parte"), (r"\.(?=[a-záéíóúñ]{2})", ". "), (r"<=", "≤"), (r">=", "≥"))
_DESCRIPCIONES: dict[str, str] | None = None


def limpiar_descripcion(d: str) -> str:
    """La descripción de INDEC tal cual, con espacios después de las comas y sus abreviaturas desplegadas."""
    d = re.sub(r",(?=\S)", ", ", " ".join((d or "").split()))
    for patron, reemplazo in ABREVIATURAS:
        d = re.sub(patron, reemplazo, d, flags=re.I)
    return re.sub(r"\s+", " ", d).strip().rstrip(".")


def descripcion_ncm(codigo: str, anio: int) -> str:
    """Descripción oficial de la posición arancelaria, según el nomenclador que usa el sitio de INDEC. Se guarda en cache."""
    global _DESCRIPCIONES
    archivo = CACHE / "descripciones.json"
    if _DESCRIPCIONES is None:
        try:
            _DESCRIPCIONES = json.loads(archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _DESCRIPCIONES = {}
    if es_confidencial(codigo):
        return ""
    if codigo not in _DESCRIPCIONES:
        try:
            filas = _get(f"search/products?i18n=es&term={codigo}&year={anio}")
        except Freno:
            return ""
        hallada = next((f for f in filas if isinstance(f, dict) and str(f.get("code")) == codigo), None)
        if not hallada:
            return ""
        _DESCRIPCIONES[codigo] = limpiar_descripcion((hallada.get("description") or {}).get("es", ""))
        try:
            CACHE.mkdir(parents=True, exist_ok=True)
            archivo.write_text(json.dumps(_DESCRIPCIONES, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return _DESCRIPCIONES[codigo]


def nombre_producto(p: dict, nombres: dict[str, str] | None = None, faltan: list[str] | None = None) -> str:
    """Nombre que va en el cuadro: la descripción completa de la posición arancelaria. Un resto de capítulo
    reservado no es una posición: se nombra por el capítulo, con asterisco."""
    c = p["codigo"]
    if es_confidencial(c):
        cap = int(c[:2])
        return f"{CAPITULOS.get(cap, 'Capítulo ' + c[:2])} (cap. {cap})*"
    return limpiar_descripcion(p.get("descripcion") or "") or f"Posición {c}"


ATIPICOS = ("97", "98", "99")  # obras de arte y operaciones especiales: no son una corriente comercial


LARGO_EN_TEXTO = 60   # caracteres de la descripción que entran cuando se nombra un producto dentro de una oración
MIN_NUEVO_PCT = 1.0   # un producto «entró a los diez principales» solo si pesa al menos esto en el total
MARGEN_SUPERA = 1.0   # «ya supera el de todo el año anterior» solo si lo pasa por más de este porcentaje
NUMEROS = {2: "dos", 3: "tres", 4: "cuatro", 5: "cinco", 6: "seis", 7: "siete", 8: "ocho", 9: "nueve", 10: "diez"}
_TEXTOS: dict[str, str] | None = None


def _textos() -> dict[str, str]:
    """Nombre del cuadro -> cómo se escribe en una oración (columna `en_texto` de nombres_cortos.csv)."""
    global _TEXTOS
    if _TEXTOS is None:
        _TEXTOS = {}
        if NOMBRES.exists():
            with NOMBRES.open(encoding="utf-8-sig", newline="") as f:
                for fila in csv.DictReader(f, delimiter=";"):
                    if (fila.get("en_texto") or "").strip():
                        _TEXTOS[fila["nombre_corto"].strip()] = fila["en_texto"].strip()
    return _TEXTOS


def en_texto(nombre: str) -> str:
    if nombre in _textos():
        return _textos()[nombre]
    cap = re.search(r"\(cap\. (\d+)\)\*$", nombre)
    n = re.sub(r"\s*\(cap\. \d+\)", "", nombre).rstrip("*").strip()
    n = n if len(n) > 1 and n[1].isupper() else n[:1].lower() + n[1:]
    # una línea confidencial no es un producto: son varios rubros de un capítulo, y así se nombra
    if cap:
        return f"los rubros reservados de {n} (cap. {cap.group(1)})"
    # En una oración no entra la descripción completa: va su primera parte, tal como la escribe INDEC.
    corto = n.split(",")[0].strip()
    if len(corto) > LARGO_EN_TEXTO:
        corto = corto[:LARGO_EN_TEXTO].rsplit(" ", 1)[0].rstrip(" ,;") + "…"
    return corto


def _reservadas(bloque: dict) -> int:
    return sum(1 for f in bloque["filas"] if es_confidencial(f["codigo"]))


def enumerar(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    ultimo = items[-1]
    return ", ".join(items[:-1]) + f" {conjuncion(ultimo)} " + ultimo


def conjuncion(siguiente: str) -> str:
    """«e» delante de i- o hi- (Argentina e India), salvo diptongo (y hierro)."""
    return "e" if re.match(r"(?i)(i|í|hi|hí)(?![aeoáéó])", siguiente.strip()) else "y"


# ---------------------------------------------------------------- cálculo

def calcular(pais: dict, nombre: str, forzar: bool = False) -> dict:
    est = _get("staticData")
    anio, mes = int(est["lastYear"]), int(est["lastMonth"])
    previo = anio - 1
    iso = pais["iso2"]
    versiones = {int(y["year"]): y for y in est.get("yearsStatus", [])}
    ver = lambda a: (versiones.get(a, {}).get("export") or "")[:10]

    x_acum, m_acum = total_pais(anio, iso)
    x_prev, m_prev = total_pais(previo, iso)
    with ThreadPoolExecutor(max_workers=4) as ex:
        mens_act = list(ex.map(lambda k: total_pais(anio, iso, k), range(1, mes + 1)))
        mens_prev = list(ex.map(lambda k: total_pais(previo, iso, k), range(1, mes + 1)))
    x_ig, m_ig = sum(a for a, _ in mens_prev), sum(b for _, b in mens_prev)

    controles, avisos = [], []
    dx = abs(sum(a for a, _ in mens_act) - x_acum)
    dm = abs(sum(b for _, b in mens_act) - m_acum)
    ok = dx <= TOLERANCIA_MUSD and dm <= TOLERANCIA_MUSD
    controles.append((ok, f"La suma de los meses 1 a {mes} de {anio} coincide con el acumulado publicado (diferencia: exportaciones {dx:.2f}, importaciones {dm:.2f} millones)."))
    if not ok:
        raise Freno(f"El acumulado {anio} no coincide con la suma mensual (exportaciones {dx:.2f}, importaciones {dm:.2f} millones de dólares). "
                    "Puede que INDEC esté actualizando la base: reintentar más tarde.")
    if x_acum + m_acum + x_prev + m_prev == 0:
        raise Freno(f"INDEC no registra comercio con {nombre} en {previo} ni en {anio}.")
    if x_acum + m_acum < MINIMO_MUSD and not forzar:
        raise Freno(f"El intercambio con {nombre} en {periodo(mes)} de {anio} es de US$ {x_acum + m_acum:.2f} millones, menor al mínimo de "
                    f"US$ {MINIMO_MUSD:g} millón: la ficha no sería informativa. Usar --forzar para generarla igual.")
    if x_ig > x_prev + TOLERANCIA_MUSD or m_ig > m_prev + TOLERANCIA_MUSD:
        raise Freno(f"El acumulado a {MESES[mes - 1]} de {previo} supera el total anual de {previo}.")
    controles.append((True, f"El acumulado a {MESES[mes - 1]} de {previo} no supera el total anual de {previo}."))

    lista = paises()
    r_act = ranking_destinos(anio, ver(anio) + f"m{mes:02d}", lista)
    r_prev = ranking_destinos(previo, ver(previo), lista)
    # Varios códigos INDEC comparten ISO (zonas francas, territorios): se toma el nombre del código más bajo sin paréntesis.
    por_iso: dict[str, str] = {}
    for q in sorted(lista, key=lambda q: ("(" in q["name"], int(q["_id"]))):
        if q.get("iso2"):
            por_iso.setdefault(q["iso2"], ALIAS_PAIS.get(q["name"], q["name"]))

    def puesto(r):
        isos = [i for i, v in r if v > 0]
        return (isos.index(iso) + 1, isos) if iso in isos else (None, isos)
    pos, isos_act = puesto(r_act)
    pos_prev, _ = puesto(r_prev)
    arriba = por_iso.get(isos_act[pos - 2]) if pos and pos > 1 else None
    abajo = por_iso.get(isos_act[pos]) if pos and pos < len(isos_act) else None
    if pos:
        v_rank = dict(r_act)[iso]
        ok = abs(v_rank - x_acum) <= TOLERANCIA_MUSD
        controles.append((ok, "El valor usado para el ranking de destinos coincide con el acumulado de la ficha."))
        if not ok:
            raise Freno("El ranking guardado en cache no corresponde a los datos actuales. Borrar la carpeta cache y volver a correr.")

    # Productos: de la base de datos descargable de INDEC (tablas que priorizan el país). Es la publicación completa
    # y cualquiera la puede repetir; el sitio muestra los mismos diez, y se coteja contra él.
    import base_indec as base
    _, _, version = base.versiones()
    ids = {str(p["_id"]) for p in lista if p.get("iso2") == iso}   # el país y sus zonas francas

    def de_la_base(tabla: str, y: int) -> tuple[dict[str, float], list[str], float]:
        todos, total = base.principales(base.tabla(tabla, y, version.get(y, "")), ids, cuantos=10 ** 6)
        return {p["codigo"]: p["valor"] for p in todos}, [p["codigo"] for p in todos[:10]], total

    def armar(flujo: str, tabla: str, total_act: float, total_prev: float):
        act, diez, total_base = de_la_base(tabla, anio)
        prev, diez_prev, total_base_prev = de_la_base(tabla, previo)
        for etiqueta, a_, b_ in ((f"{periodo(mes)} de {anio}", total_base, total_act), (f"todo {previo}", total_base_prev, total_prev)):
            ok = abs(a_ - b_) <= TOLERANCIA_MUSD
            controles.append((ok, f"Total de {flujo}, {etiqueta}: la base descargable (US$ {a_:,.3f} millones) y el sistema de consulta "
                                  f"(US$ {b_:,.3f} millones) {'coinciden' if ok else 'NO coinciden'}."))
            if not ok:
                avisos.append(f"El total de {flujo} de {etiqueta} difiere entre las dos publicaciones de INDEC. Revisar antes de entregar.")
        filas = []
        for c in diez:
            desc = descripcion_ncm(c, anio)
            filas.append({"codigo": c, "nombre": nombre_producto({"codigo": c, "descripcion": desc}), "descripcion": desc,
                          "act": act[c], "prev": prev.get(c), "nuevo": c not in diez_prev})
        suma = sum(f["act"] for f in filas)
        return {"filas": filas, "suma": suma, "peso": suma / total_act * 100 if total_act else None}

    expo = armar("exportaciones", "expopa", x_acum, x_prev)
    impo = armar("importaciones", "impoa", m_acum, m_prev)
    try:   # segunda publicación: los diez principales que muestra el sitio
        sitio = top_productos(anio, iso), top_productos(previo, iso)
        for flujo, bloque in (("expo", expo), ("impo", impo)):
            ahora, antes = ({p["codigo"]: p["valor"] for p in t[flujo]} for t in sitio)
            for f in bloque["filas"]:
                for y, mio, suyo in ((anio, f["act"], ahora.get(f["codigo"])), (previo, f["prev"], antes.get(f["codigo"]))):
                    if mio is not None and suyo is not None and abs(mio - suyo) > TOLERANCIA_MUSD:
                        avisos.append(f"NCM {f['codigo']} en {y}: la base descargable publica US$ {mio:,.3f} millones y la pantalla "
                                      f"«Socios comerciales» del sitio US$ {suyo:,.3f} millones. La ficha usa la base descargable, "
                                      "que es la publicación completa y trae totales de control.")
        controles.append((True, "Los diez principales productos se cotejaron contra la pantalla «Socios comerciales» del sitio."))
    except Freno:
        avisos.append("No se pudo cotejar los productos contra la pantalla «Socios comerciales» del sitio (no respondió).")
    if any(es_confidencial(f["codigo"]) for f in expo["filas"] + impo["filas"]):
        avisos.append("Hay líneas «resto confidencial del capítulo» entre los diez principales: agrupan varios productos bajo secreto estadístico. No intentar abrirlas.")
    if len(expo["filas"]) < 10 or len(impo["filas"]) < 10:
        avisos.append("INDEC devuelve menos de diez productos para este país; el cuadro 2 queda con filas vacías.")
    if max(x_acum, m_acum) < 10:
        avisos.append("Comercio menor a US$ 10 millones: las variaciones porcentuales son poco informativas; revisar la redacción.")
    if mes == 12:
        avisos.append(f"El año {anio} está completo: las columnas «{previo}» y «Ene-dic {previo}» repiten el mismo dato.")

    return dict(pais=nombre, iso=iso, codigo=pais["_id"], anio=anio, previo=previo, mes=mes,
                x_acum=x_acum, m_acum=m_acum, x_prev=x_prev, m_prev=m_prev, x_ig=x_ig, m_ig=m_ig,
                pos=pos, pos_prev=pos_prev, arriba=arriba, abajo=abajo, n_destinos=len(isos_act),
                expo=expo, impo=impo, controles=controles, avisos=avisos,
                version_act=ver(anio), version_prev=ver(previo), consulta=dt.datetime.now())


# ---------------------------------------------------------------- redacción
# Cada párrafo es una lista de (texto, negrita).

def verbo(v: float | None, total: float, sujeto_plural: bool = True) -> tuple[str, bool]:
    """Devuelve la frase y si conviene resaltarla."""
    monto = f"US$ {num(total)} millones"
    if v is None:
        return f"sumaron {monto} (sin registro en igual período del año anterior)", False
    if abs(v) < ESTABLE_PCT:
        return f"se mantuvieron estables ({monto}; {pct(v)})", False
    if v > 0:
        return f"crecieron {pct(v, signo=False)} interanual, a {monto}", True
    return f"cayeron {pct(v, signo=False)} interanual, a {monto}", True


def parrafo_intercambio(d: dict) -> list[tuple[str, bool]]:
    per, a, p = periodo(d["mes"]), d["anio"], d["previo"]
    s: list[tuple[str, bool]] = []
    if d["pos"] and d["pos"] <= 10:
        s += [(f"{d['pais']} fue el ", False), (f"{ORD_APOC[d['pos'] - 1]} destino de las exportaciones argentinas", True), (f" en {per} de {a}", False)]
    elif d["pos"]:
        s += [(f"{d['pais']} ocupó el ", False), (f"puesto {d['pos']} entre los destinos de las exportaciones argentinas", True), (f" en {per} de {a}", False)]
    else:
        s += [(f"Argentina no registró exportaciones a {d['pais']} en {per} de {a}", False)]
    if d["pos"] and d["pos"] <= 10:
        if d["arriba"] and d["abajo"]:
            s.append((f", detrás de {d['arriba']} y por delante de {d['abajo']}", False))
        elif d["abajo"]:
            s.append((f", por delante de {d['abajo']}", False))
    if d["pos"] and d["pos_prev"]:
        if d["pos_prev"] == d["pos"]:
            s.append((f", la misma posición que en {p}", False))
        elif d["pos_prev"] <= 10:
            s.append((f"; en {p} había sido el {ORD[d['pos_prev'] - 1]}", False))
        else:
            s.append((f"; en {p} había ocupado el puesto {d['pos_prev']}", False))
    s.append((". En ese período, las ", False))
    fx, bx = verbo(var(d["x_acum"], d["x_ig"]), d["x_acum"])
    fm, bm = verbo(var(d["m_acum"], d["m_ig"]), d["m_acum"])
    s += [("exportaciones " + fx, bx), (", y las ", False), ("importaciones " + fm, bm and not bx)]
    inter, inter_ig, inter_prev = d["x_acum"] + d["m_acum"], d["x_ig"] + d["m_ig"], d["x_prev"] + d["m_prev"]
    s += [(". El intercambio sumó ", False), (f"US$ {num(inter)} millones", True)]
    v = var(inter, inter_ig)
    if v is not None:
        s.append((f" ({pct(v)})", False))
    s.append((".", False))
    if d["mes"] < 12 and d["x_acum"] > d["x_prev"] * (1 + MARGEN_SUPERA / 100) > 0:
        # contra el año entero solo se compara cuando ya se lo superó; por debajo puede ser estacionalidad
        s += [(f" En {d['mes']} meses, las ", False), (f"exportaciones ya superaron las de todo {p}", True),
              (f" (US$ {num(d['x_prev'])} millones).", False)]
    return s


def parrafo_saldo(d: dict) -> list[tuple[str, bool]]:
    p = d["previo"]
    saldo, saldo_ig, saldo_prev = d["x_acum"] - d["m_acum"], d["x_ig"] - d["m_ig"], d["x_prev"] - d["m_prev"]
    tipo = lambda v: "superávit" if v >= 0 else "déficit"
    if saldo < 0 and saldo_ig < 0 and abs(saldo) < abs(saldo_ig):
        # un déficit que se achica es una mejora: se dice así
        return [("El ", False), (f"déficit para Argentina se redujo a US$ {num(abs(saldo))} millones", True),
                (f", desde US$ {num(abs(saldo_ig))} millones en igual período de {p} ({pct(var(abs(saldo), abs(saldo_ig)))}).", False)]
    s = [("El ", False), (f"{tipo(saldo)} para Argentina alcanzó US$ {num(abs(saldo))} millones", True)]
    if tipo(saldo_ig) == tipo(saldo):
        s.append((f", frente a US$ {num(abs(saldo_ig))} millones en igual período de {p}", False))
        if saldo > saldo_ig > 0:
            v = var(saldo, saldo_ig)
            s.append((f" ({pct(v, dec=0 if v >= 100 else 1)})", False))
    else:
        s.append((f", frente a un {tipo(saldo_ig)} de US$ {num(abs(saldo_ig))} millones en igual período de {p}", False))
    if d["mes"] < 12 and saldo > 0 and saldo_prev >= 0 and saldo > saldo_prev * (1 + MARGEN_SUPERA / 100):
        s.append((f", y ya supera el de todo {p} (US$ {num(abs(saldo_prev))} millones)", False))
    s.append((".", False))
    return s


def _nuevos(bloque: dict, total: float) -> list[dict]:
    """Productos que entraron a los diez principales: sin capítulos reservados ni rubros atípicos, y con peso propio."""
    return [f for f in bloque["filas"] if f.get("nuevo", f["prev"] is None) and not es_confidencial(f["codigo"])
            and not f["codigo"].startswith(ATIPICOS) and total > 0 and f["act"] / total * 100 >= MIN_NUEVO_PCT]


def _para_prosa(filas: list[dict]) -> list[dict]:
    """Los rubros atípicos (obras de arte, aprovisionamiento) quedan en el cuadro pero no se destacan en el texto."""
    comunes = [f for f in filas if not f["codigo"].startswith(ATIPICOS)]
    return comunes or filas


def agrupar(nombres: list[str]) -> list[str]:
    """Junta nombres que empiezan igual («autos nafteros 1,0 a 1,5 L», «autos nafteros hasta 1,0 L») en uno solo.
    Solo si comparten dos palabras, o una palabra y lo que cambia es una medida («motos de 125…», «motos de 50…»):
    «aceite de soja» y «aceite de girasol» son productos distintos y no se juntan."""
    def comun(a: list[str], b: list[str]) -> list[str]:
        k = 0
        while k < min(len(a), len(b)) and a[k] == b[k]:
            k += 1
        return a[:k]

    def se_juntan(a: str, b: str) -> bool:
        pa, pb = a.split(), b.split()
        c = comun(pa, pb)
        if len(c) < 2 or a.startswith("los rubros"):
            return False
        limpio = [x for x in c]
        while limpio and limpio[-1] in NEXOS:
            limpio.pop()
        resto = pa[len(c):len(c) + 1] + pb[len(c):len(c) + 1]
        return len(limpio) >= 2 or (bool(limpio) and all(any(ch.isdigit() for ch in x) for x in resto) and bool(resto))

    salida: list[str] = []
    usados: set[int] = set()
    for i, n in enumerate(nombres):
        if i in usados:
            continue
        grupo = [i] + [j for j in range(i + 1, len(nombres)) if j not in usados and se_juntan(n, nombres[j])]
        if len(grupo) == 1:
            salida.append(n)
            continue
        base = n.split()
        for j in grupo[1:]:
            base = comun(base, nombres[j].split())
        while base and base[-1] in NEXOS:
            base.pop()
        usados.update(grupo)
        salida.append(f"{' '.join(base).rstrip('…')} ({NUMEROS.get(len(grupo), len(grupo))} posiciones)")
    return salida


NEXOS = ("de", "a", "hasta", "para", "con", "y", "en")


def parrafo_expo(d: dict) -> list[tuple[str, bool]]:
    e, per, a, p = d["expo"], periodo(d["mes"]), d["anio"], d["previo"]
    if not e["filas"]:
        return [(f"INDEC no registra exportaciones a {d['pais']} en {per} de {a}.", False)]
    peso = e["peso"]
    grado = "estuvieron concentradas" if peso >= CONCENTRADO_PCT else "fueron diversificadas" if peso <= DIVERSIFICADO_PCT else "mostraron una concentración intermedia"
    n = len(e["filas"])
    cuantos = "los diez principales productos" if n == 10 else f"los {n} productos registrados"
    s = [(f"Las exportaciones {grado}: {cuantos} explicaron el ", False), (f"{pct(peso, signo=False)} de las ventas", True), (f" de {per} de {a}. ", False)]
    res = _reservadas(e)
    if res:
        # con capítulos enteros entre los diez, el peso no mide concentración: se informa sin calificar
        cuales = "un capítulo agrupado" if res == 1 else f"{NUMEROS.get(res, res)} capítulos agrupados"
        s = [(f"{cuantos.capitalize().replace('productos', 'rubros')} explicaron el ", False), (f"{pct(peso, signo=False)} de las ventas", True),
             (f" de {per} de {a}; incluyeron {cuales} por secreto estadístico. ", False)]
    prosa = _para_prosa(e["filas"])
    lider = prosa[0]
    s += [("Las ventas estuvieron encabezadas por ", False), (en_texto(lider["nombre"]), True),
          (f", con el {pct(lider['act'] / d['x_acum'] * 100, signo=False)} del total", False)]
    if lider["prev"] is not None and d["x_prev"] > 0:
        s.append((f" ({pct(lider['prev'] / d['x_prev'] * 100, signo=False)} en todo {p})", False))
    siguientes = agrupar([en_texto(f["nombre"]) for f in prosa[1:4]])
    if siguientes:
        s.append((f"; siguieron {enumerar(siguientes)}", False))
    s.append((".", False))
    nuevos = _nuevos(e, d["x_acum"])[:3]
    if nuevos:
        lista = enumerar([f"{en_texto(f['nombre'])} (US$ {num(f['act'])} millones)" for f in nuevos])
        s.append((f" {'Entraron' if len(nuevos) > 1 else 'Entró'} a los diez principales respecto de {p}: {lista}.", False))
    return s


def parrafo_impo(d: dict) -> list[tuple[str, bool]]:
    i, e = d["impo"], d["expo"]
    if not i["filas"]:
        return [(f"INDEC no registra importaciones desde {d['pais']} en {periodo(d['mes'])} de {d['anio']}.", False)]
    peso = i["peso"]
    if e["peso"] is None:
        grado = "estuvieron concentradas" if peso >= CONCENTRADO_PCT else "fueron diversificadas" if peso <= DIVERSIFICADO_PCT else "mostraron una concentración intermedia"
    elif peso <= e["peso"] - DIF_CONCENTRACION:
        grado = "fueron más diversificadas"
    elif peso >= e["peso"] + DIF_CONCENTRACION:
        grado = "estuvieron más concentradas"
    else:
        grado = "mostraron una concentración similar"
    n = len(i["filas"])
    cuantos = "los diez principales productos explicaron" if n == 10 else f"los {n} productos registrados explicaron"
    s = [(f"Las importaciones {grado}: {cuantos} el ", False), (f"{pct(peso, signo=False)} de las compras", True), (". ", False)]
    if _reservadas(i) or _reservadas(e):
        # no se compara la concentración de los dos lados si alguno tiene capítulos agrupados
        s = [(f"En las importaciones, {cuantos} el ", False), (f"{pct(peso, signo=False)} de las compras", True), (". ", False)]
    nombres = agrupar([en_texto(f["nombre"]) for f in _para_prosa(i["filas"])[:5]])
    s += [("Estuvieron encabezadas por ", False), (nombres[0], True)]
    if nombres[1:]:
        s.append((f"; siguieron {enumerar(nombres[1:])}", False))
    s.append((".", False))
    return s


# ---------------------------------------------------------------- Word

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _poner_texto(run, texto: str, negrita: bool | None = None) -> None:
    for t in run.findall(f"{W}t")[1:]:
        run.remove(t)
    t = run.find(f"{W}t")
    if t is None:
        t = run.makeelement(f"{W}t", {})
        run.append(t)
    t.text = texto
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    if negrita is not None:
        rpr = run.find(f"{W}rPr")
        if rpr is None:
            rpr = run.makeelement(f"{W}rPr", {})
            run.insert(0, rpr)
        for tag in ("b", "bCs"):
            for b in rpr.findall(f"{W}{tag}"):
                rpr.remove(b)
        if negrita:
            b = rpr.makeelement(f"{W}b", {})
            fuentes = rpr.find(f"{W}rFonts")
            (fuentes.addnext(b) if fuentes is not None else rpr.insert(0, b))


def escribir_parrafo(p, segmentos: list[tuple[str, bool]]) -> None:
    """Reemplaza las corridas del párrafo conservando el formato de la primera."""
    runs = p.findall(f"{W}r")
    modelo = copy.deepcopy(runs[0])
    for r in runs:
        p.remove(r)
    for texto, negrita in segmentos:
        r = copy.deepcopy(modelo)
        _poner_texto(r, texto, negrita)
        p.append(r)


def escribir_celda(celda, texto: str, modelo=None) -> None:
    p = celda.find(f"{W}p")
    runs = p.findall(f"{W}r")
    if not runs:
        if not texto or modelo is None:
            return
        r = copy.deepcopy(modelo)
        p.append(r)
        runs = [r]
    for r in runs[1:]:
        p.remove(r)
    _poner_texto(runs[0], texto)


def celdas(fila):
    return fila.findall(f"{W}tc")


def escribir_word(d: dict, destino: Path) -> None:
    import docx  # python-docx

    if not PLANTILLA.exists():
        raise Freno("El estilo «modelo» necesita una plantilla que esta edición no incluye. Usar el estilo por defecto.")
    doc = docx.Document(str(PLANTILLA))
    cuerpo = [el for el in doc.element.body if el.tag in (f"{W}p", f"{W}tbl")]
    forma = "".join("T" if el.tag == f"{W}tbl" else "P" for el in cuerpo)
    if forma != "PPPPPTPPPPPTPP":
        raise Freno(f"La plantilla cambió de estructura ({forma}); el generador espera PPPPPTPPPPPTPP.")
    a, p, mes = d["anio"], d["previo"], d["mes"]
    pc = periodo(mes, corto=True)
    fecha = f"{d['consulta'].day}/{d['consulta'].month}/{d['consulta'].year}"
    solo = lambda t: [(t, False)]

    escribir_parrafo(cuerpo[0], [(f"Comercio bilateral – {d['pais']}", True)])  # el título del modelo no lleva conjunción
    escribir_parrafo(cuerpo[2], parrafo_intercambio(d))
    escribir_parrafo(cuerpo[3], parrafo_saldo(d))
    escribir_parrafo(cuerpo[4], solo(f"Cuadro 1: Intercambio comercial Argentina – {d['pais']} en millones de dólares"))

    f = cuerpo[5].findall(f"{W}tr")
    for c, t in zip(celdas(f[0])[1:], [str(p), f"{pc} {p}", f"{pc} {a}", "Var. i.a."]):
        escribir_celda(c, t)
    series = [(d["x_prev"], d["x_ig"], d["x_acum"]), (d["m_prev"], d["m_ig"], d["m_acum"])]
    series.append(tuple(x + m for x, m in zip(*series)))
    for fila, (v0, v1, v2) in zip(f[1:4], series):
        for c, t in zip(celdas(fila)[1:], [num(v0), num(v1), num(v2), pct(var(v2, v1))]):
            escribir_celda(c, t)
    saldos = [x - m for x, m in zip(series[0], series[1])]
    for c, t in zip(celdas(f[4])[1:4], [num(v) for v in saldos]):
        escribir_celda(c, t)
    escribir_parrafo(cuerpo[6], solo(f"Fuente: INDEC ({SITIO}), consulta del {fecha}. Exportaciones FOB, importaciones CIF."))

    escribir_parrafo(cuerpo[8], parrafo_expo(d))
    escribir_parrafo(cuerpo[9], parrafo_impo(d))
    escribir_parrafo(cuerpo[10], solo(f"Cuadro 2: Diez principales productos en millones de dólares · Ranking {pc.lower()} {a}"))

    f = cuerpo[11].findall(f"{W}tr")
    enc = celdas(f[1])
    for i, t in zip((1, 2, 4, 5), (str(p), f"{pc} {a}", str(p), f"{pc} {a}")):
        escribir_celda(enc[i], t)
    modelo_txt = celdas(f[2])[0].find(f"{W}p").find(f"{W}r")
    for k in range(10):
        cs = celdas(f[2 + k])
        for base, bloque in ((0, d["expo"]), (3, d["impo"])):
            fila = bloque["filas"][k] if k < len(bloque["filas"]) else None
            corto = "" if fila is None else en_texto(fila["nombre"])[:LARGO_NOMBRE].capitalize() if not es_confidencial(fila["codigo"]) else fila["nombre"]
            textos = ["", "", ""] if fila is None else [corto, "—" if fila["prev"] is None else num(fila["prev"]), num(fila["act"])]
            for j, t in enumerate(textos):
                escribir_celda(cs[base + j], t, modelo_txt)
    tot = celdas(f[12])
    for i, bloque in ((2, d["expo"]), (5, d["impo"])):
        escribir_celda(tot[i], f"{num(bloque['suma'])} · {pct(bloque['peso'], signo=False)}" if bloque["filas"] else "")

    todas = d["expo"]["filas"] + d["impo"]["filas"]
    notas = []
    if any(x["prev"] is None for x in todas):
        notas.append(f"— : fuera de los diez principales de {p}.")
    if any(es_confidencial(x["codigo"]) for x in todas):
        notas.append("* Resto confidencial del capítulo según INDEC: agrupa varios productos.")
    escribir_parrafo(cuerpo[12], solo(" ".join(notas) or "Productos según la Nomenclatura Común del Mercosur a ocho dígitos."))
    escribir_parrafo(cuerpo[13], solo(f"Fuente: INDEC ({SITIO}), consulta del {fecha}. Exportaciones FOB, importaciones CIF."))

    guardar_word(doc, destino)


def contar_paginas(archivo: Path, terminar: bool = True) -> int | None:
    """Cuenta las páginas con Word, si está instalado. Devuelve None si no se pudo.
    Con `terminar`, además incrusta la tipografía en el .docx (así se ve igual en una computadora
    que no la tiene) y deja al lado un PDF con el mismo nombre."""
    try:
        import win32com.client  # pywin32
    except ImportError:
        return None
    word = None
    try:
        import pythoncom
        pythoncom.CoInitialize()  # hace falta cuando se llama desde la ventana, que trabaja en otro hilo
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        doc = word.Documents.Open(str(archivo), False, not terminar)
        paginas = int(doc.ComputeStatistics(2))
        if terminar:
            try:
                doc.EmbedTrueTypeFonts = True
                doc.SaveSubsetFonts = False
                doc.Save()
            except Exception:
                pass
            try:
                doc.ExportAsFixedFormat(str(archivo.with_suffix(".pdf")), 17)
            except Exception:
                pass   # por ejemplo, si el PDF anterior está abierto
        doc.Close(False)
        return paginas
    except Exception:
        return None
    finally:
        if word is not None:
            try:
                word.Quit()
            except Exception:
                pass


def escribir_revision(d: dict, destino: Path) -> None:
    a, p, mes = d["anio"], d["previo"], d["mes"]
    L = [f"# Revisión · ficha bilateral {d['pais']}", "",
         f"- Generada: {d['consulta']:%Y-%m-%d %H:%M}. País INDEC: {d['codigo']} ({d['iso']}).",
         f"- Período: año {p} completo y {periodo(mes)} de {a} contra igual período de {p}.",
         f"- Versión de los datos según INDEC: {a} cargado el {d['version_act'] or 's/d'}; {p} cargado el {d['version_prev'] or 's/d'}.",
         f"- Fuente de los totales por país: sistema de consulta de INDEC ({API}/businessPartners/country), el servicio que usa {SITIO}.",
         f"- Fuente de los productos: base de datos descargable de INDEC, https://comex.indec.gob.ar/files/zips/ , archivos exports_{a}_Y.zip y "
         f"exports_{p}_Y.zip (tabla expopa, prioriza el país) e imports_{a}_Y.zip e imports_{p}_Y.zip (tabla impoa). Para repetir una cifra: "
         f"filtrar el código de país {d['codigo']} y el NCM, y sumar FOB(USD) o CIF(USD).",
         "- Unidad: millones de dólares. Exportaciones FOB, importaciones CIF.", "",
         "## Controles automáticos", ""]
    L += [f"- {'OK' if ok else 'FALLA'} · {t}" for ok, t in d["controles"]]
    L += ["", "## Para revisar a mano antes de entregar", ""]
    L += [f"- {t}" for t in d["avisos"]] or ["- Sin avisos."]
    L += ["- Leer los cuatro párrafos: están escritos por reglas y pueden sonar forzados o perder un matiz (por ejemplo, sumar productos afines que aparecen separados).",
          "- No agregar datos por empresa ni CUIT.", "",
          "## Cifras usadas", "",
          f"| Concepto | {p} | {periodo(mes, True)} {p} | {periodo(mes, True)} {a} |", "|---|---:|---:|---:|",
          f"| Exportaciones FOB | {d['x_prev']:.3f} | {d['x_ig']:.3f} | {d['x_acum']:.3f} |",
          f"| Importaciones CIF | {d['m_prev']:.3f} | {d['m_ig']:.3f} | {d['m_acum']:.3f} |", "",
          f"Puesto como destino: {d['pos']} de {d['n_destinos']} en {periodo(mes)} de {a}; {d['pos_prev']} en {p}.", ""]
    for titulo, bloque in (("Exportaciones", d["expo"]), ("Importaciones", d["impo"])):
        L += [f"### {titulo}: diez principales", "", f"| NCM | Nombre en la ficha | Descripción INDEC | {p} | {periodo(mes, True)} {a} |", "|---|---|---|---:|---:|"]
        L += [f"| {x['codigo']} | {x['nombre']} | {x['descripcion']} | {'—' if x['prev'] is None else format(x['prev'], '.3f')} | {x['act']:.3f} |" for x in bloque["filas"]]
        L.append("")
    destino.write_text("\n".join(L), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ficha de comercio bilateral con datos públicos de INDEC.")
    ap.add_argument("pais", nargs="?", help="Nombre, código ISO de dos letras o código INDEC del país.")
    ap.add_argument("--nombre", help="Nombre del país tal como debe aparecer en la ficha.")
    ap.add_argument("--listar", metavar="TEXTO", help="Muestra los países de INDEC que contienen el texto y termina.")
    ap.add_argument("--salida", type=Path, default=SALIDAS)
    ap.add_argument("--estilo", choices=("identidad", "polonia", "modelo"), default="identidad",
                    help="identidad (o polonia, su nombre anterior): diseño con la identidad de marca.py; "
                         "modelo: la ficha modelo de Estados Unidos.")
    ap.add_argument("--forzar", action="store_true", help="Genera la ficha aunque el comercio sea mínimo.")
    args = ap.parse_args(argv)
    try:
        lista = paises()
        if args.listar is not None:
            for p in lista:
                if sin_tildes(args.listar) in sin_tildes(p["name"]):
                    print(f"{p.get('iso2', '--')}  {p['_id']}  {p['name']}")
            return 0
        if not args.pais:
            ap.error("falta el país")
        pais = buscar_pais(args.pais, lista)
        nombre = args.nombre or ALIAS_PAIS.get(pais["name"], pais["name"])
        d = calcular(pais, nombre, args.forzar)
        raros = [f["nombre"] for f in d["expo"]["filas"] + d["impo"]["filas"] if f["codigo"].startswith(ATIPICOS)]
        if raros:
            d["avisos"].append("Entre los diez principales hay rubros atípicos (obras de arte u operaciones especiales): "
                               + enumerar(raros) + ". Suelen ser operaciones puntuales; revisar antes de destacarlos.")
        base = "Ficha_Comercio_Bilateral_" + re.sub(r"[^A-Za-z0-9]+", "_", "".join(c for c in unicodedata.normalize("NFD", nombre) if unicodedata.category(c) != "Mn")).strip("_")
        if args.estilo == "modelo":
            base += "_formato_modelo"
            escribir_word(d, args.salida / f"{base}.docx")
        else:
            sys.path.insert(0, str(AQUI))
            sys.modules.setdefault("ficha_bilateral", sys.modules[__name__])
            import estilo_polonia
            estilo_polonia.escribir_bilateral(d, args.salida / f"{base}.docx")
        paginas = contar_paginas(args.salida / f"{base}.docx")
        if paginas is None:
            d["avisos"].append("No se pudo contar las páginas con Word: abrir la ficha y confirmar que entra en una.")
        else:
            maximo = 1 if args.estilo == "modelo" else 2   # con las descripciones completas, la ficha puede llevar dos páginas
            d["controles"].append((paginas <= maximo, f"La ficha ocupa {paginas} página(s)."))
            if paginas > maximo:
                d["avisos"].append(f"La ficha ocupa {paginas} páginas. Acortar nombres en nombres_cortos.csv o recortar una oración de los párrafos.")
        try:
            escribir_revision(d, args.salida / f"{base}_revision.md")
        except OSError:
            d["avisos"].append("La ficha se guardó, pero no pude guardar el archivo de revisión.")
    except Freno as e:
        print(f"FRENO: {e}", file=sys.stderr)
        return 2
    print(f"Ficha: {args.salida / (base + '.docx')}")
    print(f"Revisión: {args.salida / (base + '_revision.md')}")
    for t in d["avisos"]:
        print(f"AVISO: {t}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
