"""Base de datos del comercio exterior de bienes de INDEC (descarga masiva oficial).

Es la fuente de las cifras por producto de las fichas. Cualquiera puede repetir un número:
se baja el archivo de https://comex.indec.gob.ar/files/zips/, se filtra y se suma.

Archivos (ver el «Leame» que viene dentro de cada descarga):
    exports_AAAA_M.zip  exponmAA.csv  exportaciones mensuales, priorizando el producto (NCM)
                        expopmAA.csv  exportaciones mensuales, priorizando el país
    exports_AAAA_Y.zip  exponaAA.csv / expopaAA.csv  lo mismo, acumulado del año
    imports_AAAA_Y.zip  impoaAA.csv   importaciones acumuladas (no tienen secreto estadístico)
Cada descarga trae una tabla de control con el total de filas y de dólares: acá se comprueba al leerla.

Secreto estadístico (exportaciones). Una celda reservada trae «s1» a «s10» en lugar del valor: INDEC
informa en qué rango está. El monto reservado no desaparece del total: va a la línea del país 999
(«Confidencial») de ese mismo producto, o al producto 99999999 si se reserva el producto entero.
Con eso cada cifra se puede dar como exacta o como un rango demostrable; nunca se estima.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import ficha_bilateral as fb

URL = "https://comex.indec.gob.ar/files/zips"
PAIS_RESERVADO, NCM_RESERVADO = "999", "99999999"
# Rangos de las celdas reservadas, en dólares (cuadro del «Leame» de exportaciones de INDEC).
BANDAS = {"s1": (0.0, 5e3), "s2": (5e3, 25e3), "s3": (25e3, 150e3), "s4": (150e3, 500e3), "s5": (500e3, 2e6),
          "s6": (2e6, 5e6), "s7": (5e6, 15e6), "s8": (15e6, 100e6), "s9": (100e6, 500e6), "s10": (500e6, math.inf),
          "s": (0.0, math.inf)}   # «s» sola (antes de 2020): reservado sin rango
TABLAS = {"exponm": ("exports", "M"), "expopm": ("exports", "M"), "expona": ("exports", "Y"), "expopa": ("exports", "Y"),
          "impoa": ("imports", "Y"), "impom": ("imports", "M")}
CONTROL = {"exponm": "etotnm", "expopm": "etotpm", "expona": "etotna", "expopa": "etotpa", "impoa": "itota", "impom": "itotm"}
ANIOS_GUARDADOS = 6   # la serie de la ficha usa el año en curso y los cinco anteriores
_memoria: dict = {}


def _numero(s: str) -> float:
    return float(s.replace(",", ".")) if s.strip() else 0.0


def carpeta() -> Path:
    c = fb.CACHE / "base_indec"
    c.mkdir(parents=True, exist_ok=True)
    return c


def descargar(flujo: str, anio: int, clase: str, version: str) -> Path:
    """Baja el .zip si no está o si INDEC publicó una versión nueva (`version`: fecha de actualización que informa el sitio)."""
    destino = carpeta() / f"{flujo}_{anio}_{clase}.zip"
    marca = destino.with_suffix(".version")
    if destino.exists() and marca.exists() and marca.read_text(encoding="utf-8") == version:
        return destino
    temporal = destino.with_suffix(".parte")
    try:
        req = urllib.request.Request(f"{URL}/{destino.name}", headers={"User-Agent": "fichas-prom-argentina/1.0"})
        with urllib.request.urlopen(req, timeout=180) as r, temporal.open("wb") as f:
            while True:
                bloque = r.read(1 << 20)
                if not bloque:
                    break
                f.write(bloque)
        with zipfile.ZipFile(temporal) as z:   # comprueba que bajó entero
            if z.testzip() is not None:
                raise zipfile.BadZipFile("archivo dañado")
        temporal.replace(destino)
        marca.write_text(version, encoding="utf-8")
        for viejo in carpeta().glob(f"{flujo}_{anio}_{clase}_*.json"):
            viejo.unlink()
    except (urllib.error.URLError, TimeoutError, OSError, zipfile.BadZipFile) as e:
        temporal.unlink(missing_ok=True)
        if destino.exists():
            return destino    # sin conexión: se usa la copia anterior
        raise fb.Freno(f"INDEC no respondió al bajar {destino.name}: {e}") from e
    return destino


def versiones() -> tuple[int, int, dict[int, str]]:
    """(último año, último mes, {año: versión}) según el sitio de INDEC."""
    est = fb._get("staticData")
    v = {int(x["year"]): f"{x.get('export')}|{x.get('import')}" for x in est.get("yearsStatus", [])}
    anio, mes = int(est["lastYear"]), int(est["lastMonth"])
    v[anio] = f"{v.get(anio, '')}|mes{mes}"
    limpiar(anio)
    return anio, mes, v


def limpiar(anio: int) -> None:
    """Borra de la copia guardada lo que ya no se usa, para que no se acumule: años que salieron de la
    serie de la ficha y restos de versiones anteriores del programa. Los archivos vigentes no se tocan:
    cuando INDEC actualiza, `descargar` los reemplaza con el mismo nombre."""
    for f in carpeta().iterdir():
        m = re.match(r"(?:exports|imports)_(\d{4})_", f.name)
        if f.suffix == ".pickle" or (m and int(m.group(1)) <= anio - ANIOS_GUARDADOS):
            try:
                f.unlink()
            except OSError:
                pass


def tabla(nombre: str, anio: int, version: str) -> list[tuple]:
    """Filas de una tabla como (mes, ncm, país, kilos, dólares, banda). `mes` es 0 en las acumuladas;
    kilos y dólares son None en las celdas reservadas, que traen la banda («s3»). En importaciones el valor es CIF.
    Frena si la tabla no cierra con el total de control que publica INDEC."""
    llave = (nombre, anio, version)
    if llave in _memoria:
        return _memoria[llave]
    flujo, clase = TABLAS[nombre]
    archivo = descargar(flujo, anio, clase, version)
    guardado = carpeta() / f"{flujo}_{anio}_{clase}_{nombre}.json"   # copia ya leída, para no reprocesar el .csv
    if guardado.exists() and guardado.stat().st_mtime >= archivo.stat().st_mtime:
        try:
            _memoria[llave] = [tuple(x) for x in json.loads(guardado.read_text(encoding="utf-8"))]
            return _memoria[llave]
        except (OSError, ValueError):
            pass
    sufijo = f"{anio % 100:02d}.csv"
    with zipfile.ZipFile(archivo) as z:
        nombres = {n.lower(): n for n in z.namelist()}
        if nombre + sufijo not in nombres:
            raise fb.Freno(f"{archivo.name} no trae la tabla {nombre}{sufijo}.")
        with z.open(nombres[nombre + sufijo]) as f:
            lector = csv.reader(io.TextIOWrapper(f, encoding="latin1"), delimiter=";")
            next(lector)
            mensual = nombre.endswith("m")
            filas, suma = [], 0.0
            for x in lector:
                if len(x) < 5:
                    continue
                mes = int(x[1]) if mensual else 0
                ncm, pais, kg, usd = (x[2], x[3], x[4], x[-1]) if mensual else (x[1], x[2], x[3], x[-1])
                ncm, pais, usd = ncm.strip().lower(), pais.strip(), usd.strip()
                if usd.startswith("s"):
                    filas.append((mes, ncm, pais, None, None, usd))
                else:
                    v = _numero(usd)
                    suma += v
                    filas.append((mes, ncm, pais, None if kg.strip().startswith("s") else _numero(kg), v, None))
        control = nombres.get(CONTROL[nombre] + sufijo)
        if control:
            with z.open(control) as f:
                c = [x for x in csv.reader(io.TextIOWrapper(f, encoding="latin1"), delimiter=";") if x and x[0].strip()]
            if len(c) >= 2:
                celdas = [y for y in c[1] if y.strip()]
                n_control, usd_control = int(celdas[3]), _numero(celdas[-1])
                if n_control != len(filas) or abs(usd_control - suma) > max(1.0, 1e-9 * usd_control):
                    raise fb.Freno(f"{archivo.name}: la tabla {nombre} no cierra con el total de control de INDEC "
                                   f"({len(filas)} filas y US$ {suma:,.2f} contra {n_control} y US$ {usd_control:,.2f}).")
    try:
        guardado.write_text(json.dumps(filas), encoding="utf-8")
    except OSError:
        pass
    _memoria[llave] = filas
    return filas


class Rango:
    """Un valor que se conoce exacto (min = max) o acotado entre dos números demostrables."""
    __slots__ = ("min", "max")

    def __init__(self, minimo: float = 0.0, maximo: float | None = None):
        self.min, self.max = minimo, minimo if maximo is None else maximo

    def __add__(self, otro: "Rango") -> "Rango":
        return Rango(self.min + otro.min, self.max + otro.max)

    def __repr__(self) -> str:
        return f"Rango({self.min:.2f}, {self.max:.2f})"

    @property
    def ancho(self) -> float:
        return self.max - self.min

    def cruzar(self, otro: "Rango") -> "Rango":
        """Los dos rangos valen a la vez: queda la parte en común (el más angosto)."""
        a, b = max(self.min, otro.min), min(self.max, otro.max)
        return Rango(a, max(a, b))


class Producto:
    """Exportaciones de un conjunto de códigos NCM en un año, leídas de una tabla que prioriza el producto
    (exponm mensual o expona acumulada)."""

    def __init__(self, filas: list[tuple], codigos, hasta: int = 12):
        codigos = set(codigos)
        self.filas = [f for f in filas if f[1] in codigos and f[0] <= hasta]
        self.linea_999: dict[tuple, float] = {}       # (ncm, mes) -> dólares de la línea «Confidencial»
        self.kg_999: dict[tuple, float] = {}
        for mes, ncm, pais, kg, usd, banda in self.filas:
            if pais == PAIS_RESERVADO and banda is None:
                self.linea_999[(ncm, mes)] = self.linea_999.get((ncm, mes), 0.0) + usd
                self.kg_999[(ncm, mes)] = self.kg_999.get((ncm, mes), 0.0) + (kg or 0.0)

    def _celda(self, mes: int, ncm: str, banda: str) -> Rango:
        """Rango de una celda reservada: la banda de INDEC, y como mucho lo que hay en la línea «Confidencial»."""
        bajo, alto = BANDAS.get(banda, BANDAS["s"])
        tope = self.linea_999.get((ncm, mes))
        return Rango(bajo if tope is None else min(bajo, tope), alto if tope is None else min(alto, tope))

    def total(self) -> tuple[Rango, float, float, int]:
        """(dólares como rango, dólares publicados, kilos publicados, celdas reservadas a nivel de producto).
        Lo publicado incluye la línea «Confidencial». Las celdas reservadas de un código y mes sin línea
        «Confidencial» son producto reservado entero: su monto no está en estas filas y se suma como rango."""
        r, publicado, kg, reservadas = Rango(), 0.0, 0.0, 0
        for mes, ncm, pais, k, usd, banda in self.filas:
            if banda is None:
                r += Rango(usd)
                publicado += usd
                kg += k or 0.0
            elif (ncm, mes) not in self.linea_999:
                r += Rango(*BANDAS.get(banda, BANDAS["s"]))
                reservadas += 1
        return r, publicado, kg, reservadas

    def por_mes(self) -> dict[int, tuple[float, float]]:
        """{mes: (dólares publicados, kilos publicados)}, con la línea «Confidencial» incluida."""
        m: dict[int, tuple[float, float]] = {}
        for mes, _, _, k, usd, banda in self.filas:
            if banda is None:
                a, b = m.get(mes, (0.0, 0.0))
                m[mes] = (a + usd, b + (k or 0.0))
        return m

    def destinos(self, grupo) -> dict[str, dict]:
        """{clave: {usd: Rango, kg publicados, reservadas}} por destino. `grupo(país)` devuelve la clave
        (sirve para juntar un país con sus zonas francas) o None para dejarlo afuera."""
        d: dict[str, dict] = {}
        for mes, ncm, pais, k, usd, banda in self.filas:
            clave = grupo(pais)
            if clave is None:
                continue
            x = d.setdefault(clave, {"usd": Rango(), "publicado": 0.0, "kg": 0.0, "reservadas": 0})
            if banda is None:
                x["usd"] += Rango(usd)
                x["publicado"] += usd
                x["kg"] += k or 0.0
            else:
                x["usd"] += self._celda(mes, ncm, banda)
                x["reservadas"] += 1
        return d

    def de_un_destino(self, paises: set[str]) -> dict[int, dict]:
        """{mes: {usd: Rango, kg, reservadas}} para un destino (el país y sus zonas)."""
        m: dict[int, dict] = {}
        for mes, ncm, pais, k, usd, banda in self.filas:
            if pais not in paises:
                continue
            x = m.setdefault(mes, {"usd": Rango(), "publicado": 0.0, "kg": 0.0, "reservadas": 0})
            if banda is None:
                x["usd"] += Rango(usd)
                x["publicado"] += usd
                x["kg"] += k or 0.0
            else:
                x["usd"] += self._celda(mes, ncm, banda)
                x["reservadas"] += 1
        return m


def principales(filas: list[tuple], paises: set[str], cuantos: int = 10) -> tuple[list[dict], float]:
    """Diez principales productos de un país en una tabla que prioriza el país (expopa) o de importaciones (impoa).
    Devuelve ([{codigo, valor en millones}], total publicado en millones). Los restos de capítulo vienen como «NNcccccc»
    y se devuelven como «NN999999»; el resto general 99999999 cuenta en el total pero no entra en la lista."""
    suma: dict[str, float] = {}
    total = 0.0
    for _, ncm, pais, _, usd, banda in filas:
        if pais in paises and banda is None:
            codigo = ncm.replace("c", "9")
            suma[codigo] = suma.get(codigo, 0.0) + usd
            total += usd
    orden = sorted(((v, c) for c, v in suma.items() if c != NCM_RESERVADO), reverse=True)[:cuantos]
    return [{"codigo": c, "valor": v / 1e6} for v, c in orden], total / 1e6
