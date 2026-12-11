"""Pruebas sin red de la ficha de producto y del diseño Polonia.
Correr: python -m unittest test_producto -v
"""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import estilo_polonia as ep
import ficha_bilateral as fb
import ficha_producto as fp
import marca
from test_ficha import caso as caso_bilateral

A, MES = 2026, 10


def serie(por_mes: dict[int, tuple[float, float]]) -> dict:
    """{año: (dólares por mes, kilos por mes)} -> serie mensual; el último año llega hasta MES."""
    return {y: {m: v for m in range(1, (MES if y == A else 12) + 1)} for y, v in por_mes.items()}


def destino(nombre, usd):
    return {"nombre": nombre, "usd": usd, "kg": usd / 2}


def caso(usd=(40e6, 42e6, 44e6, 46e6, 48e6, 60e6), kg=(10e6, 10e6, 10e6, 10e6, 10e6, 11e6), **cambios):
    """Por defecto: valor +25%, volumen +10%, precio +13,6%, mejor período de la serie."""
    s = serie({A - 5 + i: (u, k) for i, (u, k) in enumerate(zip(usd, kg))})
    v, kgs = fp.acum(s[A], MES)
    v0, kg0 = fp.acum(s[A - 1], MES)
    d = dict(args=["9999"], codigos={"99990000": "Producto de prueba"}, anio=A, mes=MES, serie=s, nombre="prueba",
             v=v, kg=kgs, v0=v0, kg0=kg0, v_total=v, v0_total=v0, pais=None, conf_tot=0, conf_paises=[],
             dest={"BR-203": destino("Brasil", v * 0.6), "CL-208": destino("Chile", v * 0.4)},
             dest0={"BR-203": destino("Brasil", v0 * 0.5), "CL-208": destino("Chile", v0 * 0.5)},
             consulta=datetime(2026, 11, 24, 10, 0))
    d.update(cambios)
    return d


def fila(mes, usd, kg=1.0, pais=None, conf=False):
    f = {"product": {"id": "99990000"}, "month": mes, "amount": usd, "weight": kg}
    if pais:
        f["country"] = {"name": pais[0], "iso2": pais[1], "id": pais[2]}
    if conf:
        f["isConfidential"] = True
    return f


class Formato(unittest.TestCase):
    def test_numeros(self):
        self.assertEqual(fp.miles(1234567.4), "1.234.567")
        self.assertEqual(fp.miles(3.25, 1), "3,2")
        self.assertEqual(fp.musd(725_400_000), "725")
        self.assertEqual(fp.musd(4_520_000), "4,5")
        self.assertIsNone(fp.precio(100.0, 0))
        self.assertEqual(fp.precio(3000.0, 2000.0), 1500.0)


