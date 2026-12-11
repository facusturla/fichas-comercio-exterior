"""Pruebas sin red, con datos sintéticos. Correr: python -m unittest test_ficha -v"""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import ficha_bilateral as fb


def fila(codigo, nombre, act, prev):
    return {"codigo": codigo, "nombre": nombre, "descripcion": nombre, "act": act, "prev": prev}


def caso(**cambios):
    expo = [fila(f"0000000{k}", f"Producto {k}", 100 - k * 5, 90 - k * 5) for k in range(10)]
    impo = [fila(f"1000000{k}", f"Insumo {k}", 30 - k, 28 - k) for k in range(10)]
    d = dict(pais="Paislandia", iso="PL", codigo=1, anio=2026, previo=2025, mes=9,
             x_acum=1000.0, m_acum=800.0, x_prev=1200.0, m_prev=1100.0, x_ig=900.0, m_ig=810.0,
             pos=4, pos_prev=6, arriba="Chile", abajo="India", n_destinos=170,
             expo={"filas": expo, "suma": sum(f["act"] for f in expo), "peso": 77.5},
             impo={"filas": impo, "suma": sum(f["act"] for f in impo), "peso": 31.9},
             controles=[], avisos=[], version_act="2026-10-16", version_prev="2026-03-19",
             consulta=datetime(2026, 11, 11, 10, 0))
    d.update(cambios)
    return d


def texto(segmentos):
    return "".join(t for t, _ in segmentos)


class Formato(unittest.TestCase):
    def test_numeros(self):
        self.assertEqual(fb.num(7571.18), "7.571")
        self.assertEqual(fb.num(-5641.2), "−5.641")
        self.assertEqual(fb.num(3.44), "3,4")
        self.assertEqual(fb.num(-0.01), "0,0")

    def test_porcentajes(self):
        self.assertEqual(fb.pct(35.97), "+36,0%")
        self.assertEqual(fb.pct(-2.06), "−2,1%")
        self.assertEqual(fb.pct(None), "s/d")
        self.assertIsNone(fb.var(10, 0))

    def test_periodo(self):
        self.assertEqual(fb.periodo(9), "enero-septiembre")
        self.assertEqual(fb.periodo(9, corto=True), "Ene-sep")
        self.assertEqual(fb.periodo(1), "enero")

    def test_enumerar(self):
        self.assertEqual(fb.enumerar(["trigo", "maíz", "soja"]), "trigo, maíz y soja")
        self.assertEqual(fb.enumerar(["trigo", "insumos"]), "trigo e insumos")
        self.assertEqual(fb.enumerar(["trigo", "hierro y acero"]), "trigo y hierro y acero")

    def test_nombres(self):
        self.assertEqual(fb.nombre_producto({"codigo": "71999999", "descripcion": "x"}), "Metales preciosos (cap. 71)*")
        # el cuadro lleva la descripción completa de la posición, con las abreviaturas de INDEC desplegadas
        cruda = "Vehículos p/transporte de mercancías,de peso total c/carga máxima <= a 5 t.,c/motor de émbolo,ncop."
        completa = fb.nombre_producto({"codigo": "87042190", "descripcion": cruda})
        self.assertEqual(completa, "Vehículos para transporte de mercancías, de peso total con carga máxima ≤ a 5 t., "
                                   "con motor de émbolo, no comprendidos en otra parte")
        # dentro de una oración va su primera parte
        self.assertEqual(fb.en_texto(completa), "vehículos para transporte de mercancías")
        self.assertEqual(fb.en_texto("GLP envasado"), "GLP envasado")
        self.assertEqual(fb.en_texto("Metales preciosos (cap. 71)*"), "los rubros reservados de metales preciosos (cap. 71)")
        self.assertEqual(fb.nombre_producto({"codigo": "12345678", "descripcion": ""}), "Posición 12345678")
        self.assertEqual(fb.conjuncion("India"), "e")
        self.assertEqual(fb.conjuncion("Hierro y acero"), "y")
        self.assertEqual(fb.conjuncion("Brasil"), "y")
        self.assertEqual(fb.agrupar(["autos nafteros 1,0 a 1,5 L", "autos nafteros hasta 1,0 L", "energía eléctrica", "autos nafteros 1,5 a 3,0 L"]),
                         ["autos nafteros (tres posiciones)", "energía eléctrica"])
        self.assertEqual(fb.agrupar(["motos de 125 a 250 cm³", "motos de 50 a 125 cm³", "trigo"]), ["motos (dos posiciones)", "trigo"])
        self.assertEqual(fb.agrupar(["aceite de soja", "aceite de girasol", "producto 1", "producto 2"]),
                         ["aceite de soja", "aceite de girasol", "producto 1", "producto 2"])

