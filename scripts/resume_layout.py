"""Shared resume layout: one ATS-friendly design rendered to PDF (reportlab) and DOCX (python-docx).

Used by tailor_resume.py (per-application resumes), the Field Desk app, and the
portfolio's role-family profiles, so every resume looks the same.

ATS rules this follows: single column, standard section names, real text (no
images or text boxes), no tables, dates on the same line as the title, plain
bullets, URLs written out as visible text.

Spec keys (all optional): summary, headline, skill_groups, work_highlights,
projects, show_publications, all_public_projects.

Work entries in resume.json that share a "group" value and sit next to each
other render as one entry (e.g. two FPL contract roles shown as "Geospatial
Data Scientist"), with the real titles and dates kept on a line underneath.
"""

import io
import re
from datetime import date

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable, HRFlowable, Paragraph, SimpleDocTemplate, Spacer

INK = colors.HexColor("#16181d")
SOFT = colors.HexColor("#4a4f59")
ACCENT = colors.HexColor("#0f4c5c")
RULE = colors.HexColor("#b9c4c9")
ACCENT_HEX = "#0f4c5c"

MARGIN = 0.55 * inch
PAGE_W = LETTER[0] - 2 * MARGIN

S = {
    "name": ParagraphStyle("name", fontName="Helvetica-Bold", fontSize=20, leading=23, textColor=INK, spaceAfter=1),
    "headline": ParagraphStyle("headline", fontName="Helvetica", fontSize=10.5, leading=13.5, textColor=ACCENT, spaceAfter=3),
    "contact": ParagraphStyle("contact", fontName="Helvetica", fontSize=8.8, leading=11.5, textColor=SOFT, spaceAfter=2),
    "section": ParagraphStyle("section", fontName="Helvetica-Bold", fontSize=9.5, leading=11, textColor=ACCENT, spaceBefore=9, spaceAfter=1),
    "body": ParagraphStyle("body", fontName="Helvetica", fontSize=9.6, leading=12.8, textColor=INK),
    "skill": ParagraphStyle("skill", fontName="Helvetica", fontSize=9.1, leading=11.9, textColor=INK, spaceAfter=1.5),
    "roles": ParagraphStyle("roles", fontName="Helvetica-Oblique", fontSize=8.8, leading=11.2, textColor=SOFT, spaceAfter=2),
    "bullet": ParagraphStyle("bullet", fontName="Helvetica", fontSize=9.3, leading=12.2, textColor=INK, leftIndent=11, bulletIndent=1.5, spaceAfter=1.6),
    "small": ParagraphStyle("small", fontName="Helvetica", fontSize=8.9, leading=11.6, textColor=INK, spaceAfter=2),
    "project": ParagraphStyle("project", fontName="Helvetica", fontSize=8.9, leading=11.6, textColor=INK, leftIndent=11, bulletIndent=1.5, spaceAfter=2.2),
}


# ---------------------------------------------------------------- content model

def fmt_date(ym):
    if not ym:
        return "Present"
    ym = str(ym)
    if len(ym) == 4:
        return ym
    y, m = ym.split("-")[:2]
    return date(int(y), int(m), 1).strftime("%b %Y")


def _clean(t):
    # resume.json is mostly plain text; normalise stray entities for both outputs.
    return (t or "").replace("&amp;", "&")


def _display_company(company):
    return re.sub(r"\s*-\s*Contract$", " (Contract)", company)


