"""Identidad visual de las fichas.

Edición abierta: colores de la bandera argentina (celeste, blanco y el amarillo del sol), tipografía
Montserrat y un sol dibujado como emblema. Si junto al programa está `marca_prom.py`, se aplica la
identidad institucional en su lugar (esa edición no se publica).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

AQUI = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
FUENTES = AQUI / "fuentes"

# Nombres que aparecen en la ventana, en las fichas y en las carpetas
NOMBRE = "Comercio exterior argentino"
PROGRAMA = "Fichas de comercio exterior"            # carpeta de fichas y acceso directo
ENCABEZADO = "> Comercio exterior argentino  //  Datos de INDEC"
BAJADA = "Argentina  //  Fuente: INDEC"             # segunda línea de la banda de la ventana
PLANTILLA = "Ficha_abierta.docx"
CARPETA_CACHE = ("Fichas de comercio exterior", "cache")

# Paleta (sin «#», como la pide Word)
AZUL = "12355B"           # títulos y encabezados de cuadro
CELESTE = "3F8FCB"        # celeste de la bandera, un tono más firme para que se lea sobre blanco
CELESTE_LOGO = "9CCBEE"
AMARILLO = "F6B40E"       # amarillo del sol
AMARILLO_LOGO = "F6B40E"
AZUL_COMEX = "2F78B5"     # texto de acento con buen contraste
TINTA = "14283C"          # texto corrido
TINTA2 = "516374"         # texto secundario
LINEA = "DCE4EB"
ALTERNO = "F3F7FA"        # renglón alternado de los cuadros
SUAVE = "DDECF8"          # fila de totales
VERDE, ROJO = "2A8A26", "C81E25"

# Tipografía: Montserrat. Light para títulos grandes, SemiBold para énfasis, Regular para el texto.
TEXTO, TITULO, ENFASIS = "Montserrat", "Montserrat Light", "Montserrat SemiBold"
ARCHIVOS = {"Montserrat Light (TrueType)": "Montserrat-Light.ttf", "Montserrat Regular (TrueType)": "Montserrat-Regular.ttf",
            "Montserrat Medium (TrueType)": "Montserrat-Medium.ttf", "Montserrat SemiBold (TrueType)": "Montserrat-SemiBold.ttf",
            "Montserrat Bold (TrueType)": "Montserrat-Bold.ttf"}


def rayos_del_sol(cx: float, cy: float, radio: float, rayos: int = 16) -> list[list[float]]:
    """Triángulos de los rayos de un sol de `radio` total, como listas de coordenadas x, y."""
    figuras = []
    for i in range(rayos):
        a, ancho = 2 * math.pi * i / rayos, math.pi / rayos * 0.62
        base, punta = radio * 0.56, radio * (1.0 if i % 2 == 0 else 0.84)
        figuras.append([cx + base * math.cos(a - ancho), cy + base * math.sin(a - ancho),
                        cx + punta * math.cos(a), cy + punta * math.sin(a),
                        cx + base * math.cos(a + ancho), cy + base * math.sin(a + ancho)])
    return figuras


def dibujar_emblema(lienzo, x: float, y: float, alto: float, fuente: str = TEXTO) -> None:
    """Emblema de la ventana, en un Canvas de tkinter: un sol sobre la franja celeste y blanca."""
    lienzo.create_rectangle(x, y, x + alto, y + alto, fill="#" + CELESTE_LOGO, outline="")
    lienzo.create_rectangle(x, y + alto / 3, x + alto, y + 2 * alto / 3, fill="#FFFFFF", outline="")
    cx, cy, radio = x + alto / 2, y + alto / 2, alto * 0.30
    for rayo in rayos_del_sol(cx, cy, radio):
        lienzo.create_polygon(rayo, fill="#" + AMARILLO, outline="")
    r = radio * 0.50
    lienzo.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#" + AMARILLO, outline="")


def fuentes_para_el_programa() -> bool:
    """Carga Montserrat solo para este programa (no instala nada). Devuelve si se pudo."""
    try:
        import ctypes
        cargadas = [ctypes.windll.gdi32.AddFontResourceExW(str(FUENTES / a), 0x10, 0) for a in ARCHIVOS.values() if (FUENTES / a).exists()]
        return bool(cargadas) and all(cargadas)
    except Exception:
        return False


def instalar_fuentes() -> bool:
    """Deja Montserrat instalada para el usuario (sin permisos de administrador), que es lo que Word necesita
    para escribir la ficha con la tipografía Montserrat. No hace nada si ya está. Devuelve si quedó disponible."""
    try:
        import ctypes
        import os
        import shutil
        import winreg
        destino = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts"
        clave = r"Software\Microsoft\Windows NT\CurrentVersion\Fonts"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, clave) as k:
            nuevas = False
            for nombre, archivo in ARCHIVOS.items():
                try:
                    actual, _ = winreg.QueryValueEx(k, nombre)
                    if Path(actual).exists():
                        continue
                except FileNotFoundError:
                    pass
                if not (FUENTES / archivo).exists():
                    return False
                destino.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(FUENTES / archivo, destino / archivo)
                winreg.SetValueEx(k, nombre, 0, winreg.REG_SZ, str(destino / archivo))
                ctypes.windll.gdi32.AddFontResourceW(str(destino / archivo))
                nuevas = True
        if nuevas:
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001D, 0, 0, 0x0002, 1000, None)  # avisa a Windows que hay fuentes nuevas
        return True
    except Exception:
        return False


try:   # edición institucional: reemplaza nombres, colores, plantilla y emblema
    import marca_prom
    marca_prom.aplicar(globals())
except ImportError:
    pass