class Redaccion(unittest.TestCase):
    def test_superavit_que_supera_el_anual(self):
        t = texto(fb.parrafo_saldo(caso()))
        self.assertIn("superávit para Argentina alcanzó US$ 200 millones", t)
        self.assertIn("frente a US$ 90 millones", t)
        self.assertIn("ya supera el de todo 2025 (US$ 100 millones)", t)

    def test_deficit_que_se_achica_se_dice_como_mejora(self):
        t = texto(fb.parrafo_saldo(caso(x_acum=700.0, x_ig=500.0)))
        self.assertIn("déficit para Argentina se redujo a US$ 100 millones", t)
        self.assertIn("desde US$ 310 millones en igual período de 2025 (−67,7%)", t)
        # un déficit que crece no «supera» nada
        t = texto(fb.parrafo_saldo(caso(x_acum=300.0, x_prev=1000.0)))
        self.assertNotIn("supera", t)

    def test_exportaciones_que_ya_superaron_el_ano_anterior(self):
        t = texto(fb.parrafo_intercambio(caso(x_acum=1300.0)))
        self.assertIn("En 9 meses, las exportaciones ya superaron las de todo 2025 (US$ 1.200 millones).", t)
        self.assertNotIn("superaron", texto(fb.parrafo_intercambio(caso())))
        self.assertNotIn("del registrado en todo", texto(fb.parrafo_intercambio(caso())))

    def test_cambio_de_signo(self):
        t = texto(fb.parrafo_saldo(caso(x_acum=700.0)))
        self.assertIn("déficit para Argentina alcanzó US$ 100 millones", t)
        self.assertIn("frente a un superávit de US$ 90 millones", t)
        self.assertNotIn("supera", t)

    def test_estable_crece_y_cae(self):
        t = texto(fb.parrafo_intercambio(caso()))
        self.assertIn("cuarto destino", t)
        self.assertIn("detrás de Chile y por delante de India", t)
        self.assertIn("había sido el sexto", t)
        self.assertIn("exportaciones crecieron 11,1% interanual", t)
        self.assertIn("importaciones se mantuvieron estables (US$ 800 millones; −1,2%)", t)
        t = texto(fb.parrafo_intercambio(caso(m_acum=500.0)))
        self.assertIn("importaciones cayeron 38,3% interanual", t)

    def test_con_capitulos_reservados_no_califica_la_concentracion(self):
        d = caso()
        d["expo"]["filas"][1].update(codigo="87999999", nombre="Vehículos (cap. 87)*")
        d["expo"]["filas"][2].update(codigo="97019100", nombre="Pinturas y dibujos", prev=None)
        d["expo"]["filas"][3]["prev"] = None
        t = texto(fb.parrafo_expo(d))
        self.assertNotIn("concentradas", t)
        self.assertIn("Los diez principales rubros explicaron el 77,5% de las ventas", t)
        self.assertIn("incluyeron un capítulo agrupado por secreto estadístico", t)
        # las obras de arte no se nombran en el texto ni como novedad; el capítulo reservado se nombra como tal
        self.assertIn("siguieron los rubros reservados de vehículos (cap. 87), producto 3 y producto 4", t)
        self.assertNotIn("inturas", t)
        self.assertIn("Entró a los diez principales respecto de 2025: producto 3", t)
        self.assertNotIn("más diversificadas", texto(fb.parrafo_impo(d)))
        self.assertIn("En las importaciones, los diez principales productos explicaron el 31,9% de las compras.", texto(fb.parrafo_impo(d)))

    def test_no_exagera_un_empate_ni_una_novedad_chica(self):
        # superávit 200 contra 199 de todo el año anterior: empate, no «ya supera»
        t = texto(fb.parrafo_saldo(caso(x_prev=1299.0)))
        self.assertNotIn("supera", t)
        self.assertIn("frente a US$ 90 millones en igual período de 2025 (+122%)", t)
        d = caso()
        d["expo"]["filas"][9].update(prev=None, act=5.0)   # 0,5% de las ventas: no es novedad para destacar
        self.assertNotIn("diez principales respecto", texto(fb.parrafo_expo(d)))

    def test_fuera_del_top_10_y_sin_exportaciones(self):
        t = texto(fb.parrafo_intercambio(caso(pos=23, pos_prev=23)))
        self.assertIn("puesto 23", t)
        self.assertIn(", la misma posición que en 2025", t)
        t = texto(fb.parrafo_intercambio(caso(pos=None, x_acum=0.0, x_ig=0.0)))
        self.assertIn("no registró exportaciones a Paislandia", t)

    def test_productos(self):
        d = caso()
        d["expo"]["filas"][3]["prev"] = None
        t = texto(fb.parrafo_expo(d))
        self.assertIn("estuvieron concentradas", t)
        self.assertIn("Las ventas estuvieron encabezadas por producto 0", t)
        self.assertIn("Entró a los diez principales respecto de 2025: producto 3", t)
        self.assertIn("fueron más diversificadas", texto(fb.parrafo_impo(d)))
        self.assertIn("Estuvieron encabezadas por insumo 0; siguieron insumo 1, insumo 2, insumo 3 e insumo 4.", texto(fb.parrafo_impo(d)))


class Word(unittest.TestCase):
    @unittest.skipUnless(fb.PLANTILLA.exists(), "esta edición no trae la plantilla del estilo «modelo»")
    def test_escribe_la_plantilla_sin_red(self):
        import docx
        with tempfile.TemporaryDirectory() as tmp:
            destino = Path(tmp) / "ficha.docx"
            fb.escribir_word(caso(), destino)
            doc = docx.Document(str(destino))
            self.assertEqual(doc.paragraphs[0].text, "Comercio bilateral – Paislandia")
            c1 = doc.tables[0]
            self.assertEqual([c.text for c in c1.rows[1].cells], ["Exportaciones (FOB)", "1.200", "900", "1.000", "+11,1%"])
            self.assertEqual(c1.rows[4].cells[3].text, "200")
            c2 = doc.tables[1]
            self.assertEqual(c2.rows[2].cells[0].text, "Producto 0")
            self.assertIn("77,5%", c2.rows[12].cells[2].text)
            fb.escribir_revision(caso(), Path(tmp) / "rev.md")


if __name__ == "__main__":
    unittest.main()
