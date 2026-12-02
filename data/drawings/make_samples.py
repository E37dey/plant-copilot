"""Write the synthetic sample drawings read by the engbom screen (drawing -> BOM -> quote).

    .venv\\Scripts\\python data\\drawings\\make_samples.py

SYNTHETIC. Drawn by this script for a software demo, not for construction. No real plant, project,
client or supplier. Tags, sizes, ratings and materials were chosen to be plausible for the service.

What it writes (next to this file):
  chem_dosing_skid_rev_B.dxf   sodium bisulfite (SBS) dosing skid, duty/standby metering pumps, Rev B
  chem_dosing_skid_rev_A.dxf   the same skid one revision earlier (for the revision comparison)
  ro_rack_section_rev_0.dxf    one SWRO pressure-vessel rack section: 6 vessels, HP feed, concentrate, permeate

Planted mistakes, so the checks have something to find:
  dosing Rev B: PT-202 is used twice (the discharge transmitter of P-201A was copied from P-201B)
  RO rack:      V-305 (permeate header drain valve) has an empty SIZE
  RO rack:      PT-301 on the HP feed has SS316L wetted parts (the tender asks for DSS/SDSS on HP seawater)

Conventions this drawing follows (and src/plant_copilot/engbom.py reads):
  - units: $INSUNITS = 4 (mm). Piping lines are drawn to true length in plan/elevation; symbols are schematic.
  - pipes: LINE / LWPOLYLINE on a layer PIPE-<SERVICE>-DN<size>-<MATERIAL>-<rating>, rating PN.. or CL..
  - items: block references; the block name is the item type (VLV-BALL, INST-PT, EQ-PUMP-MD, FIT-TEE...),
    the attributes are TAG, SIZE, PN, MAT, SERVICE, DESC, DUTY, LOC
  - title block: block TITLEBLOCK (DWG_NO, REV, TITLE, SCALE, DATE, DRAWN, CHECKED, SHEET); revision rows: REVROW
"""

from __future__ import annotations

from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment as TA

HERE = Path(__file__).resolve().parent
ITEM_ATTRS = ("TAG", "SIZE", "PN", "MAT", "SERVICE", "DESC", "DUTY", "LOC")
SYNTH = "SYNTHETIC SAMPLE FOR A SOFTWARE DEMO - NOT FOR CONSTRUCTION"


# ---------------------------------------------------------------- blocks
def _attdefs(blk, visible: dict[str, tuple], height: float = 80):
    """Every item block carries the same attribute names. visible: tag -> (x, y, h, align)."""
    for i, tag in enumerate(ITEM_ATTRS):
        if tag in visible:
            x, y, h, al = visible[tag]
            a = blk.add_attdef(tag, (x, y), dxfattribs={"height": h})
            a.set_placement((x, y), align=al)
        else:
            a = blk.add_attdef(tag, (0, -60 - 20 * i), dxfattribs={"height": height * 0.5})
            a.is_invisible = True


def _bowtie(blk, w=300, h=180):
    blk.add_lwpolyline([(-w / 2, -h / 2), (-w / 2, h / 2), (w / 2, -h / 2), (w / 2, h / 2)], close=True)


def _spring(blk, y0, y1, amp=60, n=4):
    pts, step = [(0, y0)], (y1 - y0) / (n + 1)
    for k in range(n):
        pts.append(((-amp if k % 2 == 0 else amp), y0 + step * (k + 1)))
    pts.append((0, y1))
    blk.add_lwpolyline(pts)