def experience_blocks(data, spec):
    """Collapse resume.json work entries into display blocks honoring the spec's selection."""
    wf = spec.get("work_highlights")
    rows = []
    for i, job in enumerate(data["work"]):
        idx = wf.get(str(i)) if wf else None
        hs = job["highlights"] if idx is None else [job["highlights"][j] for j in idx if 0 <= j < len(job["highlights"])]
        rows.append((job, hs))
    blocks = []
    for job, hs in rows:
        g = job.get("group")
        if g and blocks and blocks[-1].get("group") == g:
            b = blocks[-1]
            b["roles"].append((job["title"], job["startDate"], job["endDate"]))
            b["bullets"].extend(hs)
            b["start"] = min(b["start"], job["startDate"])
            continue
        blocks.append({
            "group": g,
            "title": g or job["title"],
            "company": _display_company(job["company"]),
            "location": job.get("location", ""),
            "start": job["startDate"],
            "end": job["endDate"],
            "roles": [(job["title"], job["startDate"], job["endDate"])],
            "bullets": list(hs),
        })
    for b in blocks:
        if len(b["roles"]) > 1:
            locs = {j.get("location") for j, _ in rows if j.get("group") == b["group"]}
            states = {"FL": "Florida", "TX": "Texas", "GA": "Georgia", "CA": "California", "NY": "New York"}
            if len(locs) == 1:
                b["location"] = next(iter(locs))
            else:
                st = {(l or "").split(",")[-1].strip() for l in locs}
                b["location"] = states.get(next(iter(st)), next(iter(st))) if len(st) == 1 else ""
    return blocks


def contact_parts(basics):
    prof = {p["network"]: p["url"] for p in basics.get("profiles", [])}
    short = lambda u: u.replace("https://www.", "").replace("https://", "").rstrip("/")
    parts = [(basics.get("location"), None)]
    if basics.get("phone"):
        parts.append((basics["phone"], None))
    parts.append((basics["email"], "mailto:" + basics["email"]))
    for key in ("LinkedIn", "GitHub"):
        if key in prof:
            parts.append((short(prof[key]), prof[key]))
    if basics.get("website"):
        parts.append((short(basics["website"]), basics["website"]))
    return [p for p in parts if p[0]]


def cert_lines(data):
    certs = [_clean(c) for c in data.get("certifications", [])]
    groups = [f"{g['label'].replace(' Certifications', '')} ({g['count']}): {_clean(g['summary']).rstrip('.')}" for g in data.get("certification_groups", [])]
    return certs, groups


def project_list(spec, data, catalog):
    if spec.get("all_public_projects"):
        return [p for p in catalog.values() if p.get("visibility", "public") == "public"]
    names = spec.get("projects", data.get("selected_projects", []))
    return [catalog[n] for n in names if n in catalog]


def project_links(p):
    out = []
    if p.get("live_url"):
        out.append(("Demo", p["live_url"]))
    if p.get("docs_url"):
        out.append(("Docs", p["docs_url"]))
    if p.get("repo"):
        out.append(("Code", f"https://github.com/{p['repo']}"))
    return out


# ---------------------------------------------------------------- PDF

class TitleLine(Flowable):
    """Bold title + regular company on the left, dates flush right, all on one text line."""

    def __init__(self, title, company, dates, size=10):
        super().__init__()
        self.title, self.company, self.dates, self.size = title, company, dates, size

    def wrap(self, aw, ah):
        self.aw = aw
        self.left_w = stringWidth(self.title + "  ", "Helvetica-Bold", self.size)
        self.comp_w = stringWidth(self.company, "Helvetica", self.size)
        self.date_w = stringWidth(self.dates, "Helvetica", self.size - 0.6)
        self.two = self.left_w + self.comp_w + self.date_w + 12 > aw
        self.h = (self.size + 3.5) * (2 if self.two else 1)
        return aw, self.h

    def draw(self):
        c = self.canv
        y = self.h - self.size
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", self.size)
        c.drawString(0, y, self.title)
        c.setFont("Helvetica", self.size - 0.6)
        c.setFillColor(SOFT)
        c.drawRightString(self.aw, y, self.dates)
        c.setFillColor(INK)
        c.setFont("Helvetica", self.size)
        if self.two:
            c.drawString(0, y - self.size - 3.5, self.company)
        else:
            c.drawString(self.left_w, y, self.company)


def _section(story, title):
    story.append(Paragraph(title.upper().replace(" ", "&nbsp;"), S["section"]))
    story.append(HRFlowable(width="100%", thickness=0.6, color=RULE, spaceBefore=1, spaceAfter=4))


