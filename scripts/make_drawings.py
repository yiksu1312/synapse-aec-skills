"""Build fictional public test drawings. All positions are in PDF user space."""
from io import BytesIO
from pathlib import Path
import sys

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, DictionaryObject, FloatObject, NameObject,
                           RectangleObject, TextStringObject)
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas
from PIL import Image, ImageDraw

NAVY, TEAL, LIGHT = "#163043", "#127568", "#dcebe6"


def label(c, x, y, value, size=11, color=NAVY, font="Helvetica"):
    c.setFillColor(HexColor(color))
    c.setFont(font, size)
    c.drawString(x, y, value)


def frame(c, number, title, index):
    c.setStrokeColor(HexColor("#b4c7c4"))
    c.setLineWidth(.6)
    c.rect(24, 24, 792, 502)
    c.line(24, 91, 816, 91)
    label(c, 42, 497, "HP   /   FIELD STUDY       +       HARBOR PARK", 11, TEAL, "Helvetica-Bold")
    label(c, 663, 497, f"ISSUE B     /     {index:02d} OF 05", 10)
    label(c, 42, 58, "TITLE: " + title, 16, NAVY, "Helvetica-Bold")
    label(c, 42, 38, "SYNTHETIC TRAINING SET     /     NOT FOR CONSTRUCTION", 9, TEAL)
    label(c, 551, 58, "REV: B", 12)
    label(c, 635, 55, "SHEET: " + number, 21, NAVY, "Helvetica-Bold")


def plan(c, refs):
    c.setFillColor(HexColor("#edf4f2"))
    c.roundRect(70, 141, 452, 302, 18, fill=1, stroke=0)
    c.setStrokeColor(HexColor("#8db2a9"))
    c.setLineWidth(.65)
    for x in range(90, 520, 24):
        c.line(x, 155, x, 425)
    for y in range(161, 431, 24):
        c.line(80, y, 508, y)
    for width, color in [(43, "#91a7af"), (40, "#ffffff")]:
        c.setLineWidth(width)
        c.setStrokeColor(HexColor(color))
        c.bezier(71, 201, 250, 194, 287, 402, 520, 400)
    c.setLineWidth(1)
    for x, y, r in [(138, 379, 31), (212, 371, 25), (284, 408, 22), (354, 230, 35),
                    (446, 207, 27), (159, 282, 17), (249, 179, 20)]:
        c.setStrokeColor(HexColor(TEAL))
        c.setFillColor(HexColor("#c4e1d4"))
        c.circle(x, y, r, fill=1)
        c.circle(x, y, r*.64)
        c.circle(x, y, 2, fill=1)
    c.setStrokeColor(HexColor(NAVY))
    c.rect(325, 368, 50, 9)
    c.rect(187, 221, 47, 10)
    label(c, 82, 114, "NORTH   ^       DIAGRAMMATIC PLAN   /   NTS", 9, TEAL)
    for i, (code, text) in enumerate(refs):
        y = 405 - 74*i
        x0, y0 = [(362, 375), (388, 313), (355, 230), (445, 205)][i]
        c.setLineWidth(.8)
        c.setStrokeColor(HexColor(NAVY))
        c.line(x0, y0, 555, y)
        c.line(555, y, 590, y)
        c.setFillColor(HexColor(NAVY))
        c.circle(x0, y0, 2.5, fill=1)
        label(c, 608, y+3, code, 16, NAVY, "Helvetica-Bold")
        label(c, 608, y-14, text, 10, TEAL)


def details(c, rows):
    for i, (num, title) in enumerate(rows):
        x = 71 + 365*i
        c.setStrokeColor(HexColor("#8ca8a7"))
        c.setLineWidth(.8)
        c.rect(x, 148, 318, 286)
        c.setFillColor(HexColor(LIGHT))
        c.rect(x+25, 230, 268, 36, fill=1)
        for k in range(16):
            c.line(x+25+16*k, 230, x+41+16*k, 266)
        c.setStrokeColor(HexColor(NAVY))
        c.setLineWidth(1.5)
        c.rect(x+115, 219, 90, 30, fill=1)
        c.rect(x+149, 249, 22, 93, fill=1)
        c.rect(x+72, 342, 175, 12, fill=1)
        c.line(x+27, 266, x+292, 266)
        label(c, x+20, 183, "DETAIL " + num + " - " + title, 14, NAVY, "Helvetica-Bold")
        label(c, x+20, 163, "SCHEMATIC SECTION   /   NTS", 9, TEAL)


def numbers(seq):
    return ArrayObject([FloatObject(x) for x in seq])


