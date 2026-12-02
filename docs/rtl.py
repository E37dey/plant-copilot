"""Small helpers for Hebrew (RTL) Word and PowerPoint files that render correctly in Word.

Hebrew runs get w:rtl, Latin runs do not, and an RLM follows every Latin run so
punctuation stays on the right side. One font (Arial) for both scripts.
"""

from __future__ import annotations

import re

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

FONT = "Arial"
INK = RGBColor(0x13, 0x23, 0x2B)
TEAL = RGBColor(0x0E, 0x6E, 0x78)
GRAY = RGBColor(0x5A, 0x6B, 0x72)
LAT = re.compile(r"[A-Za-z][A-Za-z0-9&/.+\-#@_%]*(?:[ ,/&+\-:.]+[A-Za-z0-9][A-Za-z0-9&/.+\-#@_%]*)*")


def _rpr(run, size, bold, color, rtl, italic=False):
    rp = run._r.get_or_add_rPr()
    f = OxmlElement("w:rFonts")
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        f.set(qn(a), FONT)
    rp.append(f)
    if bold:
        rp.append(OxmlElement("w:b")); rp.append(OxmlElement("w:bCs"))
    if italic:
        rp.append(OxmlElement("w:i")); rp.append(OxmlElement("w:iCs"))
    c = OxmlElement("w:color"); c.set(qn("w:val"), str(color)); rp.append(c)
    for t in ("w:sz", "w:szCs"):
        s = OxmlElement(t); s.set(qn("w:val"), str(int(size * 2))); rp.append(s)
    if rtl:
        rp.append(OxmlElement("w:rtl"))


def add_text(p, text, size=11, bold=False, color=INK, italic=False):
    pos = 0
    for m in LAT.finditer(text):
        if m.start() > pos:
            _rpr(p.add_run(text[pos:m.start()]), size, bold, color, True, italic)
        _rpr(p.add_run(m.group()), size, bold, color, False, italic)
        _rpr(p.add_run("‏"), size, bold, color, True, italic)
        pos = m.end()
    if pos < len(text):
        _rpr(p.add_run(text[pos:]), size, bold, color, True, italic)


def _bidi(p, space_after=4, space_before=0, indent=0):
    pPr = p._p.get_or_add_pPr()
    pPr.append(OxmlElement("w:bidi"))
    jc = OxmlElement("w:jc"); jc.set(qn("w:val"), "left"); pPr.append(jc)  # "left" in a bidi paragraph = start (right)
    pf = p.paragraph_format
    pf.space_after = Pt(space_after); pf.space_before = Pt(space_before); pf.line_spacing = 1.15
    if indent:
        pf.right_indent = Cm(indent)
    return p


class Doc:
    def __init__(self):
        self.d = Document()
        s = self.d.sections[0]
        s.page_height, s.page_width = Cm(29.7), Cm(21.0)
        s.top_margin = s.bottom_margin = Cm(1.8); s.left_margin = s.right_margin = Cm(2.0)
        s._sectPr.append(OxmlElement("w:bidi"))

    def title(self, text, sub=None):
        add_text(_bidi(self.d.add_paragraph(), 2), text, 24, True, TEAL)
        if sub:
            add_text(_bidi(self.d.add_paragraph(), 14), sub, 12, False, GRAY)

    def h1(self, text):
        p = _bidi(self.d.add_paragraph(), 6, 14)
        p.paragraph_format.keep_with_next = True
        add_text(p, text, 16, True, TEAL)
        pPr = p._p.get_or_add_pPr(); b = OxmlElement("w:pBdr"); bt = OxmlElement("w:bottom")
        for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "9DB3C8")):
            bt.set(qn(k), v)
        b.append(bt); pPr.append(b)

    def h2(self, text):
        p = _bidi(self.d.add_paragraph(), 3, 8)
        p.paragraph_format.keep_with_next = True
        add_text(p, text, 13, True, INK)

    def p(self, text, bold=False, color=INK, italic=False, size=11):
        add_text(_bidi(self.d.add_paragraph()), text, size, bold, color, italic)

    def lead(self, label, text):
        p = _bidi(self.d.add_paragraph())
        add_text(p, label + " ", 11, True)
        add_text(p, text, 11)

    def bullets(self, items):
        for it in items:
            p = _bidi(self.d.add_paragraph(), 2, indent=0.4)
            add_text(p, "• " + it, 11)

    def numbered(self, items):
        for i, it in enumerate(items, 1):
            p = _bidi(self.d.add_paragraph(), 2, indent=0.4)
            add_text(p, f"{i}. " + it, 11)

    def table(self, header, rows, widths=None):
        t = self.d.add_table(rows=1, cols=len(header))
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.RIGHT
        tblPr = t._tbl.tblPr
        tblPr.append(OxmlElement("w:bidiVisual"))
        for i, h in enumerate(header):
            c = t.rows[0].cells[i]; c.text = ""
            _shade(c, "DCEFF0")
            add_text(_bidi(c.paragraphs[0], 0), str(h), 10, True)
        for r in rows:
            cells = t.add_row().cells
            for i, v in enumerate(r):
                cells[i].text = ""
                add_text(_bidi(cells[i].paragraphs[0], 0), str(v), 10)
        if widths:
            t.autofit = False  # fixed layout, so LibreOffice and Word both keep the column widths
            lay = OxmlElement("w:tblLayout"); lay.set(qn("w:type"), "fixed"); tblPr.append(lay)
            for i, w in enumerate(widths):
                t.columns[i].width = Cm(w)
            for row in t.rows:
                for i, w in enumerate(widths):
                    row.cells[i].width = Cm(w)
        self.d.add_paragraph()

    def box(self, text, fill="F3F6F6"):
        t = self.d.add_table(rows=1, cols=1)
        t._tbl.tblPr.append(OxmlElement("w:bidiVisual"))
        c = t.rows[0].cells[0]; c.text = ""; _shade(c, fill)
        lines = text.split("\n")
        add_text(_bidi(c.paragraphs[0], 2), lines[0], 11)
        for ln in lines[1:]:
            add_text(_bidi(c.add_paragraph(), 2), ln, 11)
        self.d.add_paragraph()

    def img(self, path, width_cm=17.0, caption=None):
        """A picture on its own centred line, with an optional gray caption under it."""
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        p = self.d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(4); p.paragraph_format.space_after = Pt(2)
        p.add_run().add_picture(str(path), width=Cm(width_cm))
        if caption:
            c = _bidi(self.d.add_paragraph(), 8)
            c.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_text(c, caption, 9, False, GRAY)

    def page_break(self):
        from docx.enum.text import WD_BREAK
        self.d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    def save(self, path):
        self.d.save(path)


def _shade(cell, hexfill):
    tcPr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd"); sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), hexfill)
    tcPr.append(sh)