def _esc(t):
    return _clean(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_story(data, spec, catalog):
    b = data["basics"]
    story = [Paragraph(_esc(b["name"]), S["name"])]
    headline = spec.get("headline") or b.get("label")
    if headline:
        story.append(Paragraph(_esc(headline), S["headline"]))
    bits = []
    for text, url in contact_parts(b):
        bits.append(f'<link href="{url}" color="{ACCENT_HEX}">{_esc(text)}</link>' if url else _esc(text))
    story.append(Paragraph("&nbsp;&nbsp;|&nbsp;&nbsp;".join(bits), S["contact"]))

    _section(story, "Summary")
    story.append(Paragraph(_esc(spec.get("summary") or data.get("summary", "")), S["body"]))

    _section(story, "Skills")
    for g in spec.get("skill_groups") or list(data["skills"]):
        items = data["skills"].get(g)
        if items:
            story.append(Paragraph(f"<b>{_esc(g)}:</b> {_esc(', '.join(items))}", S["skill"]))

    _section(story, "Experience")
    for k, blk in enumerate(experience_blocks(data, spec)):
        if k:
            story.append(Spacer(1, 5))
        comp = blk["company"] + (f", {blk['location']}" if blk["location"] else "")
        story.append(TitleLine(blk["title"], comp, f"{fmt_date(blk['start'])} – {fmt_date(blk['end'])}"))
        if len(blk["roles"]) > 1:
            roles = "  |  ".join(f"{_esc(t)}, {fmt_date(s)} – {fmt_date(e)}" for t, s, e in blk["roles"])
            story.append(Paragraph(roles, S["roles"]))
        else:
            story.append(Spacer(1, 2))
        for h in blk["bullets"]:
            story.append(Paragraph(_esc(h), S["bullet"], bulletText="•"))

    projects = project_list(spec, data, catalog)
    if projects:
        _section(story, "Projects")
        for p in projects:
            links = " ".join(f'<link href="{u}" color="{ACCENT_HEX}">[{n}]</link>' for n, u in project_links(p))
            stack = ", ".join(p.get("stack", []))
            line = f"<b>{_esc(p['name'])}:</b> {_esc(p.get('description', ''))}"
            if stack:
                line += f" <font color='#4a4f59'>({_esc(stack)})</font>"
            if links:
                line += " " + links
            story.append(Paragraph(line, S["project"], bulletText="•"))

    _section(story, "Education")
    for ed in data.get("education", []):
        story.append(Paragraph(f"<b>{_esc(ed['studyType'])}</b>, {_esc(ed['institution'])}, {ed['startDate']}–{ed['endDate']}", S["small"]))

    certs, groups = cert_lines(data)
    if certs or groups:
        _section(story, "Certifications and Training")
        if certs:
            story.append(Paragraph(_esc("  ·  ".join(certs)), S["small"]))
        if groups:
            story.append(Paragraph(_esc("  ·  ".join(groups)), S["small"]))

    if data.get("publications") and spec.get("show_publications", True):
        _section(story, "Publications")
        for pub in data["publications"]:
            story.append(Paragraph(f"{_esc(pub['authors'])} <i>{_esc(pub['name'])}</i>. {_esc(pub['venue'])}.", S["small"]))
    return story


def render_pdf(data, spec, catalog, out=None):
    buf = out or io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=LETTER, topMargin=0.5 * inch, bottomMargin=0.5 * inch,
        leftMargin=MARGIN, rightMargin=MARGIN,
        title=f"{data['basics']['name']} Resume", author=data["basics"]["name"],
    )
    doc.build(build_story(data, spec, catalog))
    return buf.getvalue() if out is None else None


# ---------------------------------------------------------------- DOCX

