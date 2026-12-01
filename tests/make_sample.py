"""Build a synthetic book PDF that exercises the converter's heuristics.

Text is wrapped with a real greedy line breaker (ragged right) so paragraph
detection is tested the way real books are typeset."""

import pymupdf

W, H = 420, 595
LEFT, RIGHT = 50, 370
BODY = 11
LEAD = 14
INDENT = 18

P1 = ("Era una mañana fría cuando el viajero llegó al pueblo. Nadie salió a recibirlo, y las ventanas "
      "permanecían cerradas como ojos dormidos en la madrugada silenciosa del valle.")
P2 = ("Caminó por la calle principal hasta la plaza, donde una fuente seca guardaba silencio y los "
      "gorriones dormían entre las piedras.")
P3 = ("Más tarde encontró una posada abierta y entró a descansar junto al fuego, con el sombrero entre "
      "las manos y la mirada perdida en las brasas.")


def wrap(text, first_indent, hyphenate=None):
    """Greedy wrap; `hyphenate` maps a word to (head, tail) to force a split."""
    words = text.split()
    lines, cur, x0 = [], "", LEFT + first_indent
    width = RIGHT - x0
    i = 0
    while i < len(words):
        w = words[i]
        cand = (cur + " " + w).strip()
        if pymupdf.get_text_length(cand, "helv", BODY) <= width:
            cur = cand
            i += 1
            continue
        if hyphenate and w in hyphenate:
            head, tail = hyphenate[w]
            c2 = (cur + " " + head + "-").strip()
            if pymupdf.get_text_length(c2, "helv", BODY) <= width:
                lines.append((c2, x0))
                cur, x0, width = tail, LEFT, RIGHT - LEFT
                i += 1
                continue
        lines.append((cur, x0))
        cur, x0, width = "", LEFT, RIGHT - LEFT
    if cur:
        lines.append((cur, x0))
    return lines


def put(page, y, lines):
    for text, x in lines:
        page.insert_text((x, y), text, fontname="helv", fontsize=BODY)
        y += LEAD
    return y


def furniture(page, n):
    page.insert_text((W / 2 - 5, H - 30), str(n), fontname="helv", fontsize=9)
    page.insert_text((LEFT, 30), "EL VIAJERO", fontname="helv", fontsize=8)


def build(path):
    doc = pymupdf.open()
    p = doc.new_page(width=W, height=H)  # title page
    p.insert_text((120, 200), "EL VIAJERO", fontname="hebo", fontsize=26)
    p.insert_text((150, 240), "Ana Autora", fontname="helv", fontsize=14)
    p.insert_text((190, 500), "2024", fontname="helv", fontsize=12)

    # page 2: chapter opening
    p = doc.new_page(width=W, height=H)
    furniture(p, 2)
    p.insert_text((180, 90), "CAPÍTULO I", fontname="helv", fontsize=12)
    p.insert_text((160, 120), "La llegada", fontname="hebo", fontsize=18)
    y = put(p, 170, wrap(P1, INDENT, {"permanecían": ("perma", "necían")}))
    y = put(p, y, wrap(P2, INDENT))
    p.insert_text((190, y + 6), "* * *", fontname="helv", fontsize=BODY)
    y += 2 * LEAD
    # paragraph with a footnote marker after "posada"
    head = "Más tarde encontró una posada"
    p.insert_text((LEFT + INDENT, y), head, fontname="helv", fontsize=BODY)
    x = LEFT + INDENT + pymupdf.get_text_length(head, "helv", BODY)
    p.insert_text((x + 0.5, y - 4), "1", fontname="helv", fontsize=7)
    rest = " abierta y entró a descansar junto"
    p.insert_text((x + 5, y), rest, fontname="helv", fontsize=BODY)
    y += LEAD
    y = put(p, y, [("al fuego, con el sombrero entre las manos.", LEFT)])
    p.insert_text((LEFT, H - 70), "1", fontname="helv", fontsize=6)
    p.insert_text((LEFT + 5, H - 66), "La posada del Cuervo, cerrada desde 1950.", fontname="helv", fontsize=8)

    # page 3: paragraph continues from page 2? start a paragraph that crosses the page break
    lines = wrap(P3 + " " + P1, INDENT)
    y = put(p, y, lines[:2])
    p = doc.new_page(width=W, height=H)
    furniture(p, 3)
    y = put(p, 70, lines[2:])
    # italic word inside a paragraph
    y += 0
    seg = [("Le dijeron que el ", "helv"), ("Cuervo", "heit"), (" ya no volvería nunca.", "helv")]
    x = LEFT + INDENT
    for t, f in seg:
        p.insert_text((x, y), t, fontname=f, fontsize=BODY)
        x += pymupdf.get_text_length(t, f, BODY)
    y += LEAD
    # an indented quotation in smaller type, verse-like
    for t in ("Viajero, no hay camino,", "se hace camino al andar."):
        p.insert_text((LEFT + 60, y + 8), t, fontname="helv", fontsize=9.5)
        y += 12
    y += 14
    put(p, y, wrap(P2, INDENT))

    # page 4: second chapter
    p = doc.new_page(width=W, height=H)
    furniture(p, 4)
    p.insert_text((180, 90), "CAPÍTULO II", fontname="helv", fontsize=12)
    p.insert_text((160, 120), "El regreso", fontname="hebo", fontsize=18)
    put(p, 170, wrap("Al día siguiente partió temprano hacia la sierra, sin mirar atrás.", INDENT))
    doc.save(path)


if __name__ == "__main__":
    import sys
    build(sys.argv[1] if len(sys.argv) > 1 else "sample.pdf")
