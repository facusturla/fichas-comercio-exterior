"""Fichas de comercio exterior. Ventana simple: elegir, apretar un botón y se abre el Word.

Se abre con doble clic. No hay que escribir comandos ni saber códigos.
`--prueba` hace dos fichas sin abrir la ventana y deja el resultado en prueba.txt (para comprobar una instalación).
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import queue
import re
import sys
import threading
import tkinter as tk
import urllib.parse
from pathlib import Path
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ficha_bilateral as fb  # noqa: E402
import ficha_producto as fp  # noqa: E402
import marca  # noqa: E402

AQUI = fb.AQUI
# Colores y tipografía de marca.py.
AZUL, CELESTE, GRIS, VERDE, ROJO = "#" + marca.AZUL, "#" + marca.CELESTE, "#" + marca.TINTA2, "#" + marca.VERDE, "#" + marca.ROJO
SUAVE, TINTA = "#" + marca.SUAVE, "#" + marca.TINTA
LETRA = "Segoe UI"            # se cambia por Montserrat al abrir la ventana, si se pudo cargar
LETRA_TITULO = "Segoe UI Light"
TIPOS = [("pais", "Argentina y otro país", "Qué le vende y qué le compra Argentina."),
         ("producto", "Un producto argentino", "Cuánto vende Argentina al exterior y a qué países."),
         ("ambos", "Un producto a un país", "Cuánto vende Argentina de ese producto a ese país.")]
SIN_CONEXION = "No pude consultar los datos de INDEC. Revisá que haya internet y probá de nuevo."


# ------------------------------------------------------------------ datos (sin ventana, se pueden probar)

def clave(texto: str) -> str:
    """Para comparar lo que escribe la persona: sin tildes, sin mayúsculas, sin guiones ni espacios de más."""
    return " ".join(re.findall(r"[a-z0-9ñ]+", fb.sin_tildes(texto)))


def coincide(nombre: str, consulta: str) -> bool:
    """«harina de tr» coincide con «Harina de trigo»; «vin» con «Vinos» pero no con «carne bovina»."""
    palabras, pedido = clave(nombre).split(), clave(consulta).split()
    if not pedido:
        return True
    n = len(pedido)
    return any(palabras[i:i + n - 1] == pedido[:-1] and palabras[i + n - 1].startswith(pedido[-1])
               for i in range(len(palabras) - n + 1))


def sin_red(error: Exception) -> bool:
    return isinstance(error, fb.Freno) and "no respondió" in str(error)


def lista_paises() -> list[tuple[str, str]]:
    """[(nombre, código INDEC)] ordenado. Guarda una copia por si INDEC no responde al abrir."""
    copia = fb.CACHE / "paises.json"
    try:
        crudo = fb.paises()
        try:
            fb.CACHE.mkdir(parents=True, exist_ok=True)
            copia.write_text(json.dumps(crudo), encoding="utf-8")
        except OSError:
            pass
    except fb.Freno:
        try:
            crudo = json.loads(copia.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise fb.Freno("INDEC no respondió y no hay una copia guardada de la lista de países.") from None
    vistos: dict[str, str] = {}
    for p in sorted(crudo, key=lambda p: int(p["_id"])):
        nombre = fb.ALIAS_PAIS.get(p["name"], p["name"]).strip()
        # zonas francas, territorios y agregados llevan paréntesis; los países con alias ya quedaron sin él
        if int(p["_id"]) >= 900 or p.get("iso2") in (None, "AR", "ZZ") or "(" in nombre:
            continue
        vistos.setdefault(nombre, str(p["_id"]))
    return sorted(vistos.items(), key=lambda x: fb.sin_tildes(x[0]))


def elegir_pais(texto: str, paises: list[tuple[str, str]]) -> tuple[str | None, str | None, str]:
    """(nombre, código, problema). Acepta el nombre completo o un comienzo que identifique un solo país."""
    t = clave(texto)
    if not t:
        return None, None, "Falta el país. Escribí el nombre y elegilo de la lista."
    exactos = [(n, c) for n, c in paises if clave(n) == t]
    if exactos:
        return exactos[0][0], exactos[0][1], ""
    parecidos = [(n, c) for n, c in paises if coincide(n, texto)]
    if len(parecidos) == 1:
        return parecidos[0][0], parecidos[0][1], ""
    if parecidos:
        return None, None, "Hay varios países con ese nombre: " + fb.enumerar([n for n, _ in parecidos[:4]]) + ". Elegí uno de la lista."
    return None, None, "No conozco ese país. Escribí las primeras letras y elegilo de la lista."


def productos_comunes() -> list[tuple[str, list[str]]]:
    archivo = AQUI / "productos_comunes.csv"
    if not archivo.exists():
        return []
    with archivo.open(encoding="utf-8", newline="") as f:
        return [(r["nombre"].strip(), r["codigos"].split()) for r in csv.DictReader(f, delimiter=";") if r.get("codigos")]


def posiciones(texto: str) -> list[str] | None:
    """Si el texto son códigos («2204», «0201 0202», «2204.21.00»), los devuelve limpios; si no, None."""
    partes = [x.replace(".", "") for x in texto.replace(",", " ").replace(";", " ").split()]
    if partes and all(x.isascii() and x.isdigit() and 2 <= len(x) <= 8 for x in partes):
        return partes
    return None


def buscar_por_posicion(partes: list[str]) -> list[tuple[str, str, list[str]]]:
    """El grupo entero como primera opción y, debajo, cada código de ocho dígitos que contiene.
    Deja pasar el error de conexión; un código que no existe devuelve lista vacía."""
    anio = int(fb._get("staticData")["lastYear"])
    try:
        codigos = fp.abrir_codigos(partes, anio)
    except fb.Freno as e:
        if sin_red(e):
            raise
        return []
    comunes = {" ".join(sorted(c)): n for n, c in productos_comunes()}
    hallados = []
    if len(codigos) > 1:
        nombre = comunes.get(" ".join(sorted(partes))) or ("los productos del código " if len(partes) == 1 else "los productos de los códigos ") + fb.enumerar(partes)
        hallados.append((f"TODOS los productos del código {' + '.join(partes)}  ({len(codigos)} juntos)", nombre, partes))
    for codigo, desc in sorted(codigos.items()):
        desc = fb.limpiar_descripcion(desc)   # el nombre de la ficha es la descripción completa de la posición arancelaria
        hallados.append((f"{codigo}  ·  {desc}", desc[:1].lower() + desc[1:], [codigo]))
    return hallados[:200]


def buscar_productos(texto: str, en_indec: bool = True) -> list[tuple[str, str, list[str]]]:
    """[(lo que se muestra, nombre para la ficha, códigos)]. Acepta un nombre o un código.
    Con nombre: primero los productos comunes, después INDEC. Deja pasar el error de conexión."""
    partes = posiciones(texto)
    if partes:
        return buscar_por_posicion(partes) if en_indec else []
    hallados = [(nombre.capitalize(), nombre, codigos) for nombre, codigos in productos_comunes() if coincide(nombre, texto)]
    if clave(texto) and en_indec and len(clave(texto)) >= 3:
        anio = fb._get("staticData")["lastYear"]
        # INDEC distingue «maiz» de «maíz»: se le pregunta también con el nombre común, que lleva la tilde
        pedidos = {" ".join(texto.split())} | {n for _, n, _ in hallados[:3]}
        vistos = set()
        for pedido in sorted(pedidos):
            filas = fb._get("search/products?i18n=es&term=" + urllib.parse.quote(pedido) + f"&year={anio}")
            for f in filas if isinstance(filas, list) else []:
                if f.get("level") != 8 or f.get("code") in vistos:
                    continue
                desc = fb.limpiar_descripcion((f.get("description") or {}).get("es", ""))
                # la búsqueda de INDEC encuentra «vino» dentro de «bovino»: se pide comienzo de palabra
                if not coincide(desc.replace(",", " ").replace("(", " "), texto):
                    continue
                vistos.add(f["code"])
                hallados.append((f"{desc}  ·  código {f['code']}", desc[:1].lower() + desc[1:], [str(f["code"])]))
    return hallados[:60]


def hacer_ficha(tipo: str, pais: str | None, producto: tuple[str, list[str]] | None) -> tuple[bool, str]:
    """Devuelve (salió bien, ruta del Word o explicación del problema). Nunca lanza un error."""
    salida, errores = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(salida), contextlib.redirect_stderr(errores):
            try:
                if tipo == "pais":
                    codigo = fb.main([pais, "--estilo", "polonia"])
                else:
                    nombre, codigos = producto
                    codigo = fp.main(codigos + ["--nombre", nombre] + (["--pais", pais] if tipo == "ambos" else []))
            except SystemExit as e:
                codigo = e.code or 1
    except PermissionError:
        return False, "Esa ficha está abierta en Word. Cerrala y volvé a intentar."
    except Exception as e:  # nunca mostrar un error técnico crudo
        return False, f"Algo falló y la ficha no se hizo. Probá de nuevo. Si sigue fallando, anotá este código: {type(e).__name__}."
    if codigo == 0:
        ruta = next((l.split(":", 1)[1].strip() for l in salida.getvalue().splitlines() if l.startswith("Ficha:")), "")
        return bool(ruta), ruta or "La ficha se hizo pero no encuentro el archivo."
    mensaje = errores.getvalue().replace("FRENO:", "").strip().splitlines()
    texto = mensaje[-1] if mensaje else "No se pudo hacer la ficha."
    if "no respondió" in texto:
        return False, SIN_CONEXION
    if "no hay monto publicable" in texto:
        return False, "INDEC no publica cuánto se vendió de ese producto a ese país. Con esos datos no se puede hacer la ficha."
    return False, texto


# ------------------------------------------------------------------ ventana

class Ventana(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Fichas de comercio exterior · " + marca.BAJADA.split("  //")[0])
        self.configure(bg="white")
        self.geometry("+60+10")  # arriba de todo, para que el botón no quede tapado por la barra de Windows
        self.tipo = tk.StringVar(value="pais")
        self.paises: list[tuple[str, str]] = []
        self.resultados: list[tuple[str, str, list[str]]] = []
        self.ultima: str | None = None
        self.ocupado = False          # hay una ficha haciéndose
        self.buscando = False
        self.id_busqueda = 0          # solo vale la respuesta de la última búsqueda pedida
        self.cola: queue.Queue = queue.Queue()  # los hilos dejan acá lo que la ventana tiene que hacer
        global LETRA, LETRA_TITULO
        import tkinter.font as tkfont
        if "Montserrat" in tkfont.families(self):
            LETRA = "Montserrat"
            LETRA_TITULO = "Montserrat Light" if "Montserrat Light" in tkfont.families(self) else "Montserrat"
        estilo = ttk.Style(self)
        estilo.theme_use("clam")
        estilo.configure("TCombobox", padding=6, bordercolor=AZUL, arrowcolor=AZUL)
        self.option_add("*TCombobox*Listbox.font", (LETRA, 12))

        # Banda superior: fondo azul, emblema y título en Montserrat Light.
        banda = tk.Canvas(self, height=74, bg=AZUL, highlightthickness=0)
        banda.pack(fill="x")
        marca.dibujar_emblema(banda, 28, 12, 50, fuente=LETRA)
        banda.create_text(96, 28, anchor="w", text="Fichas de comercio exterior", fill="white", font=(LETRA_TITULO, 19))
        banda.create_text(97, 56, anchor="w", text=marca.BAJADA, fill="#" + marca.CELESTE_LOGO, font=(LETRA, 10))
        tk.Frame(self, height=4, bg="#" + marca.AMARILLO).pack(fill="x")

        self._paso("1", "¿Qué ficha querés hacer?")
        for clave_tipo, titulo, ayuda in TIPOS:
            fila = tk.Frame(self, bg="white")
            fila.pack(anchor="w", padx=44, pady=0)
            tk.Radiobutton(fila, text=titulo, variable=self.tipo, value=clave_tipo, command=self._mostrar, font=(LETRA, 12, "bold"),
                           fg=AZUL, bg="white", activebackground="white", selectcolor="white", cursor="hand2").pack(side="left")
            tk.Label(fila, text=ayuda, font=(LETRA, 10), fg=GRIS, bg="white").pack(side="left", padx=8)

        self.pie = tk.Frame(self, bg="white")
        self.pie.pack(side="bottom", fill="x", padx=28, pady=8)

        self.caja_pais = tk.Frame(self, bg="white")
        self._paso("2", "¿Qué país?", self.caja_pais)
        tk.Label(self.caja_pais, text="Escribí el nombre y elegilo de la lista que se abre con la flecha.", font=(LETRA, 10), fg=GRIS,
                 bg="white").pack(anchor="w", padx=44)
        self.pais = ttk.Combobox(self.caja_pais, font=(LETRA, 13), width=34)
        self.pais.pack(anchor="w", padx=44, pady=4)
        self.pais.bind("<KeyRelease>", self._filtrar_paises)

        self.caja_prod = tk.Frame(self, bg="white")
        self._paso("3", "¿Qué producto?", self.caja_prod)
        tk.Label(self.caja_prod, text="Elegí uno de la lista. También podés escribir su nombre o su código (miel, 2204) y apretar Buscar.",
                 font=(LETRA, 10), fg=GRIS, bg="white", wraplength=720, justify="left").pack(anchor="w", padx=44)
        fila = tk.Frame(self.caja_prod, bg="white")
        fila.pack(anchor="w", padx=44, pady=4)
        self.consulta = tk.StringVar(self)
        self.texto = tk.Entry(fila, textvariable=self.consulta, font=(LETRA, 13), width=28, relief="solid", bd=1)
        self.texto.pack(side="left", ipady=4)
        self.texto.bind("<Return>", lambda e: self._buscar())
        tk.Button(fila, text="Buscar", command=self._buscar, font=(LETRA, 12, "bold"), bg=CELESTE, fg="white", activebackground=AZUL,
                  activeforeground="white", relief="flat",
                  padx=16, cursor="hand2").pack(side="left", padx=10)
        marco = tk.Frame(self.caja_prod, bg="white")
        marco.pack(anchor="w", padx=44)
        self.lista = tk.Listbox(marco, font=(LETRA, 11), width=64, height=5, activestyle="none", exportselection=False,
                                selectbackground=AZUL, selectforeground="white", relief="solid", bd=1)
        barra = tk.Scrollbar(marco, command=self.lista.yview)
        self.lista.configure(yscrollcommand=barra.set)
        self.lista.pack(side="left")
        barra.pack(side="left", fill="y")
        self.lista.bind("<<ListboxSelect>>", self._producto_elegido)
        self.elegido_texto = None   # lo que el programa escribió en la casilla al elegir un producto

        self.boton = tk.Button(self.pie, text="Hacer la ficha", command=self._hacer, font=(LETRA, 15, "bold"), bg=AZUL, fg="white",
                               activebackground="#" + marca.AZUL_COMEX, activeforeground="white", relief="flat", padx=30, pady=5, cursor="hand2")
        self.boton.pack(anchor="w")
        self.estado = tk.Label(self.pie, text="Cargando la lista de países…", font=(LETRA, 11), fg=GRIS, bg="white",
                               wraplength=720, justify="left")
        self.estado.pack(anchor="w", pady=(6, 0))
        botones = tk.Frame(self.pie, bg="white")
        botones.pack(anchor="w", pady=(6, 0))
        self.abrir = tk.Button(botones, text="Volver a abrir la ficha", command=self._abrir_ficha, font=(LETRA, 11), bg="white",
                               fg=AZUL, relief="groove", cursor="hand2", state="disabled")
        self.abrir.pack(side="left")
        tk.Button(botones, text="Abrir la carpeta de fichas", command=self._abrir_carpeta, font=(LETRA, 11), bg="white", fg=AZUL,
                  relief="groove", cursor="hand2").pack(side="left", padx=8)
        self.reintentar = tk.Button(botones, text="Reintentar", command=self._pedir_paises, font=(LETRA, 11, "bold"), bg=CELESTE,
                                    fg="white", relief="flat", cursor="hand2")

        self._listar(buscar_productos("", en_indec=False))
        self.consulta.trace_add("write", self._texto_cambio)   # también detecta lo pegado con el mouse
        # La ventana toma el tamaño de su versión más grande, así ningún paso queda fuera de vista.
        self.tipo.set("ambos")
        self._mostrar()
        self.update_idletasks()
        self.minsize(max(780, self.winfo_reqwidth()), self.winfo_reqheight())
        if self.winfo_reqheight() > self.winfo_screenheight() - 90:      # pantalla chica: lista más corta
            self.lista.configure(height=3)
            self.update_idletasks()
            self.minsize(max(780, self.winfo_reqwidth()), self.winfo_reqheight())
        self.tipo.set("pais")
        self._mostrar()
        self.protocol("WM_DELETE_WINDOW", self._pedir_cierre)
        self._pedir_paises()
        self._atender()

    # ---- armado

    def _paso(self, numero: str, texto: str, dentro: tk.Frame | None = None) -> None:
        donde = dentro if dentro is not None else self
        fila = tk.Frame(donde, bg="white")
        fila.pack(anchor="w", padx=28, pady=(7, 0))
        tk.Label(fila, text=f"0{numero}.", font=(LETRA, 13, "bold"), fg=CELESTE, bg="white").pack(side="left")   # «01.»
        tk.Label(fila, text=texto, font=(LETRA, 13, "bold"), fg=AZUL, bg="white").pack(side="left", padx=8)
        if dentro is not None:
            dentro.numero, dentro.pregunta = fila.winfo_children()

    def _mostrar(self) -> None:
        tipo = self.tipo.get()
        self.caja_pais.pack_forget()
        self.caja_prod.pack_forget()
        orden = [self.caja_prod, self.caja_pais] if tipo == "ambos" else [self.caja_pais] if tipo == "pais" else [self.caja_prod]
        for i, caja in enumerate(orden, start=2):
            caja.numero.configure(text=f"0{i}.")
            caja.pack(anchor="w", fill="x")
        self.caja_pais.pregunta.configure(text="¿A qué país?" if tipo == "ambos" else "¿Qué país?")

    # ---- hilos

    def _en_hilo(self, trabajo) -> None:
        """Corre `trabajo` aparte. `trabajo` devuelve lo que la ventana tiene que hacer con el resultado."""
        def envuelto():
            try:
                despues = trabajo()
            except Exception as e:
                despues = (lambda e=e: self._fallo(e))
            self.cola.put(despues)
        try:
            threading.Thread(target=envuelto, daemon=True).start()
        except RuntimeError as e:
            self._fallo(e)

    def _fallo(self, error: Exception) -> None:
        self.buscando = False
        if self.ocupado:
            self._termino(False, "Probá de nuevo.")
        else:
            self._decir(SIN_CONEXION if sin_red(error) else "Hubo un problema. Probá de nuevo.", ROJO)

    def _atender(self) -> None:
        try:
            while True:
                try:
                    tarea = self.cola.get_nowait()
                except queue.Empty:
                    break
                try:
                    tarea()
                except Exception:
                    self.buscando = False
                    if self.ocupado:
                        self.ocupado = False
                        self.boton.configure(state="normal", text="Hacer la ficha", bg=AZUL)
                    self._decir("Hubo un problema. Probá de nuevo.", ROJO)
        finally:
            self._id_cola = self.after(100, self._atender)

    def _pedir_cierre(self) -> None:
        if self.ocupado:
            return self._decir("Estoy terminando la ficha. Podés cerrar cuando termine.", ROJO)
        try:
            self.after_cancel(self._id_cola)
        except Exception:
            pass
        self.destroy()

    # ---- países

    def _pedir_paises(self) -> None:
        self.reintentar.pack_forget()
        self._decir("Cargando la lista de países…", GRIS)

        def trabajo():
            try:
                paises = lista_paises()
            except fb.Freno:
                return self._sin_paises
            return lambda: self._paises_listos(paises)
        self._en_hilo(trabajo)

    def _sin_paises(self) -> None:
        self._decir(SIN_CONEXION, ROJO)
        self.reintentar.pack(side="left", padx=8)

    def _paises_listos(self, paises) -> None:
        self.paises = paises
        self.pais["values"] = [n for n, _ in paises]
        if not self.ocupado and not self.buscando:
            self._decir("Elegí el tipo de ficha y apretá «Hacer la ficha».", GRIS)

    def _filtrar_paises(self, evento) -> None:
        if evento.keysym in ("Up", "Down", "Return", "Escape", "Tab"):
            return
        t = clave(self.pais.get())
        nombres = [n for n, _ in self.paises]
        primero = [n for n in nombres if clave(n).startswith(t)]
        self.pais["values"] = primero + [n for n in nombres if n not in primero and coincide(n, self.pais.get())]

    # ---- productos

    def _listar(self, resultados) -> None:
        self.resultados = resultados
        self.lista.delete(0, "end")
        for etiqueta, _, _ in resultados:
            self.lista.insert("end", "  " + etiqueta)

    def _producto_elegido(self, _evento=None) -> None:
        """Muestra en la casilla el producto elegido, sin rehacer la lista ni perder la selección."""
        elegido = self.lista.curselection()
        if not elegido:
            return
        etiqueta = self.resultados[elegido[0]][0]
        self.elegido_texto = etiqueta
        self.consulta.set(etiqueta)
        self.texto.icursor("end")
        if not self.ocupado:
            self._decir(f"Producto elegido: {etiqueta}.", GRIS)

    def _texto_cambio(self, *_) -> None:
        if self.elegido_texto is not None and self.consulta.get() == self.elegido_texto:
            return                      # lo escribió el programa al elegir de la lista
        self.elegido_texto = None
        self.id_busqueda += 1          # cualquier búsqueda en curso ya no corresponde a lo escrito
        self.buscando = False
        if posiciones(self.consulta.get()):
            self._listar([])
            return self._decir("Apretá Buscar para ver qué productos incluye ese código.", GRIS)
        self._listar(buscar_productos(self.consulta.get(), en_indec=False))

    def _buscar(self) -> None:
        texto = self.consulta.get()
        if self.elegido_texto is not None and texto == self.elegido_texto and self.lista.curselection():
            return self._decir(f"Producto elegido: {texto}. Apretá «Hacer la ficha».", GRIS)
        if not clave(texto):
            self._listar(buscar_productos("", en_indec=False))
            return self._decir("Elegí un producto de la lista.", GRIS)
        self.id_busqueda += 1
        identificador, self.buscando = self.id_busqueda, True
        self._listar([])  # mientras busca no queda a la vista la lista anterior
        self._decir("Buscando productos…", GRIS)

        def trabajo():
            try:
                r, mensaje, color = buscar_productos(texto), "", GRIS
                if r:
                    mensaje = f"Encontré {len(r)} {'opción' if len(r) == 1 else 'opciones'}. Elegí una de la lista."
                elif posiciones(texto):
                    mensaje, color = "No encontré ese código. Revisá el número.", ROJO
                else:
                    mensaje, color = "No encontré ese producto. Probá con otro nombre.", ROJO
            except fb.Freno as e:
                r = buscar_productos(texto, en_indec=False) if not posiciones(texto) else []
                mensaje = ((SIN_CONEXION + (" Abajo están los productos de la lista." if r else "")) if sin_red(e)
                           else "Ese código incluye demasiados productos. Probá con un código más largo.")
                color = ROJO
            return lambda: self._aplicar_busqueda(identificador, r, mensaje, color)
        self._en_hilo(trabajo)

    def _aplicar_busqueda(self, identificador: int, resultados, mensaje: str, color: str) -> None:
        if identificador != self.id_busqueda:
            return                      # llegó tarde: la persona ya escribió otra cosa
        self.buscando = False
        self._listar(resultados)
        self._decir(mensaje, color)

    # ---- la ficha

    def _decir(self, texto: str, color: str = GRIS) -> None:
        self.estado.configure(text=texto, fg=color)

    def _hacer(self) -> None:
        if self.ocupado:
            return
        tipo = self.tipo.get()
        pais = producto = None
        if tipo in ("pais", "ambos"):
            nombre, pais, problema = elegir_pais(self.pais.get(), self.paises)
            if problema:
                self.pais.focus_set()
                return self._decir(problema if self.paises else "Todavía no cargué la lista de países. Esperá un momento.", ROJO)
            self.pais.set(nombre)
        if tipo in ("producto", "ambos"):
            if self.buscando:
                return self._decir("Esperá a que termine la búsqueda y elegí un producto.", ROJO)
            elegido = self.lista.curselection()
            if not elegido:
                return self._decir("Falta el producto. Hacé clic en uno de la lista.", ROJO)
            _, nombre_producto, codigos = self.resultados[elegido[0]]
            producto = (nombre_producto, list(codigos))
        self.ocupado = True
        self.boton.configure(state="disabled", text="Preparando la ficha…", bg=GRIS)
        self._decir("Estoy buscando los datos en INDEC. Suele tardar un minuto; la primera vez baja la base oficial "
                    "(unos 40 MB) y puede tardar varios. Dejá la ventana abierta.", GRIS)

        def trabajo():
            bien, mensaje = hacer_ficha(tipo, pais, producto)
            return lambda: self._termino(bien, mensaje)
        self._en_hilo(trabajo)

    def _termino(self, bien: bool, mensaje: str) -> None:
        self.ocupado = False
        self.boton.configure(state="normal", text="Hacer la ficha", bg=AZUL)
        if not bien:
            return self._decir("No pude hacer la ficha. " + mensaje, ROJO)
        self.ultima = mensaje
        self.abrir.configure(state="normal")
        pdf = " (también en PDF)" if Path(mensaje).with_suffix(".pdf").exists() else ""
        self._decir(f"¡Listo! Guardé la ficha{pdf} y la estoy abriendo: " + Path(mensaje).name, VERDE)
        self._abrir_ficha(avisar_si_falta=False)

    def _abrir_ficha(self, avisar_si_falta: bool = True) -> None:
        if not self.ultima:
            return
        ruta = Path(self.ultima)
        try:
            os.startfile(str(ruta))
        except FileNotFoundError:
            self._decir("No encuentro la ficha. Buscala con «Abrir la carpeta de fichas».", ROJO)
        except OSError:
            self._decir(f"Guardé la ficha, pero Windows no pudo abrirla. Está en {ruta.parent}.", ROJO)

    def _abrir_carpeta(self) -> None:
        try:
            fb.SALIDAS.mkdir(parents=True, exist_ok=True)
            os.startfile(str(fb.SALIDAS))
        except OSError:
            self._decir(f"No pude abrir la carpeta. Las fichas están en {fb.SALIDAS}.", ROJO)


def nitidez() -> None:
    """Pide a Windows que no agrande la ventana estirándola: las letras salen nítidas."""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def autodiagnostico() -> int:
    """`--prueba`: hace dos fichas sin abrir la ventana ni Word y deja el resultado en prueba.txt, en la carpeta de fichas."""
    lineas = []
    try:
        paises = dict(lista_paises())
        lineas.append(f"países: {len(paises)}")
        lineas.append(f"productos comunes: {len(productos_comunes())}")
        lineas.append(f"código 0409: {[x[0] for x in buscar_productos('0409')]}")
        for tipo, pais, producto in (("pais", paises["Uruguay"], None), ("ambos", paises["Alemania"], ("miel", ["0409"]))):
            bien, mensaje = hacer_ficha(tipo, pais, producto)
            paginas = fb.contar_paginas(Path(mensaje)) if bien else None
            lineas.append(f"{tipo}: {'bien' if bien else 'MAL'} · {mensaje} · páginas contadas con Word: {paginas}")
        codigo = 0 if all(": bien" in x for x in lineas[-2:]) else 1
    except Exception as e:
        lineas.append(f"ERROR: {type(e).__name__}: {e}")
        codigo = 1
    fb.SALIDAS.mkdir(parents=True, exist_ok=True)
    (fb.SALIDAS / "prueba.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return codigo


if __name__ == "__main__":
    if "--prueba" in sys.argv:
        sys.exit(autodiagnostico())
    nitidez()
    marca.fuentes_para_el_programa()   # antes de crear la ventana, para que pueda usar Montserrat
    Ventana().mainloop()