class Datos(unittest.TestCase):
    def test_acumulado(self):
        self.assertEqual(fp.acum({1: (10, 1), 2: (20, 2), 11: (99, 9)}, 10), (30, 3))
        self.assertEqual(fp.acum({}), (0, 0))

    def test_codigos_invalidos_frenan_sin_consultar(self):
        with mock.patch.object(fb, "_get", side_effect=AssertionError("no debe consultar")):
            for malo in ("abc", "1", "123456789"):
                with self.assertRaises(fb.Freno):
                    fp.abrir_codigos([malo], A)

    def test_prefijo_se_abre_solo_en_ocho_digitos_propios(self):
        respuesta = [{"code": "22041010", "level": 8, "description": {"es": "Espumoso"}},
                     {"code": "2204", "level": 4, "description": {"es": "Vino"}},
                     {"code": "12204000", "level": 8, "description": {"es": "Otro"}}]
        fp._busquedas.clear()
        with mock.patch.object(fb, "_get", return_value=respuesta):
            self.assertEqual(fp.abrir_codigos(["22.04"], A), {"22041010": "Espumoso"})
        fp._busquedas.clear()
        with mock.patch.object(fb, "_get", return_value=[]):
            with self.assertRaises(fb.Freno):
                fp.abrir_codigos(["2204"], A)

    def test_prefijo_que_llega_al_tope_se_subdivide(self):
        def servicio(ruta):
            termino = ruta.split("term=")[1].split("&")[0]
            todos = [{"code": f"0207{i:04d}", "level": 8, "description": {"es": f"Ave {i}"}, "amendments": "6,7" if (i // 150) % 2 else "7"}
                     for i in range(0, 9000, 150)]
            return [f for f in todos if f["code"].startswith(termino)][:fp.TOPE_BUSQUEDA]
        fp._busquedas.clear()
        with mock.patch.object(fb, "_get", side_effect=servicio):
            self.assertEqual(len(fp.abrir_codigos(["0207"], A)), 60)
            self.assertEqual(len(fp.abrir_codigos(["0207"], A, enmienda=6)), 30)
        fp._busquedas.clear()

    def test_fila_ilegible_frena(self):
        for mala in ({"product": {"id": "1"}, "amount": 1}, {"product": {"id": "1"}, "month": 13, "amount": 1},
                     {"product": {"id": "1"}, "month": 2, "amount": "mucho"}):
            with mock.patch.object(fb, "_get", return_value=[mala]):
                with self.assertRaises(fb.Freno):
                    fp.consulta(A, ["1"], por_pais=False)

    def test_puesto_no_se_afirma_si_lo_oculto_puede_cambiarlo(self):
        dest = {"BR-203": destino("Brasil", 500), "CL-208": destino("Chile", 450), "US-212": destino("Estados Unidos", 100)}
        self.assertEqual(fp.puesto(dest, "BR-203", {}), 1)
        self.assertIsNone(fp.puesto(dest, "BR-203", {"CL-208": 60}))
        self.assertIsNone(fp.puesto(dest, "CL-208", {"CL-208": 60}))
        self.assertEqual(fp.puesto(dest, "US-212", {"CL-208": 60}), 3)
        dest["PY-221"] = destino("Paraguay", 100)
        self.assertIsNone(fp.puesto(dest, "US-212"))

    def test_puesto_ignora_lo_oculto(self):
        dest = {"ZZ-999": destino("Confidencial", 900), "BR-203": destino("Brasil", 500), "CL-208": destino("Chile", 100)}
        self.assertEqual(fp.puesto(dest, "BR-203"), 1)
        self.assertEqual(fp.puesto(dest, "CL-208"), 2)
        self.assertIsNone(fp.puesto(dest, "US-212"))


class Lectura(unittest.TestCase):
    def test_caso_favorable(self):
        t, f, av = fp.lectura(caso())
        self.assertIn("exportó US$ 600 millones de prueba (+25,0% interanual, US$ 120 millones más)", t)
        self.assertIn("110.000 toneladas (+10,0%)", t)
        todo = " ".join(f)
        self.assertNotIn("millones más", todo)
        # el titular ya dice valor, toneladas y precio: los puntos no lo repiten
        self.assertNotIn("creció 25,0%", todo)
        self.assertNotIn("El volumen creció", todo)
        self.assertIn("Es el mayor nivel para enero-octubre de los últimos 6 años (2021-2026), en volumen y en valor en dólares corrientes.", todo)
        self.assertIn("Es el mayor precio medio por tonelada para enero-octubre de los últimos 6 años (2021-2026).", todo)
        self.assertNotIn("promedio de enero-octubre", todo)
        self.assertIn("Crecen las ventas a Brasil (+50,0%, US$ 360 millones)", todo)
        self.assertEqual(av, [])

    def test_el_titular_lleva_la_caida_aunque_haya_puntos_a_favor(self):
        # valor −10%, volumen +20%: hay un ángulo favorable, pero la caída queda en el titular y en una advertencia
        t, f, av = fp.lectura(caso(usd=(60e6, 60e6, 60e6, 60e6, 60e6, 54e6), kg=(10e6,) * 5 + (12e6,)))
        self.assertIn("(−10,0% interanual)", t)
        self.assertTrue(any("Se exportó más volumen: 20.000 toneladas más (+20,0%), con un precio medio por tonelada 25,0% menor." in x for x in f))
        self.assertFalse(any("valor exportado creció" in x or "mayor valor" in x for x in f))
        self.assertTrue(any("El valor cae 10,0%" in x for x in av))

    def test_volumen_estable_no_se_presenta_como_suba(self):
        t, f, _ = fp.lectura(caso(usd=(60e6,) * 5 + (54e6,), kg=(10e6,) * 5 + (10.1e6,)))
        self.assertTrue(any("El volumen se sostuvo" in x for x in f))
        self.assertFalse(any("más volumen" in x or "volumen creció" in x for x in f))

    def test_sin_nada_favorable_lo_dice(self):
        d = caso(usd=(60e6,) * 5 + (40e6,), kg=(10e6,) * 5 + (8e6,))
        d["dest"] = {"BR-203": destino("Brasil", d["v"])}
        d["dest0"] = {"BR-203": destino("Brasil", d["v0"])}
        _, f, av = fp.lectura(d)
        self.assertEqual(f, [])
        self.assertTrue(any("No forzar una lectura positiva" in x for x in av))

    def test_no_dice_mayor_desde_con_un_solo_ano_superado(self):
        # supera a 2025 pero no a 2024: no alcanza para «mayor desde»
        _, f, _ = fp.lectura(caso(usd=(40e6, 42e6, 44e6, 70e6, 48e6, 60e6)))
        self.assertFalse(any("mayor valor" in x for x in f))

    def test_mayor_desde_un_ano_intermedio(self):
        _, f, _ = fp.lectura(caso(usd=(40e6, 70e6, 44e6, 46e6, 48e6, 60e6)))
        self.assertTrue(any("Es el mayor valor en dólares corrientes para enero-octubre desde 2023." in x for x in f))

    def test_destino_con_datos_ocultos_solo_cuenta_si_crece_en_el_peor_caso(self):
        d = caso(conf_paises=["Brasil", "Chile"])
        v, v0 = d["v"], d["v0"]
        d["dest"] = {"BR-203": destino("Brasil", 0.5 * v), "CL-208": destino("Chile", 0.3 * v), "ZZ-999": destino("Confidencial", 0.2 * v)}
        # Brasil pasa de 100 a 300 millones; lo oculto del año anterior es 150: aun sumándolo, crece.
        # Chile pasa de 150 a 180: sumando lo oculto (150) no se puede afirmar que creció.
        d["dest0"] = {"BR-203": destino("Brasil", 100e6), "CL-208": destino("Chile", 150e6), "ZZ-999": destino("Confidencial", 150e6)}
        d["techo0"] = {"BR-203": 150e6, "CL-208": 150e6}
        _, f, av = fp.lectura(d)
        crecen = next(x for x in f if x.startswith("Crecen"))
        self.assertIn("Brasil (al menos +20,0%, US$ 300 millones)", crecen)
        self.assertNotIn("Chile", crecen)
        self.assertNotIn("Confidencial", " ".join(f))
        self.assertFalse(any("Llegó a" in x for x in f))
        self.assertTrue(any("secreto estadístico" in x for x in av))

    def test_destino_nuevo_no_se_anuncia_si_tiene_datos_ocultos(self):
        d = caso()
        d["dest"]["PY-221"] = destino("Paraguay", 5e6)
        self.assertTrue(any("Destinos sin ventas" in x and "Paraguay" in x for x in fp.lectura(d)[1]))
        d["conf_paises"] = ["Paraguay"]
        self.assertFalse(any("Destinos sin ventas" in x for x in fp.lectura(d)[1]))

    def test_no_explica_bajas_que_no_hubo(self):
        # valor igual y el doble de kilos: no puede decir que el valor baja
        _, f, _ = fp.lectura(caso(usd=(60e6,) * 6, kg=(10e6,) * 5 + (20e6,)))
        self.assertFalse(any("menor" in x or "baja" in x for x in f))
        # la cantidad cayó 1%: no puede decir que el volumen se sostuvo
        _, f, _ = fp.lectura(caso(usd=(60e6,) * 5 + (50e6,), kg=(10e6,) * 5 + (9.9e6,)))
        self.assertFalse(any("se sostuvo" in x for x in f))

    def test_ano_sin_cobertura_no_entra_en_maximos_ni_promedios(self):
        d = caso(sin_cobertura=[A - 5])
        _, f, av = fp.lectura(d)
        self.assertFalse(any("2021" in x or "promedio de enero" in x for x in f))
        self.assertTrue(any("sin datos comparables para 2021" in x for x in av))
        self.assertEqual(fp.filas_serie(d)[0], ["2021", "s/d", "s/d", "s/d", "s/d"])

    def test_no_presenta_el_avance_del_ano_si_el_valor_cae(self):
        # estacional: casi todo el año anterior se vendió en el período, pero este año cae
        s = {y: {mes_: (60e6 if mes_ <= 10 else 1e6, 1e6) for mes_ in range(1, (MES if y == A else 12) + 1)} for y in range(A - 5, A)}
        s[A] = {mes_: (50e6, 1e6) for mes_ in range(1, MES + 1)}
        d = caso()
        d.update(serie=s, v=500e6, v0=600e6, kg=10e6, kg0=10e6, v_total=500e6, v0_total=600e6)
        self.assertFalse(any("el total exportado en todo" in x for x in fp.lectura(d)[1]))

    def test_ya_supero_el_ano_anterior_y_valor_por_tonelada_del_destino(self):
        # 10 meses de 2026 (700) contra 12 de 2025 (576): ya lo superó; al doble, «más que duplicó»
        self.assertTrue(any("En 10 meses ya superó el total exportado en todo 2025 (US$ 576 millones)." in x
                            for x in fp.lectura(caso(usd=(40e6, 42e6, 44e6, 46e6, 48e6, 70e6)))[1]))
        self.assertTrue(any("En 10 meses más que duplicó" in x for x in fp.lectura(caso(usd=(40e6, 42e6, 44e6, 46e6, 48e6, 120e6)))[1]))
        # con varios códigos es un valor medio, no un precio
        d = caso(codigos={"1": "a", "2": "b"})
        self.assertIn("a un valor medio de US$", fp.lectura(d)[0])
        # el destino paga más que el promedio de todos
        d = caso(pais="Chile", clave_pais="CL-208", conf_pais=0, v_total=2000e6, v0_total=1900e6, kg_total=500e6)
        self.assertTrue(any("A Chile se vendió a US$ 5.455 por tonelada, 36,4% por encima del promedio de todos los destinos (US$ 4.000)." in x
                            for x in fp.lectura(d)[1]))

    def test_ultimo_trimestre_solo_si_mejora_el_acumulado(self):
        s = caso()["serie"]
        s[A] = {k: (50e6 if k <= 7 else 70e6, 1e6) for k in range(1, MES + 1)}
        s[A - 1] = {k: (60e6, 1e6) for k in range(1, 13)}
        d = caso()
        d.update(serie=s, v=560e6, v0=600e6, kg=10e6, kg0=10e6, v_total=560e6, v0_total=600e6)
        self.assertTrue(any("En el último trimestre (agosto-octubre) el valor creció 16,7% interanual, a US$ 210 millones." in x
                            for x in fp.lectura(d)[1]))
        self.assertFalse(any("último trimestre" in x for x in fp.lectura(caso())[1]))

    def test_las_notas_internas_no_van_al_word(self):
        _, _, av = fp.lectura(caso(usd=(60e6,) * 5 + (54e6,), kg=(10e6,) * 5 + (12e6,)))
        self.assertTrue(any(x.startswith(fp.INTERNO) for x in av))
        self.assertFalse(any("no lo reemplazan" in x or "No forzar" in x or "No abrir" in x for x in fp.externas(av)))

    def test_base_chica_avisa(self):
        _, _, av = fp.lectura(caso(usd=(1e4,) * 5 + (9e5,), kg=(1e3,) * 5 + (5e3,)))
        self.assertTrue(any("base de comparación es chica" in x for x in av))

    def test_sin_peso_no_inventa_precio(self):
        t, f, _ = fp.lectura(caso(kg=(0,) * 6))
        self.assertNotIn("tonelada", t)
        self.assertFalse(any("precio" in x or "volumen" in x.lower() for x in f))

    def test_con_pais(self):
        d = caso(pais="Chile", clave_pais="CL-208", conf_pais=0, v_total=2000e6, v0_total=2400e6)
        d["dest"] = {"BR-203": destino("Brasil", 900e6), "CL-208": destino("Chile", d["v"]), "US-212": destino("Estados Unidos", 500e6)}
        d["dest0"] = {"BR-203": destino("Brasil", 900e6), "CL-208": destino("Chile", d["v0"]), "US-212": destino("Estados Unidos", 1020e6)}
        t, f, av = fp.lectura(d)
        self.assertIn("de prueba a Chile (+25,0% interanual, US$ 120 millones más)", t)
        self.assertIn("Chile es el segundo destino de prueba, con el 30,0% del total exportado.", t)
        self.assertTrue(any("Las ventas a Chile crecieron mientras el total exportado de prueba cayó 16,7%." in x for x in f))
        self.assertTrue(any("subió del puesto 3 al 2" in x for x in f))
        self.assertTrue(any("subió de 20,0% a 30,0%" in x for x in f))
        self.assertFalse(any(x.startswith("Crecen") for x in f))
        d.update(conf_pais=3, techo_pais={A: 1e5, A - 1: 1e5})
        t2, f2, av2 = fp.lectura(d)
        self.assertEqual((t2, f2), (t, f))
        self.assertTrue(any("menos de US$ 0,2 millones entre 2025 y 2026" in x for x in av2))

    def test_con_pais_y_meses_ocultos_no_compara(self):
        d = caso(pais="India", clave_pais="IN-312", conf_pais=11, v_total=2000e6, v0_total=2400e6,
                 techo_pais={A: 0.0, A - 1: 590e6})
        t, f, av = fp.lectura(d)
        self.assertIn("al menos US$ 600 millones de prueba a India", t)
        self.assertNotIn("%", t)
        self.assertEqual(f, [])
        self.assertTrue(any("hasta US$ 590 millones en igual período de 2025" in x for x in av))
        self.assertFalse(any("0,0 millones" in x for x in av))

    def test_con_pais_y_poco_oculto_informa_un_rango(self):
        # publicado: 600 contra 480. Oculto: hasta 12 este año y hasta 8 el anterior.
        d = caso(pais="Brasil", clave_pais="BR-203", conf_pais=5, v_total=2000e6, v0_total=2400e6,
                 techo_pais={A: 12e6, A - 1: 8e6})
        t, f, av = fp.lectura(d)
        self.assertIn("entre US$ 600 y US$ 612 millones de prueba a Brasil", t)
        self.assertIn("entre +23,0% y +27,5%", t)
        self.assertEqual(f, [])   # el rango ya está en el titular; no se repite
        self.assertNotIn("tonelada", t)
        self.assertTrue(any("Los cuadros muestran lo publicado, que es un piso." in x for x in av))
        self.assertEqual(fp.filas_serie(d)[-1][0], "2026*")
        # en montos chicos el rango lleva un decimal, para que cierre con la nota
        chico = caso(usd=(3e6, 3e6, 3e6, 3e6, 3.4e6, 3.9e6), pais="Alemania", clave_pais="DE-438", conf_pais=2,
                     v_total=200e6, v0_total=190e6, techo_pais={A: 2.6e6, A - 1: 0.0})
        self.assertIn("entre US$ 39,0 y US$ 41,6 millones", fp.lectura(chico)[0])
        # si el rango cruza el cero, no hay punto a favor y se avisa
        d = caso(usd=(60e6,) * 5 + (60.3e6,), pais="Brasil", clave_pais="BR-203", conf_pais=5, v_total=2000e6,
                 v0_total=2400e6, techo_pais={A: 12e6, A - 1: 8e6})
        t, f, av = fp.lectura(d)
        self.assertEqual(f, [])
        self.assertTrue(any("no presentarla como suba" in x for x in av))

    def test_con_pais_y_serie_vieja_turbia_no_dice_record(self):
        d = caso(pais="Chile", clave_pais="CL-208", conf_pais=0, v_total=2000e6, v0_total=2400e6, techo_pais={A - 4: 300e6})
        _, f, _ = fp.lectura(d)
        # 2022 es un piso: el récord solo se compara contra 2023-2025, y el promedio de cinco años no se usa
        self.assertTrue(any("Es el mayor nivel para enero-octubre desde 2023" in x for x in f))
        self.assertFalse(any("2021" in x or "promedio de enero" in x for x in f))
        self.assertEqual(fp.filas_serie(d)[1][0], "2022*")

    def test_oculto_sin_cota_no_compara_ni_rompe(self):
        inf = float("inf")
        d = caso(pais="Brasil", clave_pais="BR-203", conf_pais=5, v_total=2000e6, v0_total=2400e6, techo_pais={A: inf, A - 1: 0.0})
        t, f, av = fp.lectura(d)
        self.assertIn("al menos US$ 600 millones", t)
        self.assertEqual(f, [])
        self.assertTrue(any("no se puede acotar" in x for x in av))
        d = caso(techo={"BR-203": inf}, techo0={"CL-208": inf})
        self.assertEqual([x[3] for x in fp.filas_destinos(d)[:2]], ["≥ +50,0%", "n/c"])
        self.assertFalse(any("Chile" in x for x in fp.lectura(d)[1]))


class Cuadros(unittest.TestCase):
    def test_destinos_y_total(self):
        filas = fp.filas_destinos(caso())
        self.assertEqual(filas[0], ["Brasil", "360", "60,0%", "+50,0%"])
        self.assertEqual(filas[-1], ["Total exportado", "600", "100,0%", "+25,0%"])

    def test_el_pais_pedido_figura_aunque_no_este_entre_los_primeros(self):
        d = caso(pais="Uruguay", clave_pais="UY-225", conf_paises=["Uruguay"])
        d["dest"] = {f"X{i}-{i}": destino(f"País {i}", (20 - i) * 1e6) for i in range(12)}
        d["dest"]["UY-225"] = destino("Uruguay", 1e6)
        d["dest"]["ZZ-999"] = destino("Confidencial", 19.5e6)
        filas = fp.filas_destinos(d)
        self.assertEqual(len(filas), fp.FILAS_DESTINOS_PAIS + 1)
        self.assertEqual(filas[-2][0], "▶ Uruguay")
        self.assertIn("Confidencial (INDEC)", [f[0] for f in filas])
        self.assertEqual(filas[-2][3], "—")

    def test_variacion_no_comparable_si_lo_oculto_puede_cambiarla(self):
        d = caso(techo={"BR-203": 100e6}, techo0={"CL-208": 1e3})
        filas = fp.filas_destinos(d)
        # lo reservado este año solo puede sumar: +50,0% es un piso comprobable, y texto y cuadro dicen lo mismo
        self.assertEqual(filas[0], ["Brasil*", "360", "n/c", "≥ +50,0%"])   # con esa reserva tampoco se sabe su participación
        self.assertEqual(filas[1][0], "Chile")
        self.assertTrue(any("Brasil (al menos +50,0%" in x for x in fp.lectura(d)[1]))
        self.assertTrue(any("«≥»: crecimiento mínimo comprobable." in x for x in fp.lectura(d)[2]))
        # si lo reservado del año anterior puede anular la suba, no se afirma nada
        d = caso(techo0={"BR-203": 200e6})
        self.assertEqual(fp.filas_destinos(d)[0][3], "n/c")
        self.assertFalse(any("Brasil" in x for x in fp.lectura(d)[1]))
        # si la reserva puede cambiar el porcentaje que se muestra, no se da el porcentaje
        d = caso(techo0={"CL-208": 2e6})
        self.assertEqual(fp.filas_destinos(d)[1], ["Chile*", "240", "40,0%", "n/c"])
        self.assertFalse(any("Chile" in x for x in fp.lectura(d)[1]))

    def test_el_texto_solo_nombra_destinos_del_cuadro(self):
        d = caso()
        d["dest"] = {f"X{i}-{i}": destino(f"País {i}", (30 - i) * 1e6) for i in range(12)}
        d["dest0"] = {f"X{i}-{i}": destino(f"País {i}", 10e6 if i < 11 else 1e6) for i in range(12)}
        crecen = next(x for x in fp.lectura(d)[1] if x.startswith("Crecen"))
        self.assertNotIn("País 11", crecen)    # es el que más crece en porcentaje, pero no está en el cuadro
        self.assertIn("País 0", crecen)

    def test_cobertura(self):
        self.assertEqual(fp.cobertura(caso(args=["0409"], codigos={"04090000": "Miel"})), "Cobertura: posición NCM 04090000.")
        self.assertEqual(fp.cobertura(caso(args=["0201", "02.02"], codigos={"02011000": "a", "02023000": "b"}, aclaracion="fresca y congelada")),
                         "Cobertura: 2 posiciones NCM de ocho dígitos (partidas 0201 y 0202; fresca y congelada).")

    def test_ano_reservado_a_nivel_de_producto(self):
        # litio: 2021-2023 con meses reservados. No hay récord de seis años, pero sí «ya superó todo 2025».
        d = caso(usd=(1e6, 0.0, 2e6, 60e6, 65e6, 170e6), anios_piso=[A - 5, A - 4, A - 3])
        _, f, av = fp.lectura(d)
        self.assertFalse(any("Es el mayor" in x for x in f))
        self.assertTrue(any("En 10 meses más que duplicó el total exportado en todo 2025" in x for x in f))
        self.assertEqual(fp.filas_serie(d)[1][:2], ["2022*", "s/d"])
        self.assertTrue(any("Años con * en la serie" in x and "s/d" in x for x in av))
        # si el año en curso tiene una reserva que no se puede acotar, se informa un mínimo y no se compara
        t, f, av = fp.lectura(caso(anios_piso=[A], techo_total={A: float("inf")}))
        self.assertIn("al menos US$ 600 millones de prueba, según lo que INDEC publica.", t)
        self.assertNotIn("interanual", t)
        self.assertFalse(any("mayor" in x or "superó" in x for x in f))

    def test_serie(self):
        filas = fp.filas_serie(caso())
        self.assertEqual([f[0] for f in filas], [str(y) for y in range(A - 5, A + 1)])
        self.assertEqual(filas[-1], ["2026", "600", "110.000", "5.455", "—"])
        self.assertEqual(filas[-2], ["2025", "480", "100.000", "4.800", "576"])

    def test_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            texto = fp.escribir(caso(), Path(tmp) / "f.md")
        self.assertIn(f"# Exportaciones de prueba · {marca.NOMBRE}", texto)
        self.assertIn("| Total exportado | 600 | 100,0% | +25,0% |", texto)
        self.assertIn("- 99990000: Producto de prueba", texto)


class Word(unittest.TestCase):
    def test_ficha_de_producto(self):
        import docx
        with tempfile.TemporaryDirectory() as tmp:
            destino_ = Path(tmp) / "p.docx"
            ep.escribir_producto(caso(), destino_)
            doc = docx.Document(str(destino_))
        textos = [p.text for p in doc.paragraphs]
        self.assertEqual(textos[0], "Exportaciones de prueba")
        self.assertLessEqual(sum(t.startswith("•") for t in textos), ep.MAX_PUNTOS)
        self.assertEqual(len(doc.tables), 2)
        self.assertEqual([c.text for c in doc.tables[0].rows[1].cells], ["Brasil", "360", "60,0%", "+50,0%"])
        self.assertEqual(len(doc.tables[1].rows), 7)
        self.assertEqual(doc.sections[0].header.paragraphs[0].text, marca.ENCABEZADO + "\tPrueba  //  Noviembre 2026")
        # identidad: secciones numeradas, Montserrat y azul
        self.assertTrue(any(x.startswith("01.  Lectura") for x in textos))
        self.assertEqual(doc.styles["Normal"].font.name, "Montserrat")
        self.assertEqual(str(doc.styles["Title"].font.color.rgb), marca.AZUL)
        self.assertNotIn("Agencia", " ".join(textos))
        self.assertTrue(any(t.startswith("Fuente: INDEC") for t in textos))

    def test_ficha_bilateral_estilo_polonia(self):
        import docx
        with tempfile.TemporaryDirectory() as tmp:
            destino_ = Path(tmp) / "b.docx"
            ep.escribir_bilateral(caso_bilateral(), destino_)
            doc = docx.Document(str(destino_))
        self.assertEqual(doc.paragraphs[0].text, "Argentina y Paislandia")
        c1, expo, impo = doc.tables
        self.assertEqual([c.text for c in c1.rows[1].cells], ["Exportaciones argentinas FOB", "1.200", "900", "1.000", "+11,1%"])
        self.assertEqual(c1.rows[4].cells[3].text, "200")
        # un cuadro por flujo, a lo ancho: código, descripción completa, año anterior y período
        self.assertEqual([c.text for c in expo.rows[0].cells], ["NCM", "Descripción de la posición arancelaria", "Año 2025\nUS$ millones", "Ene-sep 2026\nUS$ millones"])
        self.assertEqual([c.text for c in expo.rows[1].cells], ["00000000", "Producto 0", "90", "100"])
        self.assertEqual(len(expo.rows), 12)
        self.assertIn("77,5% de lo exportado a Paislandia", expo.rows[11].cells[1].text)
        self.assertEqual(impo.rows[1].cells[1].text, "Insumo 0")


def fila_base(mes, ncm, pais, usd, kg=1000.0):
    """Fila de la base de INDEC: (mes, ncm, país, kilos, dólares, banda). Con «s3» en `usd`, celda reservada."""
    if isinstance(usd, str):
        return (mes, ncm, pais, None, None, usd)
    return (mes, ncm, pais, kg, float(usd), None)


class BaseIndec(unittest.TestCase):
    """Lectura de la base descargable y aritmética de lo reservado: todo demostrable, nada estimado."""

    def setUp(self):
        import base_indec
        self.b = base_indec

    def test_rangos(self):
        R = self.b.Rango
        a = R(10) + R(5, 8)
        self.assertEqual((a.min, a.max, a.ancho), (15, 18, 3))
        c = R(10, 20).cruzar(R(15, 30))
        self.assertEqual((c.min, c.max), (15, 20))
        self.assertEqual(self.b.BANDAS["s8"], (15e6, 100e6))     # como dice el «Leame» de INDEC
        self.assertEqual(self.b.BANDAS["s1"], (0.0, 5e3))

    def test_celda_reservada_con_linea_confidencial(self):
        # enero: Brasil publicado 100; Chile reservado en banda s3 (25 a 150 mil); la línea «Confidencial» tiene 40 mil
        filas = [fila_base(1, "A", "203", 100e3), fila_base(1, "A", "208", "s3"), fila_base(1, "A", "999", 40e3)]
        p = self.b.Producto(filas, {"A"})
        total, publicado, kg, reservadas = p.total()
        self.assertEqual((total.min, total.max, publicado, reservadas), (140e3, 140e3, 140e3, 0))   # el total es exacto
        chile = p.destinos(lambda x: x)["208"]
        self.assertEqual((chile["usd"].min, chile["usd"].max), (25e3, 40e3))   # banda, y nunca más que la línea confidencial
        self.assertEqual(chile["reservadas"], 1)

    def test_producto_reservado_entero(self):
        # sin línea «Confidencial» en ese código y mes: el monto no está en las filas y el total es un rango
        filas = [fila_base(1, "A", "203", 100e3), fila_base(2, "A", "203", "s8")]
        total, publicado, _, reservadas = self.b.Producto(filas, {"A"}).total()
        self.assertEqual((total.min, total.max, publicado, reservadas), (100e3 + 15e6, 100e3 + 100e6, 100e3, 1))
        self.assertEqual(self.b.Producto(filas, {"A"}, hasta=1).total()[0].ancho, 0)

    def test_un_destino_con_sus_zonas_y_por_mes(self):
        filas = [fila_base(1, "A", "203", 10.0), fila_base(1, "A", "291", 5.0), fila_base(2, "A", "203", "s1"), fila_base(1, "B", "203", 99.0)]
        m = self.b.Producto(filas, {"A"}).de_un_destino({"203", "291"})
        self.assertEqual((m[1]["publicado"], m[1]["usd"].max), (15.0, 15.0))
        self.assertEqual((m[2]["publicado"], m[2]["usd"].min, m[2]["usd"].max), (0.0, 0.0, 5e3))
        self.assertEqual(self.b.Producto(filas, {"A"}).por_mes(), {1: (15.0, 2000.0)})

    def test_principales_de_un_pais(self):
        filas = [(0, "85177900", "310", 1.0, 442.7e6, None), (0, "84713019", "310", 1.0, 311.3e6, None),
                 (0, "87cccccc", "310", 1.0, 50e6, None), (0, "99999999", "310", 1.0, 900e6, None),
                 (0, "85177900", "212", 1.0, 7e6, None), (0, "10019900", "310", None, None, "s5")]
        diez, total = self.b.principales(filas, {"310"})
        self.assertEqual([(x["codigo"], round(x["valor"], 1)) for x in diez], [("85177900", 442.7), ("84713019", 311.3), ("87999999", 50.0)])
        self.assertEqual(round(total, 1), 1704.0)     # el resto general cuenta en el total pero no entra en la lista

    def test_la_tabla_se_comprueba_contra_el_total_de_control(self):
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            def armar(control_usd):
                z = Path(tmp) / "exports_2026_Y.zip"
                with zipfile.ZipFile(z, "w") as f:
                    f.writestr("expona26.csv", "Año;NCM;Pdes;Pnet(kg);FOB(USD)\n2026;10019900;203;1000,500;2500,50\n2026;10019900;208;s;s3\n")
                    f.writestr("etotna26.csv", f"Tabla;Año;periodicidad;Total de registros;Total Pnet(kg);Total FOB(USD)\nexpona26;2026;anual;2;1000,5;{control_usd}\n")
                return z
            with mock.patch.object(self.b, "carpeta", return_value=Path(tmp)):
                with mock.patch.object(self.b, "descargar", return_value=armar("2500,50")):
                    filas = self.b.tabla("expona", 2026, "v1")
                self.assertEqual(filas, [(0, "10019900", "203", 1000.5, 2500.5, None), (0, "10019900", "208", None, None, "s3")])
                self.b._memoria.clear()
                for f in Path(tmp).glob("*.json"):
                    f.unlink()
                with mock.patch.object(self.b, "descargar", return_value=armar("9999,00")):
                    with self.assertRaises(fb.Freno) as e:
                        self.b.tabla("expona", 2026, "v2")
                self.assertIn("no cierra con el total de control", str(e.exception))
            self.b._memoria.clear()


class CalculoDesdeLaBase(unittest.TestCase):
    """El cálculo completo con una base sintética: qué cifra se da por exacta y cuál como rango."""

    def calcular(self, tablas, pais=None):
        import base_indec
        base_indec._memoria.clear()
        catalogo = [{"_id": 203, "name": "Brasil", "iso2": "BR"}, {"_id": 291, "name": "Manaos (Brasil)", "iso2": "BR"},
                    {"_id": 208, "name": "Chile", "iso2": "CL"}, {"_id": 999, "name": "Confidencial", "iso2": "ZZ"}]
        with mock.patch.object(base_indec, "versiones", return_value=(A, MES, {})), \
                mock.patch.object(base_indec, "tabla", side_effect=lambda nombre, y, v: tablas.get((nombre, y), [])), \
                mock.patch.object(fb, "_get", return_value={"amendments": [{"amendment": 7, "from": 2000, "to": 2100}]}), \
                mock.patch.object(fb, "paises", return_value=catalogo), \
                mock.patch.object(fp, "abrir_codigos", return_value={"A": "Producto A"}), \
                mock.patch.object(fp, "cotejar", return_value="cotejado"):
            return fp.calcular(["99990000"], "prueba", pais and {"_id": 203, "name": "Brasil", "iso2": "BR"})

    def tablas(self, extra=()):
        t = {}
        for y in range(A - 5, A + 1):
            meses = range(1, (MES if y == A else 12) + 1)
            valor = 60e6 if y == A else 50e6
            t[("exponm", y)] = [fila_base(m, "A", "203", valor) for m in meses] + [fila_base(m, "A", "208", 10e6) for m in meses]
            t[("expona", y)] = [fila_base(0, "A", "203", valor * len(meses)), fila_base(0, "A", "208", 10e6 * len(meses))]
        for (nombre, y), filas in extra:
            t[(nombre, y)] = t[(nombre, y)] + filas
        return t

    def test_sin_reservas_todo_es_exacto(self):
        d = self.calcular(self.tablas())
        self.assertEqual((d["v"], d["v0"], d["techo_total"][A], d["anios_piso"]), (700e6, 600e6, 0.0, []))
        self.assertEqual(d["dest"]["BR"]["usd"], 600e6)
        t, f, av = fp.lectura(d)
        self.assertIn("exportó US$ 700 millones de prueba (+16,7% interanual, US$ 100 millones más)", t)

    def test_la_tabla_acumulada_deja_exacto_lo_que_la_mensual_reserva(self):
        # En la mensual, Chile tiene octubre reservado (banda s7: 5 a 15 millones) y el monto va a «Confidencial».
        # La acumulada publica el valor de Chile entero: la cifra es exacta, sin estimar nada.
        t = self.tablas()
        t[("exponm", A)] = [x for x in t[("exponm", A)] if not (x[0] == MES and x[2] == "208")] + [
            fila_base(MES, "A", "208", "s7"), fila_base(MES, "A", "999", 10e6)]
        d = self.calcular(t)
        self.assertEqual((d["dest"]["CL"]["usd"], d["techo"]["CL"]), (100e6, 0.0))
        self.assertEqual(d["v"], 700e6)

    def test_celda_reservada_en_las_dos_tablas_da_un_rango_con_las_bandas_de_indec(self):
        # Chile reservado en octubre (s7) y también en el acumulado (s8: 15 a 100 millones); «Confidencial» tiene 10 millones.
        t = self.tablas()
        t[("exponm", A)] = [x for x in t[("exponm", A)] if not (x[0] == MES and x[2] == "208")] + [
            fila_base(MES, "A", "208", "s7"), fila_base(MES, "A", "999", 10e6)]
        t[("expona", A)] = [fila_base(0, "A", "203", 600e6), fila_base(0, "A", "208", "s8"), fila_base(0, "A", "999", 100e6)]
        d = self.calcular(t)
        # mensual: 90 publicados + entre 5 y 10 (banda s7, y no más que la línea confidencial); acumulado: entre 15 y 100
        self.assertEqual((d["dest"]["CL"]["usd"], d["techo"]["CL"]), (95e6, 5e6))
        self.assertEqual(d["v"], 700e6)                      # el total del producto sigue exacto
        self.assertEqual(fp.variacion_destino(d, "CL", d["dest"]["CL"]["usd"])[0], "n/c")   # 95 a 100 contra 100: no se sabe

    def test_producto_reservado_entero_un_mes_da_total_en_rango(self):
        t = self.tablas()
        t[("exponm", A)] = [x for x in t[("exponm", A)] if not (x[0] == MES and x[2] == "203")] + [fila_base(MES, "A", "203", "s8")]
        t[("expona", A)] = [fila_base(0, "A", "203", "s10"), fila_base(0, "A", "208", 100e6)]
        d = self.calcular(t)
        # mensual: 640 publicados + banda s8 (15 a 100) = 655 a 740; acumulado: 100 + banda s10 (más de 500). Vale el cruce.
        self.assertEqual((d["v"], d["techo_total"][A]), (655e6, 85e6))
        self.assertEqual(d["anios_piso"], [A])
        self.assertTrue(d["total_dudoso"])
        titular = fp.lectura(d)[0]
        self.assertTrue("entre US$" in titular or "al menos US$" in titular)
        self.assertEqual(fp.filas_destinos(d)[-1][0], "Total exportado")
        self.assertIn(" a ", fp.filas_destinos(d)[-1][1])

    def test_un_pais_con_sus_zonas(self):
        t = self.tablas([(("exponm", A), [fila_base(1, "A", "291", 5e6)]), (("expona", A), [fila_base(0, "A", "291", 5e6)])])
        d = self.calcular(t, pais=True)
        self.assertEqual((d["pais"], d["v"], d["v0"]), ("Brasil", 605e6, 500e6))
        self.assertEqual(d["techo_pais"][A], 0.0)
        self.assertIn("a Brasil (+21,0% interanual", fp.lectura(d)[0])


class ModosDeLectura(unittest.TestCase):
    def test_reserva_chica_el_ano_anterior_da_variacion_minima(self):
        # este año es exacto; el anterior tiene 2 millones reservados sobre 480: la variación está entre +24,5% y +25,0%
        d = caso(anios_piso=[A - 1], techo_total={A - 1: 2e6})
        t, f, _ = fp.lectura(d)
        self.assertIn("exportó US$ 600 millones de prueba (al menos +24,5% interanual", t)
        self.assertTrue(any("superó" in x or "Crecen" in x for x in f))      # la ficha sigue completa

    def test_reserva_chica_este_ano_muestra_el_rango_del_valor(self):
        d = caso(usd=(60e6,) * 5 + (51.9e6,), anios_piso=[A], techo_total={A: 1e6, A - 1: 2e6}, kg=(10e6,) * 5 + (12e6,))
        t, f, _ = fp.lectura(d)
        self.assertIn("entre US$ 519 y US$ 520 millones de prueba (entre −13,8% y −13,3% interanual)", t)
        self.assertTrue(any("Se exportó más volumen" in x for x in f))

    def test_reserva_grande_da_rango_y_no_puntos_de_valor(self):
        d = caso(anios_piso=[A], techo_total={A: 40e6})
        t, f, av = fp.lectura(d)
        self.assertIn("entre US$ 600 y US$ 640 millones de prueba: la variación interanual está entre +25,0% y +33,3%", t)
        self.assertFalse(any("mayor" in x or "superó" in x for x in f))
        self.assertTrue(any("bandas que publica INDEC" in x for x in av))

    def test_toneladas_solo_si_lo_publicado_con_peso_cubre_el_ano(self):
        d = caso(minimos={A: 800e6}, v=800e6)      # se publican 600 con peso, pero el mínimo demostrable es 800
        self.assertFalse(fp.cubre_peso(d, A))
        self.assertNotIn("tonelada", fp.lectura(d)[0])
        self.assertEqual(fp.filas_serie(d)[-1][2:4], ["s/d", "s/d"])
        self.assertTrue(fp.cubre_peso(caso(), A))

    def test_participacion_solo_si_la_reserva_no_cambia_el_porcentaje(self):
        self.assertAlmostEqual(fp.participacion(84e6, 0.0, 519e6, 1e6), 16.18, places=1)
        self.assertIsNone(fp.participacion(84e6, 5e6, 519e6, 0.0))
        self.assertIsNone(fp.participacion(84e6, 0.0, 519e6, float("inf")))

    def test_record_de_valor_contra_el_maximo_posible_de_cada_ano(self):
        base = dict(usd=(40e6, 42e6, 44e6, 46e6, 48e6, 60e6))
        minimos = {A - 5 + i: v * MES for i, v in enumerate(base["usd"])}
        # 2023 pudo valer hasta 440 + 200 = 640 millones, más que los 600 de hoy: el récord llega solo hasta 2024
        d = caso(**base, minimos=minimos, techo_total={A - 3: 200e6})
        self.assertEqual(fp.desde_cuando(d, 0), A - 2)
        self.assertEqual(fp.desde_cuando(caso(**base, minimos=minimos, techo_total={}), 0), A - 5)


class Programa(unittest.TestCase):
    """La ventana (Fichas.pyw) usa estas funciones; se prueban sin abrirla."""

    @classmethod
    def setUpClass(cls):
        import importlib.machinery
        import importlib.util
        ruta = str(Path(__file__).resolve().parent / "Fichas.pyw")
        spec = importlib.util.spec_from_loader("fichas_ventana", importlib.machinery.SourceFileLoader("fichas_ventana", ruta))
        cls.v = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.v)

    def test_reconoce_posiciones_arancelarias(self):
        self.assertEqual(self.v.posiciones("2204"), ["2204"])
        self.assertEqual(self.v.posiciones(" 0201, 0202 "), ["0201", "0202"])
        self.assertEqual(self.v.posiciones("2204.21.00"), ["22042100"])
        for no in ("vino", "2", "123456789", "22 vino", ""):
            self.assertIsNone(self.v.posiciones(no))

    def test_busqueda_por_posicion(self):
        def servicio(ruta):
            if ruta == "staticData":
                return {"lastYear": A}
            return [{"code": "22041010", "level": 8, "description": {"es": "Vino espumoso"}},
                    {"code": "22042100", "level": 8, "description": {"es": "Vinos   no espumosos"}}]
        fp._busquedas.clear()
        with mock.patch.object(fb, "_get", side_effect=servicio):
            r = self.v.buscar_productos("2204")
            uno = self.v.buscar_productos("22041010")
        fp._busquedas.clear()
        self.assertEqual(r[0][1:], ("vinos", ["2204"]))          # la posición entera, con el nombre común
        self.assertIn("TODOS los productos del código 2204  (2 juntos)", r[0][0])
        self.assertEqual(r[2], ("22042100  ·  Vinos no espumosos", "vinos no espumosos", ["22042100"]))
        self.assertEqual([x[2] for x in uno], [["22041010"]])     # un solo código: sin la opción «toda la posición»

    def test_busqueda_por_palabra_no_confunde_vino_con_bovino(self):
        nombres = [x[1] for x in self.v.buscar_productos("vin", en_indec=False)]
        self.assertIn("vinos", nombres)
        self.assertNotIn("carne bovina", nombres)
        self.assertGreater(len(self.v.buscar_productos("", en_indec=False)), 40)

    def test_un_error_se_explica_en_palabras(self):
        with mock.patch.object(fp, "main", side_effect=RuntimeError("se cortó")):
            bien, mensaje = self.v.hacer_ficha("producto", None, ("vinos", ["2204"]))
        self.assertFalse(bien)
        self.assertIn("anotá este código: RuntimeError", mensaje)
        self.assertNotIn("se cortó", mensaje)          # sin detalles técnicos
        with mock.patch.object(fb, "_get", side_effect=fb.Freno("INDEC no respondió en http://x: timeout")):
            bien, mensaje = self.v.hacer_ficha("producto", None, ("vinos", ["2204"]))
        self.assertEqual((bien, mensaje), (False, self.v.SIN_CONEXION))
        with mock.patch.object(fp, "main", side_effect=PermissionError(13, "denegado")):
            self.assertEqual(self.v.hacer_ficha("producto", None, ("vinos", ["2204"])),
                             (False, "Esa ficha está abierta en Word. Cerrala y volvé a intentar."))

    def test_elegir_pais(self):
        paises = [("Brasil", "203"), ("Congo", "108"), ("Congo, Rep. Dem.", "109"), ("Corea del Sur", "309"),
                  ("España", "410"), ("Guinea", "118"), ("Guinea-Bissau", "156"), ("Países Bajos", "423")]
        e = self.v.elegir_pais
        self.assertEqual(e("  BRA ", paises)[:2], ("Brasil", "203"))
        self.assertEqual(e("espana", paises)[:2], ("España", "410"))
        self.assertEqual(e("paises   bajos", paises)[:2], ("Países Bajos", "423"))
        self.assertEqual(e("guinea bissau", paises)[:2], ("Guinea-Bissau", "156"))
        self.assertEqual(e("Guinea", paises)[:2], ("Guinea", "118"))          # el nombre exacto gana
        self.assertEqual(e("corea", paises)[:2], ("Corea del Sur", "309"))
        self.assertIn("Hay varios países", e("con", paises)[2])
        self.assertIn("No conozco ese país", e("Narnia", paises)[2])
        self.assertIn("Falta el país", e("   ", paises)[2])

    def test_busqueda_con_varias_palabras_y_sin_conexion(self):
        c = self.v.coincide
        self.assertTrue(c("Harina de trigo", "harina de tr"))
        self.assertTrue(c("Maíz", "MAIZ"))
        self.assertFalse(c("Carne bovina", "vin"))
        self.assertIsNone(self.v.posiciones("²²"))
        # sin internet, la búsqueda avisa en vez de quedarse callada
        with mock.patch.object(fb, "_get", side_effect=fb.Freno("INDEC no respondió en http://x")):
            with self.assertRaises(fb.Freno):
                self.v.buscar_productos("2204")
            with self.assertRaises(fb.Freno):
                self.v.buscar_productos("cardamomo")

    def test_guardar_con_el_word_abierto_no_rompe_la_ficha_anterior(self):
        import docx
        with tempfile.TemporaryDirectory() as tmp:
            destino_ = Path(tmp) / "f.docx"
            ep.escribir_producto(caso(), destino_)
            antes = destino_.read_bytes()
            with mock.patch.object(Path, "replace", side_effect=PermissionError(13, "abierto")):
                with self.assertRaises(fb.Freno) as e:
                    ep.escribir_producto(caso(), destino_)
            self.assertIn("abierta en Word", str(e.exception))
            self.assertEqual(destino_.read_bytes(), antes)
            self.assertEqual([x.name for x in Path(tmp).iterdir()], ["f.docx"])    # no deja temporales
            docx.Document(str(destino_))


if __name__ == "__main__":
    unittest.main()
