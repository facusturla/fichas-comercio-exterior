"""Diseño de las fichas: Montserrat, azul y celeste, secciones numeradas «01.», cuadros con encabezado
azul y renglones alternados. Contenido corto, de una página. Colores, nombres y plantilla salen de `marca.py`.

Usa la plantilla de `plantilla/` solo por su encabezado, su pie y sus estilos: el cuerpo se descarta y se
escribe de nuevo. (El archivo conserva el nombre del primer diseño, «Polonia».)
"""
from __future__ import annotations

from pathlib import Path

import ficha_bilateral as fb
import marca
from ficha_bilateral import num, pct, periodo, var

PLANTILLA = fb.AQUI / "plantilla" / marca.PLANTILLA
AZUL, GRIS, CELESTE, ALTERNO, LINEA = marca.AZUL, marca.TINTA2, marca.CELESTE, marca.ALTERNO, marca.LINEA
MAX_PUNTOS = 4  # puntos a favor que entran en la ficha; la lista completa queda en el .md
CUERPO_PT = 10.0


def _tipografia(elemento_rpr, nombre: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    f = elemento_rpr.find(qn("w:rFonts"))
    if f is None:
        f = OxmlElement("w:rFonts")
        elemento_rpr.insert(0, f)
    for k in ("ascii", "hAnsi", "cs", "eastAsia"):
        f.set(qn(f"w:{k}"), nombre)
    for k in ("asciiTheme", "hAnsiTheme", "cstheme", "eastAsiaTheme"):
        f.attrib.pop(qn(f"w:{k}"), None)


def _fuente_run(run, nombre: str) -> None:
    _tipografia(run._r.get_or_add_rPr(), nombre)


def nuevo(tema: str, pie: str, consulta):
    import docx
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    if not PLANTILLA.exists():
        raise fb.Freno(f"Falta la plantilla {PLANTILLA}.")
    marca.instalar_fuentes()   # Word necesita la tipografía Montserrat para escribir y paginar
    doc = docx.Document(str(PLANTILLA))
    cuerpo = doc.element.body
    for el in list(cuerpo):
        if el.tag != qn("w:sectPr"):
            cuerpo.remove(el)
    for nombre, fuente, puntos, color, negrita in (("Normal", marca.TEXTO, CUERPO_PT, marca.TINTA, None),
                                                   ("Title", marca.TITULO, 21, AZUL, False),
                                                   ("Heading 1", marca.ENFASIS, 11.5, AZUL, False)):
        estilo = doc.styles[nombre]
        _tipografia(estilo.element.get_or_add_rPr(), fuente)
        estilo.font.size, estilo.font.bold = Pt(puntos), negrita
        estilo.font.color.rgb = RGBColor.from_string(color)
    s = doc.sections[0]
    enc, pies = s.header.paragraphs[0].runs, s.footer.paragraphs[0].runs
    if len(enc) < 2 or not pies:
        raise fb.Freno("La plantilla cambió su encabezado o pie.")
    # Encabezado: «> sección // fecha»
    enc[0].text = marca.ENCABEZADO
    enc[1].text = f"\t{tema}  //  {fb.MESES[consulta.month - 1].capitalize()} {consulta.year}"
    pies[0].text = f"> {tema}  //  {pie}"
    for p in (s.header.paragraphs[0], s.footer.paragraphs[0]):   # el resto del pie es la franja de la plantilla
        for r in p.runs:
            _fuente_run(r, marca.TEXTO)
            r.font.color.rgb = RGBColor.from_string(GRIS)
    doc._secciones = 0
    return doc


def _parrafo(doc, despues: float = 4.0, estilo: str | None = None):
    from docx.shared import Pt
    p = doc.add_paragraph(style=estilo)
    p.paragraph_format.space_after = Pt(despues)
    return p


def titulo(doc, texto: str, bajada: str) -> None:
    from docx.shared import Pt, RGBColor
    p = _parrafo(doc, 1, "Title")
    p.add_run(texto)
    r = _parrafo(doc, 7).add_run(bajada)
    r.font.color.rgb = RGBColor.from_string(marca.AZUL_COMEX)
    r.font.size = Pt(9.5)


def seccion(doc, texto: str) -> None:
    """Título de sección numerado: «01.» en celeste y el nombre en azul."""
    from docx.shared import RGBColor
    doc._secciones = getattr(doc, "_secciones", 0) + 1
    p = _parrafo(doc, 3, "Heading 1")
    numero = p.add_run(f"{doc._secciones:02d}.  ")
    numero.font.color.rgb = RGBColor.from_string(CELESTE)
    p.add_run(texto)


def parrafo(doc, segmentos, vineta: bool = False) -> None:
    from docx.shared import Cm, RGBColor
    p = _parrafo(doc, 2.5 if vineta else 5)
    if vineta:
        p.paragraph_format.left_indent = Cm(0.45)
        p.paragraph_format.first_line_indent = Cm(-0.35)
        p.add_run("•  ").font.color.rgb = RGBColor.from_string(CELESTE)
    for texto, negrita in ([(segmentos, False)] if isinstance(segmentos, str) else segmentos):
        r = p.add_run(texto)
        if negrita:   # el énfasis es SemiBold en azul, no la negrita común
            _fuente_run(r, marca.ENFASIS)
            r.font.color.rgb = RGBColor.from_string(AZUL)


def nota(doc, texto: str) -> None:
    from docx.shared import Pt, RGBColor
    r = _parrafo(doc, 3).add_run(texto)
    r.font.size = Pt(8.0)
    r.font.color.rgb = RGBColor.from_string(GRIS)


def _celda(celda, texto: str, fondo: str, derecha: bool, negrita: bool, color: str | None, tam: float) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    pr = celda._tc.get_or_add_tcPr()
    bordes = OxmlElement("w:tcBorders")
    abajo = OxmlElement("w:bottom")
    for k, v in (("val", "single"), ("sz", "4"), ("space", "0"), ("color", LINEA)):
        abajo.set(qn(f"w:{k}"), v)
    bordes.append(abajo)
    pr.append(bordes)
    sombra = OxmlElement("w:shd")
    for k, v in (("val", "clear"), ("color", "auto"), ("fill", fondo)):
        sombra.set(qn(f"w:{k}"), v)
    pr.append(sombra)
    p = celda.paragraphs[0]
    p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(2)
    if derecha:
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = p.add_run(texto)
    r.font.size = Pt(tam)
    if negrita:
        _fuente_run(r, marca.ENFASIS)
    if color:
        r.font.color.rgb = RGBColor.from_string(color)


def tabla(doc, encabezado: list[str], filas: list[list[str]], anchos: list[float], derecha: list[bool],
          grupos: list[tuple[str, int]] | None = None, total: bool = False, tam: float = 9.0) -> None:
    """Cuadro con encabezado azul y letras blancas. `grupos` agrega una primera fila de títulos
    unidos (en celeste); `total` resalta la última fila."""
    from docx.shared import Cm

    extra = 1 if grupos else 0
    t = doc.add_table(rows=len(filas) + 1 + extra, cols=len(encabezado))
    t.autofit = False
    for columna, a in zip(t.columns, anchos):
        columna.width = Cm(a)
    for fila in t.rows:
        for c, a in zip(fila.cells, anchos):
            c.width = Cm(a)
    if grupos:
        i = 0
        for texto, n in grupos:
            c = t.rows[0].cells[i].merge(t.rows[0].cells[i + n - 1])
            _celda(c, texto, CELESTE, False, True, "FFFFFF", tam)
            i += n
    for c, texto, d in zip(t.rows[extra].cells, encabezado, derecha):
        _celda(c, texto, AZUL, d, True, "FFFFFF", tam)
    for k, datos in enumerate(filas):
        ultimo = total and k == len(filas) - 1
        fondo = marca.SUAVE if ultimo else ("FFFFFF", ALTERNO)[k % 2]
        for c, texto, d in zip(t.rows[k + 1 + extra].cells, datos, derecha):
            _celda(c, texto, fondo, d, ultimo, AZUL if ultimo else None, tam)
    _parrafo(doc, 0).paragraph_format.line_spacing = 0.5


def _fuente(consulta) -> str:
    return (f"Fuente: INDEC ({fb.SITIO}), consulta del {consulta.day}/{consulta.month}/{consulta.year}. ")


def escribir_bilateral(d: dict, destino: Path) -> None:
    a, p, mes = d["anio"], d["previo"], d["mes"]
    pc = periodo(mes, corto=True)
    doc = nuevo(d["pais"], "Comercio bilateral", d["consulta"])
    titulo(doc, f"Argentina {fb.conjuncion(d['pais'])} {d['pais']}", f"Comercio bilateral de bienes  |  {periodo(mes).capitalize()} de {a}  |  Millones de dólares")

    seccion(doc, "Intercambio comercial")
    parrafo(doc, fb.parrafo_intercambio(d))
    parrafo(doc, fb.parrafo_saldo(d))
    series = [(d["x_prev"], d["x_ig"], d["x_acum"]), (d["m_prev"], d["m_ig"], d["m_acum"])]
    series.append(tuple(x + m for x, m in zip(*series)))
    filas = [[n, num(v0), num(v1), num(v2), pct(var(v2, v1))] for n, (v0, v1, v2) in
             zip(("Exportaciones argentinas FOB", "Importaciones argentinas CIF", "Intercambio de bienes"), series)]
    filas.append(["Saldo para Argentina"] + [num(x - m) for x, m in zip(series[0], series[1])] + [""])
    tabla(doc, ["Millones de dólares", f"Año {p}", f"{pc} {p}", f"{pc} {a}", "Var. interanual"], filas,
          [6.0, 2.7, 2.8, 2.8, 3.5], [False, True, True, True, True], total=True, tam=9.5)

    # Cuadros a lo ancho, con el código y la descripción completa de cada posición arancelaria.
    todas = d["expo"]["filas"] + d["impo"]["filas"]
    for nombre, bloque, texto in (("Exportaciones argentinas FOB: diez principales productos", d["expo"], fb.parrafo_expo(d)),
                                  ("Importaciones argentinas CIF: diez principales productos", d["impo"], fb.parrafo_impo(d))):
        if bloque is d["impo"]:   # cada cuadro entero en su página
            doc.add_page_break()
        seccion(doc, nombre)
        parrafo(doc, texto)
        if not bloque["filas"]:
            continue
        filas = [[x["codigo"] if not fb.es_confidencial(x["codigo"]) else "—", x["nombre"],
                  "—" if x["prev"] is None else num(x["prev"]), num(x["act"])] for x in bloque["filas"]]
        flujo = "exportado a" if bloque is d["expo"] else "importado desde"
        filas.append(["", f"Suma de los diez principales: {pct(bloque['peso'], signo=False)} de lo {flujo} {d['pais']} en {pc.lower()} {a}",
                      "", num(bloque["suma"])])
        tabla(doc, ["NCM", "Descripción de la posición arancelaria", f"Año {p}\nUS$ millones", f"{pc} {a}\nUS$ millones"], filas,
              [2.2, 9.7, 2.8, 3.1], [False, False, True, True], total=True, tam=8.5)

    notas = [f"Fuente: INDEC. Totales por país: sistema de consulta ({fb.SITIO}). Productos: base de datos del comercio exterior de bienes, "
             f"archivos de descarga «exports» e «imports» acumulados de {p} y {a}; consulta del {d['consulta'].day}/{d['consulta'].month}/{d['consulta'].year}. "
             f"Exportaciones FOB, importaciones CIF, dólares corrientes. «Año {p}» es el año completo: "
             f"no se compara con {periodo(mes)} de {a}. Las sumas pueden diferir levemente por redondeo."]
    if any(x["prev"] is None for x in todas):
        notas.append(f"—: sin registro publicado en {p}.")
    if any(fb.es_confidencial(x["codigo"]) for x in todas):
        notas.append("* Resto del capítulo que INDEC publica agrupado por secreto estadístico: reúne varias posiciones.")
    nota(doc, " ".join(notas))
    fb.guardar_word(doc, destino)


def escribir_producto(d: dict, destino: Path) -> None:
    import ficha_producto as fp

    a, m = d["anio"], d["mes"]
    tema = d["nombre"].capitalize() + (f" · {d['pais']}" if d.get("pais") else "")
    titular, favor, avisos = fp.lectura(d)
    doc = nuevo(tema, "Exportaciones por producto", d["consulta"])
    titulo(doc, f"Exportaciones de {d['nombre']}" + (f" a {d['pais']}" if d.get("pais") else ""),
           f"Exportaciones argentinas FOB  |  {periodo(m).capitalize()} de {a} contra igual período de {a - 1}  |  Dólares corrientes")
    seccion(doc, "Lectura")
    parrafo(doc, [(titular, True)])
    for x in favor[:MAX_PUNTOS]:
        parrafo(doc, x, vineta=True)

    def destinos():
        seccion(doc, f"Principales destinos de {d['nombre']}, {periodo(m)} de {a}")
        tabla(doc, ["Destino", "US$ millones", "Participación", "Var. i.a."], fp.filas_destinos(d),
              [8.8, 3.0, 3.0, 3.0], [False, True, True, True], total=True)

    def serie():
        seccion(doc, f"Serie: exportaciones de {d['nombre']}" + (f" a {d['pais']}" if d.get("pais") else "")
                + (" (lo publicado)" if fp.anios_dudosos(d) else ""))
        tabla(doc, ["Año", f"{periodo(m, corto=True)} (US$ mill.)", "Toneladas", "US$ por tonelada", "Año completo (US$ mill.)"],
              fp.filas_serie(d), [2.0, 3.6, 3.6, 3.6, 5.0], [False, True, True, True, True])

    # con país, primero lo propio del país y después el contexto
    for bloque in ((serie, destinos) if d.get("pais") else (destinos, serie)):
        bloque()
    for x in fp.externas(avisos):
        nota(doc, x)
    nota(doc, f"Fuente: INDEC, base de datos del comercio exterior de bienes ({fb.SITIO}), archivos «exports» mensuales y acumulados; "
              f"consulta del {d['consulta'].day}/{d['consulta'].month}/{d['consulta'].year}. " + fp.cobertura(d)
              + " Toneladas y valor por tonelada: sobre los registros publicados con peso.")
    fb.guardar_word(doc, destino)