def define_blocks(doc):
    top, low = (0, 170, 110, TA.BOTTOM_CENTER), (0, -230, 80, TA.TOP_CENTER)

    b = doc.blocks.new("VLV-BALL")
    _bowtie(b)
    b.add_circle((0, 0), 45)
    _attdefs(b, {"TAG": top, "SIZE": low})

    b = doc.blocks.new("VLV-BFLY")
    _bowtie(b)
    b.add_line((0, 0), (0, 140))
    b.add_circle((0, 0), 30)
    _attdefs(b, {"TAG": (0, 200, 110, TA.BOTTOM_CENTER), "SIZE": low})

    b = doc.blocks.new("VLV-CHECK")
    _bowtie(b)
    b.add_line((-120, 150), (120, 150))
    b.add_lwpolyline([(70, 185), (120, 150), (70, 115)])
    _attdefs(b, {"TAG": (0, 220, 110, TA.BOTTOM_CENTER), "SIZE": low})

    b = doc.blocks.new("VLV-BPV")  # back pressure valve: body and spring
    _bowtie(b)
    b.add_line((0, 0), (0, 90))
    _spring(b, 90, 260)
    _attdefs(b, {"TAG": (0, 300, 110, TA.BOTTOM_CENTER), "SIZE": low})

    for name in ("VLV-PRV", "VLV-PSV"):  # relief valve: inlet from below, outlet to the right, spring on top
        b = doc.blocks.new(name)
        b.add_lwpolyline([(-90, -300), (90, -300), (0, 0)], close=True)
        b.add_lwpolyline([(300, -90), (300, 90), (0, 0)], close=True)
        _spring(b, 0, 260)
        _attdefs(b, {"TAG": (120, 270, 110, TA.BOTTOM_LEFT), "SIZE": (120, 150, 80, TA.BOTTOM_LEFT)})

    b = doc.blocks.new("EQ-CALCOL")  # calibration column: origin at the bottom connection, graduated tube
    b.add_line((0, 0), (0, 100))
    b.add_lwpolyline([(-90, 100), (90, 100), (90, 1000), (-90, 1000)], close=True)
    for k in range(1, 8):
        b.add_line((-90, 100 + 110 * k), (-30 if k % 2 else 10, 100 + 110 * k))
    _attdefs(b, {"TAG": (-150, 600, 100, TA.MIDDLE_RIGHT), "SIZE": (-150, 440, 70, TA.MIDDLE_RIGHT)})

    b = doc.blocks.new("EQ-PD")  # pulsation dampener: origin at the bottom connection, round-ended body
    b.add_line((0, 0), (0, 100))
    b.add_lwpolyline([(-100, 200, 0), (-100, 300, -1), (100, 300, 0), (100, 200, -1)], format="xyb", close=True)
    _attdefs(b, {"TAG": (150, 250, 90, TA.MIDDLE_LEFT)})

    b = doc.blocks.new("STR-Y")  # Y-strainer
    b.add_line((-150, 0), (150, 0))
    b.add_line((-60, 0), (60, -150))
    b.add_line((20, -190), (100, -110))
    b.add_line((-150, -60), (-150, 60))
    b.add_line((150, -60), (150, 60))
    _attdefs(b, {"TAG": top, "SIZE": (0, -260, 70, TA.TOP_CENTER)})

    b = doc.blocks.new("SP-SAMPLE")  # sample valve, pointing up from the pipe
    b.add_line((0, 0), (0, 150))
    b.add_lwpolyline([(-40, 150), (40, 150), (-40, 270), (40, 270)], close=True)
    b.add_line((0, 270), (0, 330))
    _attdefs(b, {"TAG": (0, 360, 85, TA.BOTTOM_CENTER)})

    b = doc.blocks.new("INJ-QUILL")  # injection quill into the main line
    b.add_line((0, 0), (300, 0))
    b.add_lwpolyline([(220, 45), (300, 0), (220, -45)])
    b.add_line((320, -180), (320, 180))
    _attdefs(b, {"TAG": (150, 120, 90, TA.BOTTOM_CENTER), "SIZE": (150, -110, 70, TA.TOP_CENTER)})

    for name in ("INST-PT", "INST-PI", "INST-LT", "INST-LS", "INST-PDT", "INST-CIT"):
        b = doc.blocks.new(name)  # field instrument: connection line and bubble, tag in the bubble
        b.add_line((0, 0), (0, 300))
        b.add_circle((0, 500), 200)
        _attdefs(b, {"TAG": (0, 500, 80, TA.MIDDLE_CENTER)})

    b = doc.blocks.new("INST-FT")  # inline flow meter: body on the line, bubble above
    b.add_lwpolyline([(-150, -100), (150, -100), (150, 100), (-150, 100)], close=True)
    b.add_line((-150, -100), (150, 100))
    b.add_line((0, 100), (0, 300))
    b.add_circle((0, 500), 200)
    _attdefs(b, {"TAG": (0, 500, 80, TA.MIDDLE_CENTER)})

    b = doc.blocks.new("FIT-TEE")
    b.add_solid([(-45, -45), (45, -45), (-45, 45), (45, 45)])
    _attdefs(b, {})

    b = doc.blocks.new("FIT-ELBOW")
    b.add_circle((0, 0), 55)
    _attdefs(b, {})

    b = doc.blocks.new("EQ-TANK")  # origin: centre of the bottom; dished top
    b.add_lwpolyline([(-600, 0), (600, 0), (600, 1800, 0.25), (-600, 1800)], format="xyb", close=True)
    _attdefs(b, {"TAG": (0, 1000, 130, TA.MIDDLE_CENTER), "DESC": (0, 800, 75, TA.MIDDLE_CENTER),
                 "SIZE": (0, 640, 75, TA.MIDDLE_CENTER)})

    b = doc.blocks.new("EQ-PUMP-MD")  # diaphragm metering pump with motor
    b.add_circle((0, 0), 250)
    b.add_arc((330, 0), 220, 140, 220)
    b.add_lwpolyline([(-110, 250), (110, 250), (110, 430), (-110, 430)], close=True)
    t = b.add_text("M", dxfattribs={"height": 110})
    t.set_placement((0, 340), align=TA.MIDDLE_CENTER)
    _attdefs(b, {"TAG": (0, -300, 110, TA.TOP_CENTER), "DUTY": (0, -450, 80, TA.TOP_CENTER)})

    b = doc.blocks.new("EQ-RO-PV")  # origin at the left end; 7 elements of 8 in (about 1 m each), 7.8 m over the end caps
    b.add_lwpolyline([(150, 150, 1), (150, -150, 0), (7650, -150, 1), (7650, 150, 0)], format="xyb", close=True)
    for k in range(1, 7):
        b.add_line((150 + k * 7500 / 7, -150), (150 + k * 7500 / 7, 150))
    _attdefs(b, {"TAG": (3900, 0, 190, TA.MIDDLE_CENTER)})

    b = doc.blocks.new("TITLEBLOCK")  # origin bottom-left, 3600 x 1400 (180 x 70 at 1:20)
    b.add_lwpolyline([(0, 0), (3600, 0), (3600, 1400), (0, 1400)], close=True)
    for y in (200, 600, 1000):
        b.add_line((0, y), (3600, y))
    for x, y0, y1 in ((2300, 600, 1000), (2950, 600, 1000), (1250, 200, 600), (2400, 200, 600)):
        b.add_line((x, y0), (x, y1))
    for txt, x, y in (("DWG NO", 80, 930), ("REV", 2380, 930), ("SCALE", 3030, 930), ("DATE", 80, 530),
                      ("DRAWN", 1330, 530), ("CHECKED", 2480, 530)):
        b.add_text(txt, dxfattribs={"height": 55}).set_placement((x, y), align=TA.LEFT)
    b.add_text(SYNTH, dxfattribs={"height": 62}).set_placement((80, 70), align=TA.LEFT)
    for tag, x, y, h in (("TITLE", 80, 1150, 105), ("DWG_NO", 80, 700, 125), ("REV", 2380, 700, 125),
                         ("SCALE", 3030, 700, 110), ("DATE", 80, 300, 90), ("DRAWN", 1330, 300, 90),
                         ("CHECKED", 2480, 300, 90)):
        a = b.add_attdef(tag, (x, y), dxfattribs={"height": h})
        a.set_placement((x, y), align=TA.LEFT)
    a = b.add_attdef("SHEET", (0, 0), dxfattribs={"height": 40})
    a.is_invisible = True

    b = doc.blocks.new("REVROW")  # one row of the revision table, 3600 x 200
    b.add_lwpolyline([(0, 0), (3600, 0), (3600, 200), (0, 200)], close=True)
    b.add_line((400, 0), (400, 200))
    b.add_line((1300, 0), (1300, 200))
    for tag, x in (("REV", 80), ("DATE", 480), ("DESC", 1380)):
        a = b.add_attdef(tag, (x, 60), dxfattribs={"height": 70})
        a.set_placement((x, 60), align=TA.LEFT)


