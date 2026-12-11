"""Ficha de exportaciones por producto o grupo de productos.

Uso:
    python -P ficha_producto.py 2204 --nombre "vinos"
    python -P ficha_producto.py 0201 0202 --nombre "carne bovina" --pais China

Cada argumento es un código NCM de ocho dígitos o un prefijo (capítulo, partida,
subpartida): el prefijo se abre en todos sus códigos de ocho dígitos.
Con --pais la ficha se limita a ese destino.
Fuente: comex.indec.gob.ar, consulta por producto. Exportaciones FOB.

Regla de la lectura: el titular lleva siempre el valor y su variación. Los
«puntos a favor» son solo afirmaciones verdaderas y con su número; si un dato
no es favorable, no aparece como favorable. No se explican causas.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ficha_bilateral as fb  # noqa: E402
from ficha_bilateral import Freno, pct, periodo, var  # noqa: E402

ANIOS_SERIE = 5          # años anteriores que se comparan
MAX_CODIGOS = 200        # códigos de ocho dígitos por consulta
TOPE_BUSQUEDA = 35       # la búsqueda de productos de INDEC corta en esta cantidad de resultados
MIN_DESTINO_MUSD = 1.0   # un destino «crece» solo si hoy supera este valor
MIN_BASE_MUSD = 1.0      # y si el año anterior tenía al menos esta base
MIN_NUEVO_MUSD = 0.5     # valor mínimo para nombrar un destino nuevo
FILAS_DESTINOS = 8
FILAS_DESTINOS_PAIS = 5  # con --pais el cuadro de destinos es contexto: va más corto
MIN_ANIOS_RECORD = 3     # un «mayor desde» se dice solo si supera al menos esta cantidad de años seguidos
MIN_SOBRE_PROMEDIO = 15.0  # el promedio de cinco años solo se menciona si se lo supera por este porcentaje
INTERNO = "Interno: "    # las advertencias que empiezan así son para quien revisa; no van al Word
OCULTO = "ZZ"            # INDEC junta bajo este código el detalle por destino que no publica
MARGEN_VAR = 2.0         # puntos porcentuales de incertidumbre admitidos para mostrar una variación
MARGEN_RANGO = 10.0      # con --pais: ancho máximo, en puntos, para informar la variación como rango


def externas(avisos: list[str]) -> list[str]:
    return [x for x in avisos if not x.startswith(INTERNO)]


def pc(v: float | None, signo: bool = True) -> str:
    """Porcentaje; desde 100% va sin decimales, que ahí no agregan nada."""
    t = pct(v, signo, dec=0 if v is not None and abs(v) >= 100 else 1)
    return "0,0%" if t in ("+0,0%", "−0,0%") else t


def miles(v: float, dec: int = 0) -> str:
    return f"{v:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def musd(usd: float) -> str:
    return fb.num(usd / 1e6)


def limpiar_codigo(a: str) -> str:
    a = a.replace(".", "").strip()
    if not (a.isascii() and a.isdigit()) or len(a) > 8 or len(a) < 2:
        raise Freno(f"«{a}» no es un código NCM (dos a ocho dígitos).")
    return a


_busquedas: dict[tuple[str, int], list] = {}


def _abrir(prefijo: str, anio: int) -> dict[str, tuple[str, str]]:
    """{código: (descripción, enmiendas en que rige)}. La búsqueda de INDEC devuelve como mucho
    TOPE_BUSQUEDA resultados: si llega al tope, se abre dígito por dígito hasta quedar por debajo."""
    if (prefijo, anio) not in _busquedas:
        filas = fb._get(f"search/products?i18n=es&term={prefijo}&year={anio}")
        if not isinstance(filas, list):
            raise Freno(f"INDEC devolvió un formato inesperado al buscar «{prefijo}».")
        _busquedas[(prefijo, anio)] = filas
    filas = _busquedas[(prefijo, anio)]
    if len(filas) >= TOPE_BUSQUEDA and len(prefijo) < 8:
        hallados: dict[str, tuple[str, str]] = {}
        for digito in "0123456789":
            hallados.update(_abrir(prefijo + digito, anio))
        return hallados
    return {str(f["code"]): ((f.get("description") or {}).get("es", ""), str(f.get("amendments") or ""))
            for f in filas if isinstance(f, dict) and f.get("level") == 8 and str(f.get("code", "")).startswith(prefijo)}


def abrir_codigos(args: list[str], anio: int, enmienda: int | None = None, exigir: bool = True) -> dict[str, str]:
    """Devuelve {código de 8 dígitos: descripción de INDEC}. Con `enmienda`, solo los códigos que rigen en ella."""
    codigos: dict[str, str] = {}
    for a in args:
        a = limpiar_codigo(a)
        hallados = {c: t for c, (t, enm) in _abrir(a, anio).items()
                    if enmienda is None or not enm or str(enmienda) in [x.strip() for x in enm.split(",")]}
        if not hallados and exigir:
            raise Freno(f"INDEC no tiene códigos de ocho dígitos para «{a}» en {anio}.")
        codigos.update(hallados)
    if len(codigos) > MAX_CODIGOS:
        raise Freno(f"El grupo tiene {len(codigos)} códigos; el máximo es {MAX_CODIGOS}. Usar un prefijo más largo.")
    return codigos


def consulta(anio: int, codigos: list[str], por_pais: bool) -> list[dict]:
    q = urllib.parse.urlencode({
        "commerceType": "exports", "year": anio, "period": "year",
        "countryQuery": "allCountries" if por_pais else "totalImported",
        "products": json.dumps(codigos, separators=(",", ":")), "countries": "[]"})
    datos = fb._get(f"search/?{q}")
    if not isinstance(datos, list):
        raise Freno(f"INDEC devolvió un formato inesperado para {anio}.")
    for f in datos:
        bien = (isinstance(f, dict) and isinstance(f.get("month"), int) and 1 <= f["month"] <= 12
                and isinstance(f.get("product"), dict) and f["product"].get("id")
                and all(isinstance(f.get(c, 0), (int, float)) or f.get(c) is None for c in ("amount", "weight")))
        if not bien:
            raise Freno(f"INDEC devolvió una fila que no se puede leer para {anio}: {str(f)[:120]}")
    return datos


def acum(m: dict[int, tuple[float, float]], hasta: int = 12) -> tuple[float, float]:
    return (sum(v[0] for k, v in m.items() if k <= hasta), sum(v[1] for k, v in m.items() if k <= hasta))


def pesa(publicado: float, reservado: float) -> bool:
    """¿Lo reservado puede cambiar la cifra que se muestra? Si publicado y publicado + reservado se escriben
    igual (en millones, con el redondeo de la ficha), la cifra mostrada es la real."""
    return math.isinf(reservado) or musd(publicado) != musd(publicado + reservado)


def calcular(args: list[str], nombre: str | None, pais: dict | None = None, nombre_pais: str | None = None) -> dict:
    """Todo sale de la base de datos descargable de INDEC (ver base_indec.py). Cada cifra es lo publicado;
    lo que INDEC reserva se acota con sus propias bandas y nunca se estima."""
    import base_indec as base

    anio, mes, version = base.versiones()
    est = fb._get("staticData")
    anios = range(anio - ANIOS_SERIE, anio + 1)
    if pais and (pais.get("iso2") == OCULTO or int(pais.get("_id", pais.get("id", 0))) >= 900):
        raise Freno(f"«{pais['name']}» no es un país: es un agregado de INDEC.")
    enm = {y: next((e["amendment"] for e in est.get("amendments", []) if e["from"] <= y <= e["to"]), None) for y in anios}
    codigos = abrir_codigos(args, anio, enm[anio])
    # Cada año usa los códigos que regían ese año; si un pedido no tiene códigos en un año, ese año no es comparable.
    listas, sin_cobertura = {}, []
    for y in anios:
        partes = [abrir_codigos([a], y, enm[y], exigir=False) for a in args]
        listas[y] = sorted(set().union(*partes))
        if any(not p for p in partes) or (enm[y] != enm[anio] and any(len(limpiar_codigo(a)) == 8 for a in args)):
            sin_cobertura.append(y)
    if anio in sin_cobertura or anio - 1 in sin_cobertura:
        raise Freno(f"Los códigos pedidos no rigen en {anio - 1} y {anio} a la vez: no hay comparación interanual válida.")

    catalogo = fb.paises()
    iso = {str(p["_id"]): p.get("iso2") for p in catalogo}
    nombres: dict[str, str] = {OCULTO: "Confidencial"}
    for p in sorted(catalogo, key=lambda p: ("(" in fb.ALIAS_PAIS.get(p["name"], p["name"]), int(p["_id"]))):
        if p.get("iso2"):
            nombres.setdefault(p["iso2"], fb.ALIAS_PAIS.get(p["name"], p["name"]).strip())

    def grupo(pid: str) -> str | None:   # un país y sus zonas francas comparten código ISO
        return OCULTO if pid == base.PAIS_RESERVADO else iso.get(pid)

    def leer(tabla: str, y: int, hasta: int = 12):
        return base.Producto(base.tabla(tabla, y, version.get(y, "")), listas[y], hasta)

    en_curso = range(1, mes + 1)
    serie, rangos, techo_total, reservadas, anuales = {}, {}, {}, {}, {}
    for y in anios:
        if not listas[y]:
            serie[y] = {}
            continue
        serie[y] = leer("exponm", y).por_mes()
        rango, _, _, n = leer("exponm", y, mes).total()
        if y == anio:   # el acumulado del año en curso llega al mismo mes y suele tener menos reservas
            rango = rango.cruzar(leer("expona", y).total()[0])
        else:           # año cerrado: total anual, cruzando la tabla mensual con la acumulada
            completo = leer("exponm", y).total()[0]
            anuales[y] = completo.cruzar(leer("expona", y).total()[0])
            resto = base.Rango(completo.min - rango.min, completo.max - rango.max)   # meses que faltan hasta diciembre
            rango = rango.cruzar(base.Rango(anuales[y].min - resto.max, anuales[y].max - resto.min))
        rangos[y], reservadas[y] = rango, n
        techo_total[y] = rango.ancho
        if not serie[y] and y not in sin_cobertura:
            sin_cobertura.append(y)
    publicado = {y: rangos[y].min if y in rangos else 0.0 for y in anios}
    anios_piso = [y for y in anios if y in rangos and y not in sin_cobertura and pesa(publicado[y], techo_total[y])]

    def destinos(y: int) -> tuple[dict[str, dict], dict[str, float], set[str]]:
        mensual = leer("exponm", y, mes).destinos(grupo)
        acumulado = leer("expona", y).destinos(grupo) if y == anio else {}
        d, techo, con_reserva = {}, {}, set()
        for k in set(mensual) | set(acumulado):
            m, a = mensual.get(k), acumulado.get(k)
            rango = m["usd"].cruzar(a["usd"]) if m and a else (m or a)["usd"]
            d[k] = {"nombre": nombres.get(k, k), "usd": rango.min, "kg": (m or a)["kg"]}
            techo[k] = rango.ancho
            if (m or a)["reservadas"] and not k.startswith(OCULTO):
                con_reserva.add(d[k]["nombre"])
        return d, techo, con_reserva

    dest, techo, conf_p = destinos(anio)
    dest0, techo0, conf_p0 = destinos(anio - 1)
    d = dict(args=args, codigos=codigos, anio=anio, mes=mes, dest=dest, dest0=dest0,
             conf_tot=reservadas.get(anio, 0) + reservadas.get(anio - 1, 0), conf_paises=sorted(conf_p | conf_p0),
             consulta=datetime.now(), pais=None, techo=techo, techo0=techo0, techo_total=techo_total,
             sin_cobertura=sorted(sin_cobertura), anios_piso=anios_piso,
             anual0_piso=pesa(anuales[anio - 1].min, anuales[anio - 1].ancho), anual0=anuales[anio - 1].min,
             anuales={y: (x.min, x.ancho) for y, x in anuales.items()},
             v_total=publicado[anio], v0_total=publicado[anio - 1], kg_total=acum(serie[anio], mes)[1],
             pub_total=acum(serie[anio], mes)[0],
             total_dudoso=anio in anios_piso, sin_peso=False,
             minimos={y: rangos[y].min for y in rangos}, version=version.get(anio, ""),
             archivos=[f"exports_{anios[0]}_M.zip a exports_{anio}_M.zip", f"exports_{anio - 1}_Y.zip", f"exports_{anio}_Y.zip"])
    if pais:
        k = pais["iso2"]
        ids = {i for i, x in iso.items() if x == k}
        d.update(pais=nombre_pais or nombres.get(k, pais["name"]), clave_pais=k, conf_pais=0, techo_pais={}, anios_piso=[])
        serie, minimos, anuales = {}, {}, {}
        for y in anios:
            if not listas[y]:
                serie[y] = {}
                continue
            meses = leer("exponm", y).de_un_destino(ids)
            if y < anio:
                todo = base.Rango()
                for x in meses.values():
                    todo += x["usd"]
                anual = leer("expona", y).de_un_destino(ids).get(0)
                anuales[y] = todo.cruzar(anual["usd"]) if anual else todo
                completos = todo
            serie[y] = {m: (x["publicado"], x["kg"]) for m, x in meses.items()}
            rango = base.Rango()
            for m in en_curso:
                if m in meses:
                    rango += meses[m]["usd"]
            if y == anio:
                acumulado = leer("expona", y).de_un_destino(ids).get(0)
                if acumulado:
                    rango = rango.cruzar(acumulado["usd"])
            if y < anio:
                resto = base.Rango(completos.min - rango.min, completos.max - rango.max)
                rango = rango.cruzar(base.Rango(anuales[y].min - resto.max, anuales[y].max - resto.min))
            d["techo_pais"][y] = rango.ancho
            minimos[y] = rango.min
            if y >= anio - 1:
                d["conf_pais"] += sum(x["reservadas"] for m, x in meses.items() if m <= mes)
        d["minimos"] = minimos
        d["anuales"] = {y: (x.min, x.ancho) for y, x in anuales.items()}
        d["anual0"], d["techo_pais_anual0"] = anuales[anio - 1].min, anuales[anio - 1].ancho
        d["conf_tot"] = 0
    d["serie"] = serie
    # Valor: el mínimo demostrable (lo publicado más el piso de cada banda). Toneladas y valor por tonelada: lo publicado.
    d["v_pub"], d["kg"] = acum(serie[anio], mes)
    d["v0_pub"], d["kg0"] = acum(serie[anio - 1], mes)
    d["v"], d["v0"] = d["minimos"].get(anio, 0.0), d["minimos"].get(anio - 1, 0.0)
    if d["v"] <= 0:
        if pais and d["conf_pais"]:
            raise Freno(f"INDEC reserva por secreto estadístico las exportaciones de estos códigos a {d['pais']}: no hay monto publicable.")
        raise Freno(f"INDEC no registra exportaciones de estos códigos"
                    + (f" a {d['pais']}" if pais else "") + f" en {periodo(mes)} de {anio}.")
    d["nombre"] = nombre or (next(iter(codigos.values())) if len(codigos) == 1 else "grupo " + " ".join(args))
    d["aclaracion"] = aclaracion_de(d["nombre"])
    d["cotejo"] = cotejar(d, listas[anio])
    return d


def cotejar(d: dict, codigos: list[str]) -> str:
    """Segunda publicación de INDEC: el sistema de consulta del sitio. Compara el total publicado del período."""
    if d["pais"]:
        return "El total por destino sale de la base descargable; el sistema de consulta del sitio no publica más detalle que ese."
    try:
        filas = consulta(d["anio"], codigos, por_pais=False)
    except Freno:
        return "No se pudo cotejar con el sistema de consulta del sitio (no respondió)."
    sitio = sum(f.get("amount") or 0 for f in filas if not f.get("isConfidential") and f["month"] <= d["mes"])
    base_mensual = d.get("pub_total", d["v"])
    if abs(sitio - base_mensual) <= 1000:
        return f"Cotejado con el sistema de consulta del sitio de INDEC: mismo total mensual publicado (US$ {sitio:,.0f}).".replace(",", ".")
    return (f"La tabla mensual de la base descargable publica US$ {base_mensual:,.0f} y el sistema de consulta del sitio US$ {sitio:,.0f}. "
            "La ficha usa la base descargable.").replace(",", ".")


def precio(usd: float, kg: float) -> float | None:
    return usd / (kg / 1000) if kg > 0 else None


def desde_cuando(d: dict, indice: int, malos: set[int] | frozenset = frozenset()) -> int | None:
    """Años consecutivos hacia atrás que el período actual supera; devuelve el más viejo superado.
    Se detiene en el primer año sin dato comparable."""
    actual = acum(d["serie"][d["anio"]], d["mes"])[indice]
    minimos = d.get("minimos") or {}
    techos = (d.get("techo_pais") if d.get("pais") else d.get("techo_total")) or {}
    y = d["anio"] - 1
    while y in d["serie"]:
        if indice == 0 and y in minimos and y not in (d.get("sin_cobertura") or []):
            # en valor se puede comparar aunque el año tenga reservas: mínimo de hoy contra máximo de aquel año
            if not minimos.get(d["anio"], actual) > minimos[y] + techos.get(y, 0.0):
                break
        elif y in malos or not cubre_peso(d, y) or not acum(d["serie"][y], d["mes"])[indice] < actual:
            break
        y -= 1
    return y + 1 if y + 1 < d["anio"] else None


def puesto(dest: dict[str, dict], k: str, techo: dict[str, float] | None = None) -> int | None:
    """Puesto del destino por monto publicado. Devuelve None si hay empate o si lo que INDEC reserva
    (techo por destino) podría cambiar el orden."""
    techo = techo or {}
    if k not in dest or dest[k]["usd"] <= 0:
        return None
    propio = dest[k]["usd"]
    arriba = 0
    for c, r in dest.items():
        if c == k or c.startswith(OCULTO) or r["usd"] <= 0:
            continue
        if r["usd"] > propio + techo.get(k, 0.0):
            arriba += 1
        elif r["usd"] + techo.get(c, 0.0) >= propio:
            return None
    return arriba + 1


def cubre_peso(d: dict, y: int) -> bool:
    """Las toneladas y el valor por tonelada salen de los registros publicados con peso. Valen para un año
    solo si esos registros cubren al menos el 99% de su valor (contando lo máximo que puede haber reservado)."""
    techos = (d.get("techo_pais") if d.get("pais") else d.get("techo_total")) or {}
    reserva = techos.get(y, 0.0)
    publicado = acum(d["serie"].get(y, {}), d["mes"])[0]
    minimo = (d.get("minimos") or {}).get(y, publicado)
    return minimo > 0 and not math.isinf(reserva) and publicado >= 0.99 * (minimo + reserva)


def anios_dudosos(d: dict) -> set[int]:
    """Años cuyo valor publicado es un piso: INDEC reserva una parte que puede pesar."""
    tp, minimos = d.get("techo_pais") or {}, d.get("minimos") or {}
    turbios = {y for y in tp if pesa(minimos.get(y, acum(d["serie"][y], d["mes"])[0]), tp[y])}
    return turbios | set(d.get("anios_piso") or [])


def variacion_destino(d: dict, k: str, usd: float) -> tuple[str, str | None, bool]:
    """(celda del cuadro, cómo se dice en el texto o None si no se puede afirmar, hay reserva que pesa)."""
    b = d["dest0"].get(k, {}).get("usd", 0.0)
    h, h0 = (d.get("techo") or {}).get(k, 0.0), (d.get("techo0") or {}).get(k, 0.0)
    material = pesa(usd, h) or pesa(b, h0)
    if b <= 0:
        return ("n/c" if h0 > 0 else "—"), None, material
    if not math.isinf(h + h0) and pc(var(usd, b + h0)) == pc(var(usd + h, b)):
        return pc(var(usd, b)), pc(var(usd, b)), material   # la reserva no cambia el porcentaje que se muestra
    if math.isinf(h0):
        return "n/c", None, True
    piso = var(usd, b + h0)   # peor caso: el año anterior vendió todo lo que INDEC pudo reservarle
    if piso > 0:
        return "≥ " + pc(piso), "al menos " + pc(piso), True
    return "n/c", None, True


def elegidos_destinos(d: dict) -> list[tuple[str, dict]]:
    orden = sorted(d["dest"].items(), key=lambda kv: -kv[1]["usd"])
    elegidos = orden[:FILAS_DESTINOS_PAIS if d["pais"] else FILAS_DESTINOS]
    if d["pais"] and all(k != d["clave_pais"] for k, _ in elegidos):
        elegidos = elegidos[:-1] + [kv for kv in orden if kv[0] == d["clave_pais"]]
    return elegidos


def lectura(d: dict) -> tuple[str, list[str], list[str]]:
    """Titular, puntos a favor (solo verdaderos) y advertencias."""
    a, m, n = d["anio"], d["mes"], d["nombre"]
    per = periodo(m)
    dv, dk = var(d["v"], d["v0"]), var(d["kg"], d["kg0"])
    con_peso = cubre_peso(d, a) and cubre_peso(d, a - 1)   # si no, no se informan toneladas ni valor por tonelada
    p, p0 = precio(d.get("v_pub", d["v"]), d["kg"]), precio(d.get("v0_pub", d["v0"]), d["kg0"])   # sobre lo publicado con peso
    if not con_peso:
        p = p0 = dk = None
    dp = var(p, p0) if p and p0 else None
    a_pais = f" a {d['pais']}" if d["pais"] else ""
    # Con varios códigos el cociente dólares/tonelada mezcla productos distintos: es un valor medio, no un precio.
    vm = "valor medio" if len(d["codigos"]) > 1 else "precio medio"
    tp = d.get("techo_pais") or {}
    dudosos = anios_dudosos(d)
    reservas = tp if d["pais"] else (d.get("techo_total") or {})
    res, res0 = reservas.get(a, 0.0), reservas.get(a - 1, 0.0)
    # Variación mínima y máxima demostrables. Si las reservas la mueven poco, la ficha sale completa y dice el rango.
    bajo = var(d["v"], d["v0"] + res0) if not math.isinf(res0) and d["v0"] + res0 > 0 else None
    alto = var(d["v"] + res, d["v0"]) if not math.isinf(res) and d["v0"] > 0 else None
    casi = (a in dudosos or a - 1 in dudosos) and bajo is not None and alto is not None and alto - bajo <= MARGEN_VAR
    valor = f"US$ {musd(d['v'])} millones"
    variacion = f"{pc(dv)} interanual"
    mas = d["v"] - d["v0"]
    if casi:
        if musd(d["v"]) != musd(d["v"] + res):
            valor = f"entre US$ {musd(d['v'])} y US$ {musd(d['v'] + res)} millones"
        if pc(bajo) != pc(alto):
            variacion = f"al menos {pc(bajo)} interanual" if bajo > 0 else f"entre {pc(bajo)} y {pc(alto)} interanual"
        dv = bajo if bajo > 0 else (alto if alto < 0 else None)   # para decidir los puntos se usa el lado prudente
        mas = d["v"] - d["v0"] - res0
        if dv is not None and dv > 0 and mas >= 0.1e6:
            variacion += f", {'al menos ' if res0 > 0 and musd(mas) != musd(mas + res0 + res) else ''}US$ {musd(mas)} millones más"
    elif dv is not None and dv > 0 and mas >= 0.1e6:
        variacion += f", US$ {musd(mas)} millones más"
    titular = f"En {per} de {a}, Argentina exportó {valor} de {n}{a_pais} ({variacion})"
    if p:
        titular += f": {miles(d['kg'] / 1000)} toneladas ({pc(dk)}) a un {vm} de US$ {miles(p)} por tonelada ({pc(dp)})"
    titular += "."

    if (a in dudosos or a - 1 in dudosos) and not casi:
        # Lo reservado puede cambiar el número: se informa un rango si es angosto, o un piso si no.
        tt = tp if d["pais"] else (d.get("techo_total") or {})
        h, h0 = tt.get(a, math.inf), tt.get(a - 1, math.inf)
        piso, piso0 = (d.get("minimos") or {}).get(a, d["v"]), (d.get("minimos") or {}).get(a - 1, d["v0"])
        hacia = f" hacia {d['pais']}" if d["pais"] else ""
        oculto = f"INDEC reserva por secreto estadístico parte de los meses de este producto{hacia}: lo publicado es un piso."
        acotado = not (math.isinf(h) or math.isinf(h0))
        if acotado:
            oculto += (" Lo reservado puede sumar hasta " + fb.enumerar(
                [f"US$ {musd(x)} millones en {y}" for x, y in ((h, str(a)), (h0, f"igual período de {a - 1}")) if x >= 0.05e6]) + ".")
        else:
            oculto += " Lo reservado no se puede acotar con datos públicos."
        cuadros = "Los cuadros muestran lo publicado, que es un piso."
        if bajo is not None and alto is not None and alto - bajo <= MARGEN_RANGO:
            fino = d["v"] + h < 100e6   # en montos chicos el rango se lee mejor con un decimal
            cifra = (lambda x: f"{x / 1e6:.1f}".replace(".", ",")) if fino else musd
            monto = f"entre US$ {cifra(piso)} y US$ {cifra(d['v'] + h)} millones" if cifra(piso) != cifra(d["v"] + h) else f"US$ {cifra(piso)} millones"
            titular = (f"En {per} de {a}, Argentina exportó {monto} de {n}{a_pais}: la variación interanual está entre {pct(bajo)} y {pct(alto)}.")
            aviso = ("Se informan rangos porque el dato exacto no es público: los límites salen de las bandas que publica INDEC "
                     "para cada celda reservada. " + cuadros)
            return titular, ([] if d["pais"] else _crecen(d)), [oculto, aviso] + _leyenda(d) + (
                [INTERNO + f"la variación puede ser negativa (hasta {pct(bajo)}): no presentarla como suba."] if bajo < 0 < alto else [])
        titular = (f"En {per} de {a}, Argentina exportó al menos US$ {musd(piso)} millones de {n}{a_pais}, según lo que INDEC publica"
                   + (" por destino." if d["pais"] else "."))
        return titular, ([] if d["pais"] else _crecen(d)), [oculto, "Por eso no se calculan variaciones ni se comparan períodos. " + cuadros] + _leyenda(d) + (
            [INTERNO + "para este cruce conviene la ficha bilateral del país, que usa otra consulta de INDEC."] if d["pais"] else [])
    malos = dudosos | set(d.get("sin_cobertura") or [])
    if d["pais"]:
        anual_ok = not pesa(d.get("anual0", acum(d["serie"][a - 1])[0]), d.get("techo_pais_anual0", 0.0))
    else:
        anual_ok = not d.get("anual0_piso")

    # El titular ya dice valor, diferencia, toneladas y valor por tonelada: los puntos agregan información, no lo repiten.
    f: list[str] = []
    estable = dk is not None and abs(dk) < fb.ESTABLE_PCT
    if dv is not None and dv < 0 and dp is not None and dk is not None:
        if estable and dk >= 0 and dp < 0:
            f.append(f"El volumen se sostuvo ({miles(d['kg'] / 1000)} toneladas, {pct(dk)}); el {vm} por tonelada bajó {pct(dp, signo=False)}.")
        elif not estable and dk > 0:
            f.append(f"Se exportó más volumen: {miles((d['kg'] - d['kg0']) / 1000)} toneladas más ({pc(dk)}), con un {vm} por tonelada {pct(-dp, signo=False)} menor.")

    def alcance(y: int) -> str:
        return f"de los últimos {a - y + 1} años ({y}-{a})" if y == a - ANIOS_SERIE else f"desde {y}"

    hitos: list[str] = []
    hace = {i: desde_cuando(d, i, malos) for i in (0, 1)}
    vale = {i: hace[i] is not None and a - hace[i] >= MIN_ANIOS_RECORD for i in (0, 1)}
    if vale[0] and vale[1] and hace[0] == hace[1]:
        hitos.append(f"Es el mayor nivel para {per} {alcance(hace[0])}, en volumen y en valor en dólares corrientes.")
    else:
        if vale[0]:
            hitos.append(f"Es el mayor valor en dólares corrientes para {per} {alcance(hace[0])}.")
        if vale[1]:
            hitos.append(f"Es el mayor volumen para {per} {alcance(hace[1])}.")
    if p and not d.get("sin_peso"):
        y = a - 1
        while y in d["serie"] and y not in malos and cubre_peso(d, y) and (precio(*acum(d["serie"][y], m)) or math.inf) < p:
            y -= 1
        if a - (y + 1) >= MIN_ANIOS_RECORD:
            hitos.append(f"Es el mayor {vm} por tonelada para {per} {alcance(y + 1)}.")
    previos = [acum(d["serie"][y], m)[0] for y in range(a - ANIOS_SERIE, a)]
    prom = sum(previos) / len(previos)
    if prom > 0 and not malos and not vale[0] and var(d["v"], prom) >= MIN_SOBRE_PROMEDIO:
        hitos.append(f"Supera en {pc(var(d['v'], prom), signo=False)} el promedio de {per} de {a - ANIOS_SERIE}-{a - 1} "
                     f"(US$ {musd(prom)} millones, en dólares corrientes).")
    anual0 = d.get("anual0", acum(d["serie"][a - 1])[0])
    supero: list[str] = []
    if m < 12 and anual_ok and d["v"] > anual0 * (1 + fb.MARGEN_SUPERA / 100) > 0:
        # solo cuando ya se pasó el año entero: por debajo del 100% puede ser estacionalidad
        supero.append((f"En {m} meses más que duplicó" if d["v"] >= 2 * anual0 else f"En {m} meses ya superó")
                      + f" el total exportado en todo {a - 1} (US$ {musd(anual0)} millones).")
    reciente: list[str] = []
    if m >= 3:
        q = sum(d["serie"][a].get(k, (0, 0))[0] for k in (m - 2, m - 1, m))
        q0 = sum(d["serie"][a - 1].get(k, (0, 0))[0] for k in (m - 2, m - 1, m))
        # trimestre y no un mes suelto, con base razonable, y solo si mejora la lectura del acumulado
        if q0 >= 0.25 * 3 * d["v0"] / m and q > q0 and (dv is None or var(q, q0) > dv + 1):
            reciente.append(f"En el último trimestre ({fb.MESES[m - 3]}-{fb.MESES[m - 1]}) el valor creció {pc(var(q, q0), signo=False)} interanual, a US$ {musd(q)} millones.")

    av: list[str] = []
    if d["pais"]:
        k = d["clave_pais"]
        pos, pos0 = puesto(d["dest"], k, d.get("techo")), puesto(d["dest0"], k, d.get("techo0"))
        tt = d.get("techo_total") or {}   # la participación se da solo si las reservas no cambian el porcentaje que se muestra
        part = participacion(d["v"], tp.get(a, 0.0), d["v_total"], tt.get(a, 0.0))
        part0 = participacion(d["v0"], tp.get(a - 1, 0.0), d["v0_total"], tt.get(a - 1, 0.0))
        if pos and part is not None and pos <= len(fb.ORD_APOC):
            titular += (f" {d['pais']} es el {fb.ORD_APOC[pos - 1]} destino de {n}, con el {pct(part, signo=False)} del total exportado.")
        elif pos and part is not None:
            titular += (f" {d['pais']} ocupa el puesto {pos} entre los destinos de {n}, con el {pct(part, signo=False)} del total exportado.")
        elif part is not None:
            titular += f" {d['pais']} recibe el {pct(part, signo=False)} del total exportado de {n}."
        f += supero
        if pos and pos0 and pos < pos0:
            f.append(f"{d['pais']} subió del puesto {pos0} al {pos} entre los destinos de {n}.")
        if part is not None and part0 is not None and part > part0 + 0.5:
            f.append(f"Su participación en las exportaciones de {n} subió de {pct(part0, signo=False)} a {pct(part, signo=False)}.")
        dvt = var(d["v_total"], d["v0_total"])
        if dv is not None and dv > 0 and dvt is not None and dvt < 0:
            f.append(f"Las ventas a {d['pais']} crecieron mientras el total exportado de {n} cayó {pct(dvt, signo=False)}.")
        pt = precio(d["v_total"], d.get("kg_total", 0.0))
        if p and pt and not d.get("sin_peso") and var(p, pt) >= fb.ESTABLE_PCT:
            f.append(f"A {d['pais']} se vendió a US$ {miles(p)} por tonelada, {pct(var(p, pt), signo=False)} por encima del promedio de todos los destinos (US$ {miles(pt)}).")
        if d["conf_pais"]:
            av.append(f"INDEC reserva por secreto estadístico algunos registros hacia {d['pais']}: según sus bandas suman menos de "
                      f"US$ {musd(max(tp.get(a, 0.0) + tp.get(a - 1, 0.0), 0.1e6))} millones entre {a - 1} y {a} y no cambian las cifras que se muestran. "
                      "Las toneladas y el valor por tonelada corresponden a lo publicado.")
    else:
        visibles = {k for k, _ in elegidos_destinos(d)}   # el texto solo nombra destinos que están en el cuadro
        f += supero + _crecen(d)
        f += hitos + reciente
        hitos, reciente = [], []
        techo0 = d.get("techo0") or {}
        nuevos = sorted(((r["usd"], r["nombre"]) for k, r in d["dest"].items()
                         if r["usd"] >= MIN_NUEVO_MUSD * 1e6 and d["dest0"].get(k, {}).get("usd", 0.0) == 0
                         and k in visibles and not k.startswith(OCULTO) and r["nombre"] not in d["conf_paises"]
                         and techo0.get(k, 0.0) == 0), reverse=True)
        if nuevos:
            f.append(f"Destinos sin ventas en {per} de {a - 1}: " + fb.enumerar(
                [f"{nom} (US$ {musd(u)} millones)" for u, nom in nuevos[:3]]) + ".")
        n1 = sum(1 for k, r in d["dest"].items() if r["usd"] > 0 and not k.startswith(OCULTO))
        n0 = sum(1 for k, r in d["dest0"].items() if r["usd"] > 0 and not k.startswith(OCULTO))
        if n1 > n0 and not d["conf_paises"]:
            f.append(f"Llegó a {n1} destinos, contra {n0} un año antes.")
        if d["conf_paises"]:
            av.append(INTERNO + f"INDEC reserva por secreto estadístico parte del detalle de {len(d['conf_paises'])} destinos. No abrir ni repartir la línea «Confidencial».")
        if d["conf_tot"]:
            av.append("INDEC reserva algunos registros a nivel de producto: según sus bandas, no alcanzan a cambiar el total que se muestra.")
    f += hitos + reciente
    av += _leyenda(d)

    if d.get("sin_cobertura"):
        av.append("s/d: sin datos comparables para " + fb.enumerar([str(y) for y in d["sin_cobertura"]])
                  + " (cambio de nomenclatura o sin registros).")
    if d.get("sin_peso"):
        av.append("INDEC publica parte de estas ventas sin peso: no se calculan toneladas ni valor por tonelada.")
    if d["v0"] < 1e6:
        av.append(f"La base de comparación es chica (US$ {musd(d['v0'])} millones): los porcentajes exageran.")
    if dv is not None and dv < 0 and f:
        av.append(INTERNO + f"El valor cae {pct(dv, signo=False)}: los puntos a favor acompañan ese dato, no lo reemplazan.")
    if not f:
        av.append(INTERNO + "Ningún indicador calculado es favorable en este período. No forzar una lectura positiva.")
    return titular, f, av


def participacion(valor: float, reserva: float, total: float, reserva_total: float) -> float | None:
    """Porcentaje del total, o None si las reservas pueden cambiar el porcentaje que se muestra."""
    if total <= 0 or math.isinf(reserva) or math.isinf(reserva_total):
        return None
    bajo, alto = valor / (total + reserva_total) * 100, min((valor + reserva) / total * 100, 100.0)
    return valor / total * 100 if pct(bajo, signo=False) == pct(alto, signo=False) else None


def _crecen(d: dict) -> list[str]:
    """Destinos del cuadro cuyas ventas crecen de manera demostrable."""
    visibles = {k for k, _ in elegidos_destinos(d)}
    crecen = []
    for k, x in d["dest"].items():
        if k.startswith(OCULTO) or k not in visibles:
            continue
        b = d["dest0"].get(k, {}).get("usd", 0.0)
        _, dicho, _ = variacion_destino(d, k, x["usd"])
        if dicho and x["usd"] >= MIN_DESTINO_MUSD * 1e6 and b >= MIN_BASE_MUSD * 1e6 and x["usd"] > b:
            crecen.append((x["usd"] - b, x["nombre"], dicho, x["usd"]))
    crecen.sort(reverse=True)
    if not crecen:
        return []
    return ["Crecen las ventas a " + fb.enumerar([f"{nom} ({dvar}, US$ {musd(u)} millones)" for _, nom, dvar, u in crecen[:3]]) + "."]


def _leyenda(d: dict) -> list[str]:
    """Explica las marcas de los dos cuadros, solo las que aparecen."""
    filas = filas_destinos(d)
    nombres, variaciones = [x[0] for x in filas], [x[3] for x in filas]
    partes = []
    if any(x.endswith("*") for x in nombres):
        partes.append("* Destinos con registros parcialmente reservados por secreto estadístico, que INDEC agrupa en «Confidencial»: "
                      "su monto es un piso, ya está contado dentro de esa línea, y algún destino puede figurar más abajo o no figurar.")
    if any(x.startswith("≥") for x in variaciones):
        partes.append("«≥»: crecimiento mínimo comprobable.")
    if "n/c" in variaciones:
        partes.append("«n/c»: variación no comparable por esa reserva.")
    if "—" in variaciones:
        partes.append(f"«—»: sin ventas publicadas en igual período de {d['anio'] - 1}.")
    if anios_dudosos(d):
        partes.append("Años con * en la serie: INDEC reserva parte de los registros; «≥» indica el mínimo demostrable"
                      + (" («s/d» si no publica nada)." if any(x[1] == "s/d" for x in filas_serie(d)) else "."))
    return [" ".join(partes)] if partes else []


def filas_destinos(d: dict) -> list[list[str]]:
    """Principales destinos; con --pais, ese destino va siempre y lleva una flecha."""
    filas = []
    tt = d.get("techo_total") or {}
    h, h0 = tt.get(d["anio"], 0.0), tt.get(d["anio"] - 1, 0.0)
    for k, r in elegidos_destinos(d):
        celda, _, material = variacion_destino(d, k, r["usd"])
        marca = " (INDEC)" if k.startswith(OCULTO) else "*" if material else ""
        nombre = ("▶ " if d["pais"] and k == d["clave_pais"] else "") + r["nombre"] + marca
        parte = participacion(r["usd"], (d.get("techo") or {}).get(k, 0.0), d["v_total"], h)
        filas.append([nombre, musd(r["usd"]), "n/c" if parte is None else pct(parte, signo=False), celda])
    piso = var(d["v_total"], d["v0_total"] + h0) if not math.isinf(h0) and d["v0_total"] + h0 > 0 else None
    techo_var = var(d["v_total"] + h, d["v0_total"]) if not math.isinf(h) and d["v0_total"] > 0 else None
    if piso is not None and techo_var is not None and pc(piso) == pc(techo_var):
        variacion = pc(piso)
    else:   # la variación del total como mínimo demostrable
        variacion = "≥ " + pc(piso) if piso is not None and piso > 0 else "n/c"
    total = musd(d["v_total"])
    if d.get("total_dudoso"):   # el total es un rango: se muestra así
        total += " o más" if math.isinf(h) else f" a {musd(d['v_total'] + h)}"
    filas.append(["Total exportado", total, "100,0%", variacion])
    return filas


def filas_serie(d: dict) -> list[list[str]]:
    filas = []
    dudosos = anios_dudosos(d)
    for y in sorted(d["serie"]):
        if y in (d.get("sin_cobertura") or []):
            filas.append([str(y), "s/d", "s/d", "s/d", "s/d"])
            continue
        publicado, k = acum(d["serie"][y], d["mes"])
        u = (d.get("minimos") or {}).get(y, publicado)
        etiqueta = f"{y}*" if y in dudosos else str(y)
        anual, ancho = (d.get("anuales") or {}).get(y, (acum(d["serie"][y])[0], 0.0))
        completo = "—" if y >= d["anio"] else ("≥ " if pesa(anual, ancho) else "") + musd(anual)
        if y in dudosos and u <= 0:
            filas.append([etiqueta, "s/d", "s/d", "s/d", completo])
            continue
        pr = precio(publicado, k) if cubre_peso(d, y) else None   # toneladas y valor por tonelada: solo si lo publicado con peso cubre el año
        filas.append([etiqueta, ("≥ " if y in dudosos else "") + musd(u), miles(k / 1000) if pr else "s/d", miles(pr) if pr else "s/d", completo])
    return filas


def cobertura(d: dict) -> str:
    """«Cobertura: posición NCM 04090000.» o «Cobertura: 10 posiciones NCM de ocho dígitos (partidas 0201 y 0202).»"""
    codigos, args = sorted(d["codigos"]), [limpiar_codigo(x) for x in d["args"]]
    extra = f"; {d['aclaracion']}" if d.get("aclaracion") else ""
    if len(codigos) == 1:
        return f"Cobertura: posición NCM {codigos[0]}" + (f" ({d['aclaracion']})." if d.get("aclaracion") else ".")
    clases = {2: ("capítulo", "capítulos"), 4: ("partida", "partidas"), 6: ("subpartida", "subpartidas"), 8: ("posición", "posiciones")}
    largos = {len(x) for x in args}
    uno, varios = clases[largos.pop()] if len(largos) == 1 else ("código", "códigos")
    return (f"Cobertura: {len(codigos)} posiciones NCM de ocho dígitos ({uno if len(args) == 1 else varios} "
            f"{fb.enumerar(args)}{extra}).")


def aclaracion_de(nombre: str) -> str:
    """Tercera columna de productos_comunes.csv: qué incluye el grupo, si conviene decirlo."""
    archivo = fb.AQUI / "productos_comunes.csv"
    if not archivo.exists():
        return ""
    import csv
    with archivo.open(encoding="utf-8", newline="") as f:
        for fila in csv.DictReader(f, delimiter=";"):
            if fb.sin_tildes(fila.get("nombre") or "") == fb.sin_tildes(nombre):
                return (fila.get("aclaracion") or "").strip()
    return ""


def _md(encabezado: list[str], filas: list[list[str]]) -> list[str]:
    return (["| " + " | ".join(encabezado) + " |", "|---|" + "---:|" * (len(encabezado) - 1)]
            + ["| " + " | ".join(f) + " |" for f in filas])


def escribir(d: dict, destino: Path) -> str:
    a, m = d["anio"], d["mes"]
    titular, favor, av = lectura(d)
    a_pais = f" a {d['pais']}" if d["pais"] else ""
    import marca
    L = [f"# Exportaciones de {d['nombre']}{a_pais} · {marca.NOMBRE}", "",
         f"Fuente: INDEC ({fb.SITIO}), consulta por producto. Exportaciones FOB. "
         f"Período: {periodo(m)} de {a}, contra igual período de {a - 1}. Consulta: {d['consulta']:%d/%m/%Y %H:%M}.", "",
         "## Titular", "", titular, "", "## Puntos a favor (verificados)", ""]
    L += [f"- {x}" for x in favor] or ["- Ninguno."]
    L += ["", "## Para no leer de más", ""]
    L += [f"- {x}" for x in av] or ["- Sin advertencias."]
    L += ["", f"## Principales destinos de {d['nombre']}, {periodo(m)} de {a}", ""]
    L += _md(["Destino", "US$ millones", "Participación", "Var. i.a."], filas_destinos(d))
    L += ["", "## Serie" + a_pais, ""]
    L += _md(["Año", f"{periodo(m, corto=True)} (US$ millones)", "Toneladas", "US$ por tonelada", "Año completo (US$ millones)"], filas_serie(d))
    L += ["", "## Códigos incluidos", ""]
    L += [f"- {c}: {t}" for c, t in sorted(d["codigos"].items())]
    L += ["", "Descripciones textuales del nomenclador de INDEC. Valores en dólares corrientes.", "",
          "## Cómo verificar estas cifras", "",
          f"1. Bajar de https://comex.indec.gob.ar/files/zips/ los archivos {fb.enumerar(d.get('archivos') or [])}.",
          "2. Abrir la tabla «exponm» (mensual, prioriza el producto) o «expona» (acumulada) y filtrar la columna NCM por los códigos de arriba"
          + (f" y la columna Pdes por el código de país de {d['pais']}." if d["pais"] else "."),
          "3. Sumar la columna FOB(USD). Las celdas «s1» a «s10» son reservadas: el «Leame» de la descarga dice el rango de cada una.",
          "", d.get("cotejo", ""),
          "El programa comprueba cada descarga contra el total de control que publica INDEC antes de usarla."]
    texto = "\n".join(L) + "\n"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(texto, encoding="utf-8")
    return texto


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ficha de exportaciones por producto (INDEC).")
    ap.add_argument("codigos", nargs="+", help="códigos NCM o prefijos")
    ap.add_argument("--nombre", help="nombre legible del producto o grupo")
    ap.add_argument("--pais", help="limitar la ficha a un destino (nombre o código ISO)")
    ap.add_argument("--salida", default=str(fb.SALIDAS))
    a = ap.parse_args(argv)
    try:
        pais = nombre_pais = None
        if a.pais:
            pais = fb.buscar_pais(a.pais, fb.paises())
            nombre_pais = fb.ALIAS_PAIS.get(pais["name"], pais["name"])
        d = calcular(a.codigos, a.nombre, pais, nombre_pais)
        limpio = "_".join("".join(c if c.isalnum() else "_" for c in fb.sin_tildes(x)).strip("_")
                          for x in [d["nombre"]] + ([d["pais"]] if d["pais"] else []))[:60]
        base = Path(a.salida) / f"Ficha_Producto_{limpio}"
        import estilo_polonia
        estilo_polonia.escribir_producto(d, base.with_suffix(".docx"))   # primero el Word: si está abierto, no se toca nada
        try:
            escribir(d, base.with_suffix(".md"))
        except OSError:
            print("AVISO: la ficha se guardó, pero no pude guardar el archivo de texto que la acompaña.")
        paginas = fb.contar_paginas(base.with_suffix(".docx"))
    except Freno as e:
        print(f"FRENO: {e}", file=sys.stderr)
        return 2
    print(f"Ficha: {base.with_suffix('.docx')}")
    print(f"Texto y códigos: {base.with_suffix('.md')}")
    if paginas != 1:
        print("AVISO: " + ("no se pudo contar las páginas con Word." if paginas is None else f"la ficha ocupa {paginas} páginas."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
