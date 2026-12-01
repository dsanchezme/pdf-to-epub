# pdf-to-epub

Convierte libros en PDF en **EPUB 3 adaptables** (texto que fluye, no páginas fijas), pensados para leer cómodamente en teléfonos, tablets y lectores de tinta electrónica.

La herramienta **mide cada PDF** antes de convertirlo y decide a partir de esas medidas, en vez de aplicar reglas fijas. Al final entrega un **informe de diagnóstico con propuestas** y un archivo de ajustes que puedes editar para afinar el resultado.

Todo es software libre y gratuito: Python, [PyMuPDF](https://pymupdf.readthedocs.io/) y [EPUBCheck](https://www.w3.org/publishing/epubcheck/). No usa servicios de pago ni APIs externas.

## Qué hace

| Problema del PDF | Qué hace la herramienta |
|---|---|
| Cabeceras, pies y números de página | Detecta el texto que se repite en los bordes de las páginas y aprende la numeración del libro. Así no borra un año en la portada ni el número de capítulo sobre un título. |
| Líneas cortadas y palabras con guion | Reconstruye los párrafos usando la sangría, el interlineado y la prueba tipográfica de "¿cabía la siguiente palabra en esta línea?". Une las palabras partidas y, con el vocabulario del propio libro, distingue un corte de una palabra compuesta. |
| Párrafos partidos entre páginas | Los une cuando la página siguiente continúa el mismo párrafo. |
| Títulos | Clasifica los estilos (tamaño, negrita, alineación) que funcionan como títulos y les asigna niveles. Genera capítulos, un índice navegable anidado y la NCX para lectores antiguos. |
| Índice impreso | Lo detecta (líneas con puntos y número de página) y lo sustituye por el índice navegable. |
| Notas al pie | Detecta las llamadas en superíndice y el texto de la nota al pie de la página. Las enlaza en ambos sentidos (los lectores compatibles las muestran como ventana emergente). |
| Cursivas y negritas | Se conservan como `<em>` y `<strong>`. |
| Citas, versos, listas | El texto más pequeño o con sangría queda como cita. Si sus líneas son cortas se conservan los saltos de verso. |
| Separadores de escena (`* * *`) | Se conservan centrados. |
| Portada y preliminares | Usa la imagen de portada si existe. La portada interior y la dedicatoria se mantienen centradas, cada una en su propia página. |
| Imágenes | Se extraen y se adaptan al ancho de la pantalla. |
| Texto en letras espaciadas (`L O S  P A D R E S`) | Se recompone (`LOS PADRES`). |

La hoja de estilos usa solo unidades relativas y no fija colores, para que el lector aplique su tamaño de letra, sus márgenes y el modo noche.

## Uso

```bash
pip install .            # o: pip install -e ".[dev]" para desarrollar
pdf2epub libro.pdf       # crea libro.epub y la carpeta libro.report/
```

Opciones útiles:

```bash
pdf2epub libro.pdf -o salida.epub --title "Título" --author "Autor" --lang es
pdf2epub libro.pdf --check            # valida además con epubcheck
pdf2epub libro.pdf --config ajustes.json
```

Para `--check` necesitas Java y EPUBCheck. Puedes tener `epubcheck` en el PATH o definir `EPUBCHECK_JAR=/ruta/epubcheck.jar`.

## Informe y ajustes

En `<salida>.report/` encontrarás:

- `report.md`: el resumen legible. Incluye la fuente y el tamaño del texto base, los márgenes, las páginas especiales, las cabeceras eliminadas, los títulos por nivel, las notas, las palabras unidas y el **porcentaje de texto conservado**. Este último comprueba que ninguna letra del PDF se perdió.
- `report.json`: lo mismo en formato máquina.
- `suggested-config.json`: los valores detectados, listos para editar.

El diagnóstico avisa, entre otras cosas, de:

- páginas escaneadas sin texto (sugiere OCR gratuito con `ocrmypdf`),
- títulos no detectados o posibles títulos omitidos,
- notas sin enlazar,
- palabras unidas dudosas,
- párrafos sospechosamente largos,
- pérdida de texto.

### Claves de `--config`

```json
{
  "metadata": {"title": "…", "author": "…", "language": "es", "publisher": "…", "date": "1971"},
  "heading_styles": {"20.0B": 1, "18.0B": 2, "16.0B": 3},
  "split_level": 2,
  "toc_depth": 3,
  "toc_pages": [3],
  "front_pages": ["2", "4"],
  "skip_pages": ["360-367"],
  "remove_patterns": ["^Copyright"],
  "body_size": 16.0,
  "indent": 35.0,
  "extra_css": "p { text-align: left; }"
}
```

- Las páginas se numeran desde 1. Los rangos se escriben como `"3-5"`.
- Los estilos se escriben como `<tamaño>[B][I]`. Por ejemplo, `18.0B` es 18 pt en negrita. La tabla de estilos de `report.md` muestra cuáles existen en tu libro.

## Arquitectura

```
pdf2epub/
  extract.py    PDF → líneas visuales con estilo (fuente, tamaño, negrita, cursiva, posición) e imágenes
  analyze.py    medidas del documento: texto base, márgenes por página par/impar, sangría, interlineado,
                cabeceras/pies/folios, tipos de página (cubierta, preliminares, índice), notas, estilos de título
  structure.py  líneas → modelo del libro: secciones, títulos, párrafos, citas/versos, escenas, imágenes, notas
  text.py       texto en línea: unión de líneas, guiones, cursivas/negritas, llamadas de nota
  epub.py       XHTML + CSS para pantallas pequeñas + OPF/nav/NCX → .epub (EPUB 3, compatible con lectores EPUB 2)
  report.py     diagnóstico, propuestas y ajustes sugeridos
  cli.py        línea de comandos
```

## Pruebas

```bash
pytest
```

Las pruebas generan un PDF sintético con cabeceras, folios, palabras partidas, una nota al pie, cursivas, versos, un separador de escena y un párrafo que cruza de página. Comprueban cada caso y validan el EPUB con EPUBCheck cuando está disponible. GitHub Actions las ejecuta en cada cambio.

## Limitaciones conocidas

- Los PDF escaneados necesitan OCR previo (`ocrmypdf`, gratuito).
- La maquetación a varias columnas, las tablas complejas y las fórmulas matemáticas aún no se reconstruyen de forma específica.

## Licencia

PyMuPDF se distribuye bajo AGPL-3.0, así que este proyecto usa la misma licencia. Su uso es gratuito.