# ---------------------------------------------------------------- drawing helpers
class Sheet:
    def __init__(self, ox: float, oy: float, frame: tuple[float, float]):
        self.doc = ezdxf.new("R2010", setup=False)
        self.doc.header["$INSUNITS"] = 4  # millimetres
        self.doc.header["$MEASUREMENT"] = 1
        for name, color in (("FRAME", 8), ("TITLE", 8), ("ANNO", 7), ("SYMBOL", 7)):
            self.doc.layers.add(name, color=color)
        define_blocks(self.doc)
        self.msp = self.doc.modelspace()
        self.ox, self.oy = ox, oy
        w, h = frame
        self.msp.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": "FRAME"})
        self.msp.add_lwpolyline([(200, 200), (w - 200, 200), (w - 200, h - 200), (200, h - 200)], close=True,
                                dxfattribs={"layer": "FRAME"})
        self.frame = frame

    def p(self, x, y):
        return (x + self.ox, y + self.oy)

    def layer(self, name: str) -> str:
        if name not in self.doc.layers:
            color = {"HP": 1, "CONC": 30, "PERM": 5, "CHEM": 6, "LP": 4}.get(name.split("-")[1], 7)
            self.doc.layers.add(name, color=color)
        return name

    def pipe(self, layer: str, *pts):
        """A pipe run: two points make a LINE, more make an LWPOLYLINE."""
        lay = self.layer(layer)
        if len(pts) == 2:
            self.msp.add_line(self.p(*pts[0]), self.p(*pts[1]), dxfattribs={"layer": lay})
        else:
            self.msp.add_lwpolyline([self.p(*q) for q in pts], dxfattribs={"layer": lay})

    def item(self, block: str, at, attrs: dict, rotation: float = 0, scale: float = 1):
        ref = self.msp.add_blockref(block, self.p(*at), dxfattribs={"layer": "SYMBOL", "rotation": rotation,
                                                                    "xscale": scale, "yscale": scale})
        ref.add_auto_attribs(attrs)
        return ref

    def text(self, s: str, at, h: float = 70, rot: float = 0, align=TA.LEFT):
        self.msp.add_text(s, dxfattribs={"height": h, "rotation": rot, "layer": "ANNO"}).set_placement(self.p(*at), align=align)

    def title(self, attrs: dict, revs: list[tuple[str, str, str]]):
        w, _ = self.frame
        x0 = w - 200 - 3600
        ref = self.msp.add_blockref("TITLEBLOCK", (x0, 200), dxfattribs={"layer": "TITLE"})
        ref.add_auto_attribs(attrs)
        for k, (rev, date, desc) in enumerate(revs):
            r = self.msp.add_blockref("REVROW", (x0, 1600 + 200 * k), dxfattribs={"layer": "TITLE"})
            r.add_auto_attribs({"REV": rev, "DATE": date, "DESC": desc})
        hy = 1600 + 200 * len(revs)
        self.msp.add_lwpolyline([(x0, hy), (x0 + 3600, hy), (x0 + 3600, hy + 160), (x0, hy + 160)], close=True,
                                dxfattribs={"layer": "TITLE"})
        for txt, x in (("REV", 80), ("DATE", 480), ("DESCRIPTION", 1380)):
            self.msp.add_text(txt, dxfattribs={"height": 55, "layer": "TITLE"}).set_placement((x0 + x, hy + 50), align=TA.LEFT)

    def notes(self, lines: list[str]):
        _, h = self.frame
        for k, s in enumerate(lines):
            self.text(s, (400 - self.ox, h - 500 - 150 * k - self.oy), h=85)

    def save(self, name: str):
        self.doc.saveas(HERE / name)


