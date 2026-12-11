"""Crea en el Escritorio el acceso directo al programa. Correr una sola vez: python crear_acceso_directo.py"""
import sys
from pathlib import Path

import win32com.client

import marca

aqui = Path(__file__).resolve().parent
pythonw = Path(sys.executable).with_name("pythonw.exe")
shell = win32com.client.Dispatch("WScript.Shell")
destino = Path(shell.SpecialFolders("Desktop")) / f"{marca.PROGRAMA}.lnk"
atajo = shell.CreateShortcut(str(destino))
atajo.TargetPath = str(pythonw if pythonw.exists() else sys.executable)
atajo.Arguments = f'"{aqui / "Fichas.pyw"}"'
atajo.WorkingDirectory = str(aqui)
atajo.Description = f"Fichas de comercio exterior · {marca.NOMBRE}"
atajo.Save()
print("Acceso directo creado:", destino)
