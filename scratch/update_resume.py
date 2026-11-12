import docx
from docx.shared import Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

docx_path = r"C:\Users\ASUS\Downloads\Ishaan_Gopalakrishnan_Resume_Updated.docx"
doc = docx.Document(docx_path)
cell1 = doc.tables[0].rows[0].cells[1]

# P03 is the L&T Header: "AI & Automation Intern — Larsen & Toubro (L&T)   |   Jul 2026 – Present"
# P04..P08 are the old 5 bullet points
# We want to replace P04..P08 with the two distinct projects

COLOR_NAVY = RGBColor(0x17, 0x3B, 0x5E)
COLOR_TEXT = RGBColor(0x22, 0x22, 0x22)
COLOR_MUTED = RGBColor(0x55, 0x55, 0x55)

# Project 1 data:
p1_title = "Project: Universal Construction Progress Monitoring System"
p1_bullets = [
    ("Built an end-to-end multi-stage vision pipeline integrating Grounding DINO for open-vocabulary detection, Google SigLIP 2 for zero-shot semantic verification (with margin-based reclassification), and SAM 2 for pixel-level instance segmentation.", None),
    ("Implemented spatial intelligence using convex-hull Active Workspace boundaries to eliminate off-site background noise, drone EXIF/GPS telemetry integration, and 100m-radius spatial sector clustering.", None),
    ("Designed configurable milestone sequencing and corridor chainage progress tracking; extended universal support across buildings, metro, road, shipbuilding, and automotive assembly (deployment-ready).", None)
]

# Project 2 data:
p2_title = "Project: Enterprise Network Anomaly Detection System"
p2_bullets = [
    ("Aided L&T's network anomaly detection team, implementing four real-time detection capabilities, each powered by a dedicated algorithmic architecture:", None),
    ("Built sub-millisecond rogue endpoint identification using an in-memory hash lookup table (dict), and a real-time network topology cycle and switching loop detector using a Disjoint Set Union (DSU) algorithm.", "Rogue Device & Loop Detection: "),
    ("Developed per-metric statistical distribution models with dynamic anomaly thresholds adapted via Exponentially Weighted Moving Averages (EWMA), alongside stateful device behavior and communication pattern tracking.", "Traffic Spike & Behavior Analytics: ")
]

# Remove paragraphs 5, 6, 7, 8 from the XML tree
for p in [cell1.paragraphs[8], cell1.paragraphs[7], cell1.paragraphs[6], cell1.paragraphs[5]]:
    p._element.getparent().remove(p._element)

# Now paragraph 4 is the only one remaining of the old block
# We will use paragraph 4 for the first item, and add subsequent paragraphs via addnext
def format_subheading(p, text):
    p.text = ""
    p.paragraph_format.space_before = Pt(3.5)
    p.paragraph_format.space_after = Pt(1.0)
    p.paragraph_format.line_spacing = 1.05
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(8.5)
    run.font.color.rgb = COLOR_NAVY

def format_bullet(p, text, bold_prefix=None):
    p.text = ""
    p.paragraph_format.space_before = Pt(0.5)
    p.paragraph_format.space_after = Pt(1.5)
    p.paragraph_format.line_spacing = 1.05
    
    # Bullet symbol
    r_bullet = p.add_run("\u25b8  ")
    r_bullet.bold = True
    r_bullet.font.size = Pt(8.0)
    r_bullet.font.color.rgb = COLOR_NAVY

    if bold_prefix:
        r_pre = p.add_run(bold_prefix)
        r_pre.bold = True
        r_pre.font.size = Pt(8.0)
        r_pre.font.color.rgb = COLOR_NAVY

    r_text = p.add_run(text)
    r_text.bold = False
    r_text.font.size = Pt(8.0)

curr_p = cell1.paragraphs[4]
format_subheading(curr_p, p1_title)

# Add Project 1 bullets
for text, prefix in p1_bullets:
    new_p_elem = OxmlElement("w:p")
    curr_p._element.addnext(new_p_elem)
    curr_p = docx.text.paragraph.Paragraph(new_p_elem, cell1)
    format_bullet(curr_p, text, prefix)

# Add Project 2 Subheading
new_p_elem = OxmlElement("w:p")
curr_p._element.addnext(new_p_elem)
curr_p = docx.text.paragraph.Paragraph(new_p_elem, cell1)
format_subheading(curr_p, p2_title)

# Add Project 2 bullets
for text, prefix in p2_bullets:
    new_p_elem = OxmlElement("w:p")
    curr_p._element.addnext(new_p_elem)
    curr_p = docx.text.paragraph.Paragraph(new_p_elem, cell1)
    format_bullet(curr_p, text, prefix)

doc.save(docx_path)
print("Successfully updated DOCX resume!")