def it(tag, size, pn, mat, service, desc="", **kw):
    d = {"TAG": tag, "SIZE": size, "PN": pn, "MAT": mat, "SERVICE": service, "DESC": desc}
    d.update({k.upper(): v for k, v in kw.items()})
    return d


# ---------------------------------------------------------------- SBS dosing skid
def dosing(rev: str) -> Sheet:
    """Plan of the skid, piping to true length. Suction DN40 from the tank, DN25 to each pump,
    DN15 discharge through a relief valve (PSV) and a back-pressure valve on each pump to a common injection line.
    Rev B adds a calibration column on the suction header, a flow meter and a pulsation dampener on the
    common discharge. Rev A is the simpler first issue."""
    s = Sheet(400, 1600, (11880, 8400))  # A2 at 1:20
    S40, S25, S15 = "PIPE-CHEM-DN40-PVCU-PN10", "PIPE-CHEM-DN25-PVCU-PN10", "PIPE-CHEM-DN15-PVCU-PN16"
    # tank and level instrument
    s.item("EQ-TANK", (1000, 2400), it("T-201", "2000 L", "ATM", "PE100", "CHEM", "SBS DAY TANK"))
    if rev == "A":
        s.item("INST-LS", (1000, 4350), it("LS-201", "DN50", "PN10", "PVDF", "CHEM", "LOW LEVEL SWITCH", LOC="T-201"))
    else:
        s.item("INST-LT", (1000, 4350), it("LT-201", "DN50", "PN10", "PVDF", "CHEM", "ULTRASONIC LEVEL", LOC="T-201"))
    # suction header DN40: 400 + 400 + 500 = 1300 mm
    s.pipe(S40, (1600, 2700), (2000, 2700))
    s.item("VLV-BALL", (2150, 2700), it("V-201", "DN40", "PN10", "PVC-U", "CHEM", "TANK OUTLET ISOLATION"))
    s.pipe(S40, (2300, 2700), (2700, 2700))
    s.item("STR-Y", (2850, 2700), it("S-201", "DN40", "PN10", "PVC-U", "CHEM", "Y-STRAINER 0.5 MM"))
    s.pipe(S40, (3000, 2700), (3500, 2700))
    s.item("FIT-TEE", (3500, 2700), it("", "DN40x25", "PN10", "PVC-U", "CHEM", "REDUCING TEE"))
    s.text("DN40 PVC-U PN10", (2320, 2545), h=70)
    if rev == "B":  # calibration column on the suction header: DN25 400 + 200 = 600 mm, isolation valve between
        s.item("FIT-TEE", (3200, 2700), it("", "DN40x25", "PN10", "PVC-U", "CHEM", "REDUCING TEE"))
        s.pipe(S25, (3200, 2700), (3200, 3100))
        s.item("VLV-BALL", (3200, 3250), it("V-209", "DN25", "PN10", "PVC-U", "CHEM", "CALIBRATION COLUMN ISOLATION"),
               rotation=90)
        s.pipe(S25, (3200, 3400), (3200, 3600))
        s.item("EQ-CALCOL", (3200, 3600), it("CC-201", "DN25", "PN10", "PVC-U", "CHEM", "CALIBRATION COLUMN 1000 ML"))
    # two pumps, duty and standby
    tags_pt = {"A": "PT-201", "B": "PT-202"} if rev == "A" else {"A": "PT-202", "B": "PT-202"}  # Rev B: copy error
    for side, y, vtag, prv, bpv, duty in (("A", 3700, "V-202", "PSV-204", "V-206", "DUTY"),
                                          ("B", 1700, "V-203", "PSV-205", "V-207", "STANDBY")):
        pump = "P-201" + side
        # suction DN25: riser from the tee (polyline, 1000 + 150) and 350 to the pump = 1500 mm per pump
        s.pipe(S25, (3500, 2700), (3500, y), (3650, y))
        s.item("FIT-ELBOW", (3500, y), it("", "DN25", "PN10", "PVC-U", "CHEM", "ELBOW 90"))
        s.item("VLV-BALL", (3800, y), it(vtag, "DN25", "PN10", "PVC-U", "CHEM", f"{pump} SUCTION ISOLATION"))
        s.pipe(S25, (3950, y), (4300, y))
        s.item("EQ-PUMP-MD", (4550, y), it(pump, "20 l/h", "PN10", "PVDF", "CHEM", "DIAPHRAGM METERING PUMP 0-20 L/H 10 BAR",
                                           DUTY=duty))
        # discharge DN15: 500 + relief branch 300 + relief outlet 300 + 200 + 500 + 1000 = 2800 mm per pump
        s.pipe(S15, (4800, y), (5300, y))
        s.item("INST-PT", (4950, y), it(tags_pt[side], "DN15", "PN16", "PVDF", "CHEM", "DISCHARGE PRESSURE",
                                        LOC=f"{pump} DISCH"))
        s.pipe(S15, (5300, y), (5300, y + 300))
        s.item("VLV-PSV", (5300, y + 600), it(prv, "DN15", "PN16", "PVC-U", "CHEM", "PRESSURE RELIEF VALVE SET 8 BAR"))
        s.pipe(S15, (5600, y + 600), (5900, y + 600))
        s.text("TO T-201", (5950, y + 570), h=60)
        s.pipe(S15, (5300, y), (5500, y))
        s.item("VLV-BPV", (5650, y), it(bpv, "DN15", "PN16", "PVC-U", "CHEM", "BACK PRESSURE VALVE SET 3 BAR"))
        s.pipe(S15, (5800, y), (6300, y), (6300, 2700))
    s.text("DN25 PVC-U PN10", (3410, 2830), h=70, rot=90)
    s.text("DN15 PVC-U PN16", (6400, 2830), h=70, rot=90)
    # common discharge to the injection point
    dx = 0
    if rev == "A":
        s.pipe(S15, (6300, 2700), (7100, 2700))  # 800 mm
    else:  # 300 + 600 mm around the new flow meter, pulsation dampener on a 200 mm riser
        dx = 400
        s.pipe(S15, (6300, 2700), (6600, 2700))
        s.item("INST-FT", (6750, 2700), it("FT-201", "DN15", "PN16", "PVC-U", "CHEM", "DOSING FLOW", LOC="COMMON DISCH"))
        s.pipe(S15, (6900, 2700), (7500, 2700))
        s.item("FIT-TEE", (7200, 2700), it("", "DN15", "PN16", "PVC-U", "CHEM", "EQUAL TEE"))
        s.pipe(S15, (7200, 2700), (7200, 2900))
        s.item("EQ-PD", (7200, 2900), it("PD-201", "DN15", "PN16", "PVDF", "CHEM", "PULSATION DAMPENER 0.35 L",
                                         LOC="COMMON DISCH"))
    s.item("VLV-BALL", (7250 + dx, 2700), it("V-208", "DN15", "PN16", "PVC-U", "CHEM", "INJECTION ISOLATION"))
    s.pipe(S15, (7400 + dx, 2700), (7700 + dx, 2700))
    s.item("INJ-QUILL", (7700 + dx, 2700), it("INJ-201", "DN15", "PN16", "PVC-U", "CHEM", "INJECTION QUILL"))
    s.text("TO SEAWATER FEED LINE", (8100 + dx, 2660), h=60)
    s.text("UPSTREAM OF CARTRIDGE FILTERS", (8100 + dx, 2540), h=50)
    revs = [("A", "2026-10-12", "ISSUED FOR REVIEW")]
    if rev == "B":
        revs.append(("B", "2026-11-20", "FT-201, CC-201, PD-201 ADDED; LT-201 REPLACES LS-201"))
    s.title({"TITLE": "SBS DOSING SKID - PIPING SCHEMATIC", "DWG_NO": "PC-DS-201", "REV": rev, "SCALE": "1:20",
             "DATE": revs[-1][1], "DRAWN": "DES-01", "CHECKED": "CHK-02", "SHEET": "1/1"}, revs)
    s.notes(["NOTES:", "1. " + SYNTH + ".",
             "2. PIPING DRAWN TO TRUE LENGTH IN PLAN, SCALE 1:20. RISERS AND SYMBOL LENGTHS NOT INCLUDED.",
             "3. ALL DIMENSIONS IN MM. CHEMICAL: SODIUM BISULFITE 30%."])
    return s


