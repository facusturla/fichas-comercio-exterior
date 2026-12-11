# Fichas de comercio exterior argentino

Genera fichas de una página con datos públicos de INDEC, en Word y PDF:

- **Argentina y otro país:** intercambio, saldo y diez principales productos de cada lado.
- **Un producto argentino:** valor, toneladas, valor por tonelada, destinos y serie de seis años.
- **Un producto a un país:** lo mismo, limitado a ese destino.

Versión del 11/12/2026. Datos de INDEC hasta octubre de 2026.

## Descargar el programa

1. Bajar `Fichas.de.comercio.exterior.zip` desde la [última versión](https://github.com/facusturla/fichas-comercio-exterior/releases/latest).
2. Descomprimir el zip entero en cualquier carpeta.
3. Abrir `Fichas de comercio exterior.exe`.

La primera vez Windows puede mostrar el cartel azul «Windows protegió su PC», porque el programa no tiene firma digital: tocar «Más información» y después «Ejecutar de todas formas». No necesita instalar Python. Necesita internet y, para el PDF, Microsoft Word.

## Cómo se usa

**Con el programa (sin comandos).** Doble clic en «Fichas de comercio exterior», en el Escritorio. Se elige el tipo de ficha, el país y el producto, y se aprieta «Hacer la ficha». Tarda cerca de un minuto y la ficha se abre sola. El producto se elige de una lista de nombres comunes, escribiendo una palabra (miel) o un código arancelario (2204, 0201 0202, 2204.21.00).

**Para dárselo a otra persona.** Pasarle el zip de la última versión: se descomprime entero y se abre `Fichas de comercio exterior.exe`. No necesita Python. Guarda las fichas en `Documentos\Fichas de comercio exterior`. Necesita internet y, para el PDF y el control de páginas, Microsoft Word. La primera vez instala la tipografía Montserrat para ese usuario (no pide permisos de administrador). Para comprobar una instalación: `"Fichas de comercio exterior.exe" --prueba` deja `prueba.txt` en esa carpeta.

**Por comandos.**

```
python -P ficha_bilateral.py Brasil
python -P ficha_bilateral.py "Estados Unidos"
python -P ficha_producto.py 2204 --nombre "vinos"
python -P ficha_producto.py 0201 0202 --nombre "carne bovina" --pais "Estados Unidos"
```

Cada ficha deja en `salidas/` el `.docx`, el `.pdf` y un `.md` con las cifras de respaldo, la lista completa de puntos a favor y las notas internas.

## Diseño

Tipografía Montserrat (Light en títulos, SemiBold en énfasis), colores de la bandera argentina (celeste, blanco y el amarillo del sol), secciones numeradas «01.», encabezado «> sección // fecha» y una franja celeste y blanca con un sol en el pie. Nombres, colores y plantilla están en `marca.py`; el armado de la ficha, en `estilo_polonia.py` (el archivo conserva el nombre del primer diseño).

## De dónde salen los datos

De la **base de datos del comercio exterior de bienes** que INDEC publica para descargar (https://comex.indec.gob.ar/files/zips/). Es la publicación completa: trae una tabla de control con el total de filas y de dólares, y el programa comprueba cada archivo contra ese total antes de usarlo (`base_indec.py`). Exportaciones FOB, importaciones CIF, dólares corrientes. El período lo fija INDEC: último mes publicado contra igual período del año anterior.

| Dato de la ficha | Archivo y tabla de INDEC |
|---|---|
| Producto: valor, toneladas, destinos, serie | `exports_AAAA_M.zip`, tabla `exponm` (mensual, prioriza el producto) y `exports_AAAA_Y.zip`, tabla `expona` (acumulada) |
| País: diez principales productos exportados | `exports_AAAA_Y.zip`, tabla `expopa` (acumulada, prioriza el país) |
| País: diez principales productos importados | `imports_AAAA_Y.zip`, tabla `impoa` (las importaciones no tienen secreto estadístico) |
| País: totales exportado e importado, por mes | Sistema de consulta del sitio, cotejado contra la base |

**Cualquier cifra se puede repetir:** se baja el archivo, se filtra el código NCM (y el país) y se suma la columna de dólares. El `.md` de cada ficha dice qué archivos y qué códigos usar.

El sistema de consulta del sitio (comex.indec.gob.ar) es la segunda publicación y se usa para cotejar. Si las dos difieren, la ficha usa la base y lo deja escrito. Caso conocido: la pantalla «Socios comerciales» muestra las importaciones 2025 de partes de teléfonos (NCM 85177900) con un valor menor que la base, para China y para Vietnam; el total del país coincide en las dos, así que el error es de esa pantalla.

La primera vez el programa baja unos 40 MB; después los guarda y solo vuelve a bajar cuando INDEC actualiza.

**Actualización mensual.** Cada vez que se hace una ficha, el programa le pregunta a INDEC cuál es el último mes publicado; si hay uno nuevo, baja los archivos y los usa. No hay que hacer nada. INDEC publica el comercio exterior una vez por mes, cerca del día 19 (octubre de 2026 salió el 19/11; noviembre sale el 18/12/2026). Los archivos nuevos reemplazan a los anteriores con el mismo nombre, y el programa borra los años que salen de la serie de seis, así que la copia guardada se mantiene cerca de 100 MB. Las fichas también se reemplazan: hacer de nuevo «Brasil» pisa la ficha anterior de Brasil.

## Cómo se arma la lectura

El titular lleva siempre el valor y su variación, aunque sea mala. Un punto a favor solo aparece si es verdadero y lleva su número. No se explican causas. Reglas principales:

- Los puntos no repiten el titular; en el Word entran hasta cuatro.
- Una cifra se muestra sin aclaración solo si es la real con los dígitos que se ven (ver «Secreto estadístico»).
- «Ya superó todo el año anterior» solo cuando lo superó por más de 1%.
- «El mayor desde…» solo si supera al menos tres años seguidos con dato comparable.
- Con varios códigos se dice «valor medio por tonelada», no «precio».
- El texto solo nombra destinos que están en el cuadro, y dice lo mismo que el cuadro.
- Un déficit que se achica se dice como mejora; un empate no se presenta como superación.
- Las notas que empiezan con «Interno:» son para quien revisa: quedan en el `.md` y no van al Word.

## Secreto estadístico: cómo se llega al número real

INDEC no publica algunas celdas de exportación (un producto hacia un país en un mes) para no revelar datos de una empresa. En su lugar pone una marca, «s1» a «s10», que dice **en qué rango está el valor** (por ejemplo «s3»: entre 25 y 150 mil dólares; «s8»: entre 15 y 100 millones). El monto no desaparece: va a la línea del país «Confidencial» de ese producto, o al producto «99999999» si se reserva el producto entero. Todo esto está en el «Leame» que viene dentro de cada descarga.

Con eso el programa no estima nada. Para cada cifra calcula el mínimo y el máximo que INDEC permite demostrar, y además cruza la tabla mensual con la acumulada, que suele tener menos reservas:

| Situación | Qué muestra la ficha |
|---|---|
| Mínimo y máximo se escriben igual (por ejemplo los dos dan «725 millones») | La cifra, sin aclaración: es la real con los dígitos que se muestran. |
| Difieren poco | El rango o el mínimo: «entre US$ 519 y 520 millones», «al menos +24,5%». |
| Difieren mucho | «Entre US$ 3.172 y 3.257 millones»; no se comparan períodos ni se dan puntos de valor. |
| No se publica nada | No hace la ficha y lo explica. |

En los cuadros, `*` marca destinos o años con registros reservados, `≥` un mínimo demostrable, `n/c` un porcentaje que no se puede afirmar y `s/d` un dato que INDEC no publica. Las toneladas y el valor por tonelada salen de los registros publicados con peso, y solo se muestran si cubren al menos el 99% del valor del año.

## Pruebas y controles

```
python -m unittest test_producto test_ficha
python -P chequeo_en_vivo.py
```

- 78 pruebas sin red: lectura de la base y de sus totales de control, aritmética de las celdas reservadas, cálculo completo con una base sintética, redacción, los dos Word y las funciones del programa.
- `chequeo_en_vivo.py` compara con red la base descargable contra el sistema de consulta del sitio: totales por país, y lo publicado mes a mes de los principales productos. El 24/11/2026: 95 comparaciones en doce países, sin fallas. Correrlo después de cada actualización de INDEC.
- Revisiones externas en `ideas/`: recálculo independiente de 1.579 cifras (Astra), código (Astra), lectura de economista y lectura final (Neon), prueba del programa (Sol). Son anteriores al paso a la base descargable, que resolvió las diferencias que habían quedado.

Antes de escribir, el programa frena si: INDEC no responde y no hay copia guardada; un archivo no cierra con su total de control; el país no se identifica; la suma mensual no coincide con el acumulado; el intercambio es menor a US$ 1 millón; los códigos no rigen en los dos años comparados; la ficha está abierta en Word. Si el total de un país difiere entre la base y el sitio, lo avisa en el archivo de revisión.

## Lo que sigue siendo trabajo de una persona

1. **Leer la ficha antes de entregarla.** Los párrafos se escriben por reglas. El archivo `_revision.md` o `.md` lista los avisos, por ejemplo rubros atípicos como obras de arte o una diferencia entre las dos publicaciones de INDEC.
2. **Lista de productos.** `productos_comunes.csv` (nombre; códigos; aclaración) se amplía con el Bloc de notas.

Los productos se nombran con la descripción completa de la posición arancelaria, tal como la publica INDEC (con sus abreviaturas desplegadas: «p/» → «para»). Ya no hay nombres cortos propuestos a mano. Dentro de una oración va la primera parte de la descripción.

## Límites conocidos

- Con las descripciones completas, la ficha de un país ocupa dos páginas (exportaciones en la primera, importaciones en la segunda). La de producto sigue en una.
- La serie usa los códigos que regían cada año; si la nomenclatura cambió, ese año sale «s/d».
- No se controla que el año anterior esté completo antes de llamarlo «año completo». Hoy 2025 está cerrado.
- La ventana pide una pantalla de al menos 768 píxeles de alto.
- Valores en dólares corrientes, sin ajustar por inflación.

## Archivos

- `Fichas.pyw`: el programa de ventana. `crear_acceso_directo.py` rehace el ícono del Escritorio.
- `ficha_bilateral.py`, `ficha_producto.py`: cálculo y redacción. `estilo_polonia.py`, `marca.py`: diseño.
- `base_indec.py`: lectura de la base descargable de INDEC. `plantilla/`, `fuentes/` (Montserrat, licencia SIL OFL), `productos_comunes.csv`. `nombres_cortos.csv` ya no se usa.
- `salidas/`: fichas hechas (`anteriores/` guarda las de versiones previas). `cache/` guarda la base bajada (unos 100 MB) y se puede borrar.
- `programa/`: el ejecutable para entregar (no está en el repositorio: se baja de la página de versiones). Se rehace con PyInstaller cuando cambia el código.
- `verificacion/`, `verificacion_programa/`: evidencia de las revisiones (55 MB de descargas de INDEC; se pueden borrar).