def render_docx(data, spec, catalog):
    from docx import Document
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    acc = RGBColor(0x0F, 0x4C, 0x5C)
    soft = RGBColor(0x4A, 0x4F, 0x59)
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = Inches(0.6)
    sec.top_margin = sec.bottom_margin = Inches(0.5)
    width = sec.page_width - sec.left_margin - sec.right_margin
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(10)
    st.paragraph_format.space_after = Pt(0)
    st.paragraph_format.line_spacing = 1.05

    def para(text="", size=None, bold=False, italic=False, color=None, after=0, before=0):
        p = doc.add_paragraph()
        p.paragraph_format.space_after, p.paragraph_format.space_before = Pt(after), Pt(before)
        if text:
            r = p.add_run(text)
            r.bold, r.italic = bold, italic
            if size:
                r.font.size = Pt(size)
            if color is not None:
                r.font.color.rgb = color
        return p

    def rule(p):
        pPr = p._p.get_or_add_pPr()
        bdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        for k, v in (("w:val", "single"), ("w:sz", "4"), ("w:space", "1"), ("w:color", "B9C4C9")):
            bottom.set(qn(k), v)
        bdr.append(bottom)
        pPr.append(bdr)

    def section(title):
        p = para(title.upper(), size=10, bold=True, color=acc, before=8, after=3)
        rule(p)

    def bullet(text, size=10):
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.space_after = Pt(1.5)
        r = p.add_run(text)
        r.font.size = Pt(size)
        return p

    b = data["basics"]
    para(b["name"], size=20, bold=True)
    headline = spec.get("headline") or b.get("label")
    if headline:
        para(headline, size=11, color=acc, after=1)
    para("  |  ".join(t for t, _ in contact_parts(b)), size=9, color=soft, after=2)

    section("Summary")
    para(_clean(spec.get("summary") or data.get("summary", "")))

    section("Skills")
    for g in spec.get("skill_groups") or list(data["skills"]):
        items = data["skills"].get(g)
        if items:
            p = para(after=1)
            r = p.add_run(f"{g}: ")
            r.bold = True
            p.add_run(", ".join(items))

    section("Experience")
    for k, blk in enumerate(experience_blocks(data, spec)):
        p = para(before=5 if k else 0)
        p.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
        r = p.add_run(blk["title"])
        r.bold = True
        p.add_run(f"  {blk['company']}" + (f", {blk['location']}" if blk["location"] else ""))
        d = p.add_run(f"\t{fmt_date(blk['start'])} – {fmt_date(blk['end'])}")
        d.font.color.rgb = soft
        if len(blk["roles"]) > 1:
            para("  |  ".join(f"{t}, {fmt_date(s)} – {fmt_date(e)}" for t, s, e in blk["roles"]), size=9, italic=True, color=soft, after=1)
        for h in blk["bullets"]:
            bullet(_clean(h))

    projects = project_list(spec, data, catalog)
    if projects:
        section("Projects")
        for pr in projects:
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_after = Pt(1.5)
            r = p.add_run(pr["name"] + ": ")
            r.bold = True
            p.add_run(_clean(pr.get("description", "")))
            if pr.get("stack"):
                s = p.add_run(f" ({', '.join(pr['stack'])})")
                s.font.color.rgb = soft
            links = project_links(pr)
            if links:
                p.add_run(" " + " ".join(u.replace("https://", "") for _, u in links)).font.color.rgb = acc
            for run in p.runs:
                run.font.size = Pt(9.5)

    section("Education")
    for ed in data.get("education", []):
        p = para(after=1)
        r = p.add_run(_clean(ed["studyType"]))
        r.bold = True
        p.add_run(f", {ed['institution']}, {ed['startDate']}–{ed['endDate']}")

    certs, groups = cert_lines(data)
    if certs or groups:
        section("Certifications and Training")
        if certs:
            para("  ·  ".join(certs), size=9.5, after=1)
        if groups:
            para("  ·  ".join(groups), size=9.5)

    if data.get("publications") and spec.get("show_publications", True):
        section("Publications")
        for pub in data["publications"]:
            p = para(after=1)
            p.add_run(f"{pub['authors']} ").font.size = Pt(9.5)
            t = p.add_run(_clean(pub["name"]))
            t.italic, t.font.size = True, Pt(9.5)
            p.add_run(f". {pub['venue']}.").font.size = Pt(9.5)

    buf = io.BytesIO()
    doc.core_properties.title = f"{b['name']} Resume"
    doc.core_properties.author = b["name"]
    doc.save(buf)
    return buf.getvalue()