# ---------------------------------------------------------------- RO pressure-vessel rack section
def ro_rack() -> Sheet:
    """Side elevation of one rack: 6 vessels stacked, HP feed header at the left end,
    concentrate and permeate headers at the right end."""
    s = Sheet(400, 1400, (16820, 11880))  # A1 at 1:20
    HP150, HP50 = "PIPE-HP-DN150-SDSS-CL600", "PIPE-HP-DN50-SDSS-CL600"
    C100, C50 = "PIPE-CONC-DN100-SDSS-CL600", "PIPE-CONC-DN50-SDSS-CL600"
    P80, P40 = "PIPE-PERM-DN80-PVCU-PN10", "PIPE-PERM-DN40-PVCU-PN10"
    tiers = [2500 + 700 * k for k in range(6)]
    # HP feed: 400 + 500 + 4500 = 5400 mm DN150, branches 6 x 1000 mm DN50
    s.text("FROM HP PUMP", (100, 1280), h=90)
    s.pipe(HP150, (700, 1500), (1100, 1500))
    s.item("SP-SAMPLE", (900, 1500), it("SP-307", "DN10", "CL600", "SDSS", "HP", "FEED SAMPLE NEEDLE VALVE"))
    s.item("VLV-BALL", (1300, 1500), it("V-301", "DN150", "CL600", "SDSS", "HP", "HP FEED ISOLATION"), scale=4 / 3)
    s.pipe(HP150, (1500, 1500), (2000, 1500), (2000, 6000))
    s.item("INST-PT", (1750, 1500), it("PT-301", "DN15", "CL600", "SS316L", "HP", "FEED PRESSURE", LOC="FEED HEADER"))
    s.item("FIT-ELBOW", (2000, 1500), it("", "DN150", "CL600", "SDSS", "HP", "ELBOW 90"))
    s.item("INST-PDT", (2000, 6000), it("PDT-301", "DN15", "CL600", "SDSS", "HP", "FEED TO CONCENTRATE DP",
                                        LOC="FEED/CONC HEADERS"))
    s.text("DN150 SDSS SCH40S CL600 HP FEED", (1860, 2650), h=90, rot=90)
    # concentrate: header 4420 + 500 + 1000 = 5920 mm DN100, branches 6 x 600 mm DN50
    s.pipe(C100, (11400, tiers[-1] - 80), (11400, 1500), (11900, 1500))
    s.item("FIT-ELBOW", (11400, 1500), it("", "DN100", "CL600", "SDSS", "CONC", "ELBOW 90"))
    s.item("VLV-BALL", (12100, 1500), it("V-302", "DN100", "CL600", "SDSS", "CONC", "CONCENTRATE ISOLATION"), scale=4 / 3)
    s.pipe(C100, (12300, 1500), (13300, 1500))
    s.item("INST-PT", (12750, 1500), it("PT-302", "DN15", "CL600", "SDSS", "CONC", "CONCENTRATE PRESSURE",
                                        LOC="CONCENTRATE HEADER"))
    s.item("SP-SAMPLE", (13050, 1500), it("SP-308", "DN10", "CL600", "SDSS", "CONC", "CONCENTRATE SAMPLE NEEDLE VALVE"))
    s.text("TO ERD", (13400, 1460), h=90)
    s.text("DN100 SDSS SCH40S CL600 CONCENTRATE", (11320, 1950), h=80, rot=90)
    # permeate: header 4420 + 500 + 300 + 400 + 800 = 6420 mm DN80, branches 6 x 1400 mm DN40
    s.pipe(P80, (12200, tiers[0] + 80), (12200, 7000), (12700, 7000))
    s.item("FIT-ELBOW", (12200, 7000), it("", "DN80", "PN10", "PVC-U", "PERM", "ELBOW 90"))
    s.item("VLV-BFLY", (12900, 7000), it("V-303", "DN80", "PN10", "PVC-U", "PERM", "PERMEATE ISOLATION"), scale=4 / 3)
    s.pipe(P80, (13100, 7000), (13400, 7000))
    s.item("VLV-CHECK", (13600, 7000), it("V-304", "DN80", "PN10", "PVC-U", "PERM", "PERMEATE CHECK VALVE"), scale=4 / 3)
    s.pipe(P80, (13800, 7000), (14200, 7000))
    s.item("INST-PT", (14000, 7000), it("PT-303", "DN15", "PN16", "SS316L", "PERM", "PERMEATE PRESSURE",
                                        LOC="PERMEATE HEADER"))
    s.item("INST-FT", (14350, 7000), it("FT-301", "DN80", "PN16", "SS316L", "PERM", "PERMEATE FLOW, MAGNETIC",
                                        LOC="PERMEATE HEADER"))
    s.pipe(P80, (14500, 7000), (15300, 7000))
    s.item("INST-CIT", (14900, 7000), it("CIT-301", "DN15", "PN10", "SS316L", "PERM", "PERMEATE CONDUCTIVITY",
                                         LOC="PERMEATE HEADER"))
    s.text("TO PERMEATE TANK", (15350, 6960), h=90)
    s.item("VLV-BALL", (12200, 2430), it("V-305", "", "PN10", "PVC-U", "PERM", "PERMEATE HEADER DRAIN"), rotation=90)
    s.text("DRAIN", (12200, 2120), h=60, align=TA.TOP_CENTER)
    s.text("DN80 PVC-U PN10 PERMEATE", (12290, 3300), h=80, rot=90)
    for k, y in enumerate(tiers):
        n = 301 + k
        s.item("EQ-RO-PV", (3000, y), it(f"PV-{n}", "8in", "1200 psi", "FRP", "HP", "8IN PRESSURE VESSEL, 7 ELEMENTS"))
        s.pipe(HP50, (2000, y), (3000, y))
        s.item("FIT-TEE", (2000, y), it("", "DN150x50", "CL600", "SDSS", "HP", "REDUCING TEE"))
        s.pipe(C50, (10800, y - 80), (11400, y - 80))
        s.item("FIT-TEE", (11400, y - 80), it("", "DN100x50", "CL600", "SDSS", "CONC", "REDUCING TEE"))
        s.pipe(P40, (10800, y + 80), (12200, y + 80))
        s.item("FIT-TEE", (12200, y + 80), it("", "DN80x40", "PN10", "PVC-U", "PERM", "REDUCING TEE"))
        s.item("SP-SAMPLE", (11800, y + 80), it(f"SP-{n}", "DN10", "PN16", "SS316L", "PERM",
                                                f"PV-{n} PERMEATE SAMPLE VALVE"))
    s.text("6 x DN50 SDSS SCH40S CL600 HP", (2150, tiers[-1] + 110), h=80)
    s.text("6 x DN50 SDSS CL600 CONC", (10850, tiers[0] - 270), h=75)
    s.text("6 x DN40 PVC-U PN10 PERMEATE", (10850, tiers[-1] + 200), h=75)
    s.title({"TITLE": "SWRO RACK SECTION - 6 PRESSURE VESSELS", "DWG_NO": "PC-RO-301", "REV": "0", "SCALE": "1:20",
             "DATE": "2026-11-25", "DRAWN": "DES-01", "CHECKED": "CHK-02", "SHEET": "1/1"},
            [("0", "2026-11-25", "ISSUED FOR TENDER")])
    s.notes(["NOTES:", "1. " + SYNTH + ".",
             "2. SIDE ELEVATION. PIPING DRAWN TO TRUE LENGTH, SCALE 1:20. SYMBOL LENGTHS NOT INCLUDED.",
             "3. ALL DIMENSIONS IN MM. HP = HIGH PRESSURE SEAWATER, ABOUT 70 BAR.",
             "4. HP AND CONCENTRATE: SUPER DUPLEX S32750 PIPE SCH 40S, LINE CLASS CL600 (ASME B16.5 FLANGES)."])
    return s


def main():
    dosing("A").save("chem_dosing_skid_rev_A.dxf")
    dosing("B").save("chem_dosing_skid_rev_B.dxf")
    ro_rack().save("ro_rack_section_rev_0.dxf")
    print("written:", ", ".join(p.name for p in sorted(HERE.glob("*.dxf"))))


if __name__ == "__main__":
    main()
