"""Chequeo en vivo (usa red): compara las dos publicaciones de INDEC.

La base de datos descargable (archivos .zip, con totales de control) es la fuente de las fichas.
El sistema de consulta del sitio es la segunda publicación. Este programa las compara:

A. Total exportado e importado por país (año anterior completo y acumulado del año en curso).
B. Para los principales productos de exportación de cada país: lo publicado mes a mes hacia ese país.
C. Los diez principales productos que muestra la pantalla «Socios comerciales» contra la base.

Al leer cada archivo, además, se comprueba que cierre con el total de control que publica INDEC.

Uso: python -P chequeo_en_vivo.py [ISO ...]      (por defecto BR US CN CL IN DE)
Sale con código 1 si A o B tienen diferencias. Las diferencias de C se informan: son del sitio, no de la base.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import base_indec as base  # noqa: E402
import ficha_bilateral as fb  # noqa: E402
import ficha_producto as fp  # noqa: E402

TOLERANCIA_USD = 1000.0
PRODUCTOS_POR_PAIS = 4


def main(argv=None) -> int:
    isos = [a.upper() for a in (argv if argv is not None else sys.argv[1:])] or ["BR", "US", "CN", "CL", "IN", "DE"]
    anio, mes, version = base.versiones()
    catalogo = fb.paises()
    fallas = comparados = 0
    diferencias_sitio = []
    print(f"Datos de INDEC hasta {fb.periodo(mes)} de {anio}. Tolerancia: US$ {TOLERANCIA_USD:,.0f}.\n")
    for iso in isos:
        pais = fb.buscar_pais(iso, catalogo)
        ids = {str(p["_id"]) for p in catalogo if p.get("iso2") == iso}
        print(f"== {pais['name']}")
        for y in (anio - 1, anio):
            x_sitio, m_sitio = fb.total_pais(y, iso)
            for flujo, tabla, sitio in (("exportaciones", "expopa", x_sitio), ("importaciones", "impoa", m_sitio)):
                diez, total = base.principales(base.tabla(tabla, y, version.get(y, "")), ids)
                ok = abs(total - sitio) * 1e6 <= TOLERANCIA_USD
                comparados += 1
                fallas += not ok
                print(f"  A {'OK   ' if ok else 'FALLA'} {y} total {flujo:13} base {total:12.3f}  sitio {sitio:12.3f}")
                del_sitio = {p["codigo"]: p["valor"] for p in fb.top_productos(y, iso)["expo" if flujo == "exportaciones" else "impo"]}
                for p in diez:
                    suyo = del_sitio.get(p["codigo"])
                    if suyo is not None and abs(suyo - p["valor"]) * 1e6 > TOLERANCIA_USD:
                        diferencias_sitio.append(f"{pais['name']} {y} {flujo} NCM {p['codigo']}: base {p['valor']:.3f}, pantalla del sitio {suyo:.3f}")
        # B: lo publicado por mes hacia el país, producto por producto
        diez, _ = base.principales(base.tabla("expopa", anio, version.get(anio, "")), ids)
        codigos = [p["codigo"] for p in diez if not fb.es_confidencial(p["codigo"])][:PRODUCTOS_POR_PAIS]
        filas = fp.consulta(anio, codigos, por_pais=True)
        for c in codigos:
            sitio = sum(f.get("amount") or 0 for f in filas if f["product"]["id"] == c and not f.get("isConfidential")
                        and str((f.get("country") or {}).get("id")) in ids)
            meses = base.Producto(base.tabla("exponm", anio, version.get(anio, "")), {c}).de_un_destino(ids)
            propio = sum(x["publicado"] for x in meses.values())
            ok = abs(sitio - propio) <= TOLERANCIA_USD
            comparados += 1
            fallas += not ok
            print(f"  B {'OK   ' if ok else 'FALLA'} {anio} NCM {c} publicado por mes: base {propio / 1e6:10.3f}  sitio {sitio / 1e6:10.3f}")
    print(f"\n{comparados} comparaciones entre la base descargable y el sistema de consulta, {fallas} fallas.")
    if diferencias_sitio:
        print("\nC. La pantalla «Socios comerciales» del sitio muestra otro valor que la base (la ficha usa la base):")
        for linea in diferencias_sitio:
            print("  - " + linea)
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