def mark(w, page, subtype, bounds, text="", **extra):
    d = DictionaryObject({NameObject("/Type"): NameObject("/Annot"),
                          NameObject("/Subtype"): NameObject("/"+subtype),
                          NameObject("/Rect"): RectangleObject(bounds)})
    if text:
        d[NameObject("/Contents")] = TextStringObject(text)
    for key, value in extra.items():
        d[NameObject("/"+key)] = value
    return w.add_annotation(page, d)


def harbor(w):
    note = mark(w, 0, "Text", [736, 324, 756, 344], "Confirm 7/L-501 before issue.")
    mark(w, 0, "FreeText", [525, 111, 780, 137], "Verify bench connection",
         CL=numbers([350, 370, 550, 137]), DA=TextStringObject("/Helv 10 Tf 0 g"))
    mark(w, 0, "Highlight", [602, 326, 690, 352], "Check detail number",
         QuadPoints=numbers([606, 349, 684, 349, 606, 331, 684, 331]), C=numbers([1, .85, .3]))
    mark(w, 0, "Ink", [601, 175, 685, 204], "Review illegible number",
         InkList=ArrayObject([numbers([605, 181, 622, 185, 675, 182])]), C=numbers([.8, .2, .1]))
    mark(w, 0, "Popup", [550, 145, 700, 230], Parent=note.indirect_reference)
    mark(w, 0, "Link", [43, 36, 110, 48], Border=numbers([0, 0, 0]))


def make(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)

    def start(size=(620, 420)):
        stream = BytesIO()
        c = Canvas(stream, pagesize=size, invariant=1, pageCompression=1)
        c.setTitle("Harbor Park | Synthetic drawing study")
        c.setAuthor("synapse-aec-skills")
        return c, stream

    def finish(name, edit=None):
        c.save()
        w = PdfWriter(clone_from=PdfReader(stream))
        if edit:
            edit(w)
        w.write(folder / (name + ".pdf"))

    c, stream = start((840, 550))
    for i, (number, title, rows) in enumerate([
        ("L-101", "Layout Plan", [("3/L-501", "BENCH"), ("7/L-501", "EDGE CONDITION"),
                                  ("3/A-501", "CANOPY"), ("?/L-501", "VERIFY IN FIELD")]),
        ("L-201", "Planting Plan", [("2/L-601", "PLANT SUPPORT"), ("7/L-502", "SOIL MIX"),
                                    ("5/l-501", "SEAT WALL")]),
        ("L-501", "Site Details", [("3", "Bench Footing"), ("5", "Seat Wall")]),
        ("L-502", "Planting Details", [("2", "Tree Pit")]),
        ("A-501", "Architectural Details", [("3", "Canopy Connection")]),
    ], 1):
        frame(c, number, title, i)
        (plan if i <= 2 else details)(c, rows)
        c.showPage()
    finish("harbor", harbor)

    def rotate(w):
        for i, turn in enumerate([90, 180, 270, 0]):
            p = w.pages[i]
            p.cropbox = RectangleObject([40, 30, 580, 390])
            p.rotate(turn)
            mark(w, i, "Text", [100, 100, 120, 120], "A note with no target.")
    c, stream = start()
    for i in range(4):
        label(c, 60, 352, "SHEET NO. L-10" + str(i+1))
        label(c, 60, 322, "REV B")
        label(c, 120, 210, "03/L-501")
        label(c, 60, 6, "5/L-999")
        c.showPage()
    finish("rotated", rotate)
    c, stream = start()
    label(c, 50, 360, "SHEET: L-101")
    label(c, 50, 330, "REV B")
    label(c, 50, 300, "03")
    label(c, 68, 300, "/")
    label(c, 78, 300, "L-501")
    label(c, 50, 245, "03/L-501")
    label(c, 50, 210, "12/16/2026    1/4 inch   3/4    path/TOOL   ABC3/L-501/extra")
    label(c, 50, 175, "7/")
    label(c, 50, 158, "L-505")
    finish("fragments")
    c, stream = start()
    label(c, 50, 350, "SHEET: L-101")
    label(c, 50, 320, "REV B")
    label(c, 50, 180, "2/L-999")
    c.showPage()
    img = Image.new("RGB", (500, 300), "white")
    ImageDraw.Draw(img).text((10, 10), "SHEET: L-999   7/L-501", fill="black")
    c.drawInlineImage(img, 50, 50)
    finish("mixed")
    c, stream = start()
    label(c, 50, 350, "SHEET: L-101")
    label(c, 50, 310, "SHEET: A-101")
    label(c, 50, 120, "3/L-501")
    finish("ambiguous")
    c, stream = start()
    label(c, 50, 100, "Restricted example")
    finish("encrypted", lambda w: w.encrypt("testing"))
    (folder/"damaged.pdf").write_bytes(b"%PDF-1.4\ntruncated\n")


if __name__ == "__main__":
    make(sys.argv[1] if len(sys.argv) > 1 else "build/pdf-fixtures")
