"""Generate a new sample. Recheck its bytes and update the demo digest if the renderer changes."""
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from make_drawings import frame, plan, details, NAVY

if __name__ == "__main__":
    dest = Path(__file__).resolve().parents[1] / "examples/pdf/review-lab.pdf"
    c = Canvas(str(dest), pagesize=(840, 550), invariant=1)
    c.setTitle("Harbor Park | Two-sheet review exercise")
    for number, title, i in [("L-101", "Layout Plan", 1), ("L-501", "Site Details", 2)]:
        frame(c, number, title, i)
        c.setFillColorRGB(1, 1, 1)
        c.rect(650, 490, 160, 22, fill=1, stroke=0)
        c.setFillColor(HexColor(NAVY))
        c.setFont("Helvetica", 10)
        c.drawString(663, 497, f"ISSUE B     /     {i:02d} OF 02")
        if i == 1:
            plan(c, [("8/L-501", "BENCH FOOTING")])
            # Deliberately simulate a stale text layer. The vector strokes read 3.
            c.setFillColorRGB(1,1,1)
            c.rect(607, 406, 10, 16, stroke=0, fill=1)
            c.setStrokeColor(HexColor(NAVY))
            c.setLineWidth(2.2)
            c.bezier(609.6,416.4,610,420.7,618.8,418.8,614.5,414.7)
            c.line(614.5,414.7,612,413.7)
            c.bezier(612,413.7,618.8,414.1,614.4,404.4,609.3,410.3)
        else:
            details(c, [("3","BENCH FOOTING")])
        c.showPage()
    c.save()
