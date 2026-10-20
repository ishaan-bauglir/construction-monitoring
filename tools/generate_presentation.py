import sys
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.enum.shapes import MSO_SHAPE

def create_deck(output_path: Path):
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    # Color Palette: Modern Dark Tech / Engineering
    BG_DARK = RGBColor(15, 23, 42)       # Slate 900
    CARD_BG = RGBColor(30, 41, 59)       # Slate 800
    CARD_BORDER = RGBColor(51, 65, 85)   # Slate 700
    TEXT_WHITE = RGBColor(248, 250, 252) # Slate 50
    TEXT_MUTED = RGBColor(148, 163, 184) # Slate 400
    ACCENT_CYAN = RGBColor(56, 189, 248) # Sky 400
    ACCENT_GREEN = RGBColor(34, 197, 94) # Green 500
    ACCENT_AMBER = RGBColor(245, 158, 11)# Amber 500
    ACCENT_PURPLE = RGBColor(168, 85, 247) # Purple 500

    def set_slide_background(slide):
        bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height)
        bg.fill.solid()
        bg.fill.fore_color.rgb = BG_DARK
        bg.line.fill.background()
        return bg

    def add_card(slide, left, top, width, height, title="", border_color=CARD_BORDER):
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
        card.fill.solid()
        card.fill.fore_color.rgb = CARD_BG
        card.line.color.rgb = border_color
        card.line.width = Pt(1.5)
        if title:
            tb = slide.shapes.add_textbox(left + Inches(0.2), top + Inches(0.2), width - Inches(0.4), Inches(0.4))
            tf = tb.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = title
            p.font.size = Pt(14)
            p.font.bold = True
            p.font.color.rgb = ACCENT_CYAN
        return card

    # =========================================================================
    # SLIDE 1: Title & Executive Architecture
    # =========================================================================
    s1 = prs.slides.add_slide(blank_layout)
    set_slide_background(s1)

    # Header
    tb1 = s1.shapes.add_textbox(Inches(0.8), Inches(0.6), Inches(11.7), Inches(1.2))
    tf1 = tb1.text_frame
    tf1.word_wrap = True
    p1 = tf1.paragraphs[0]
    p1.text = "Infrastructure Progress Intelligence"
    p1.font.size = Pt(28)
    p1.font.bold = True
    p1.font.color.rgb = TEXT_WHITE
    p2 = tf1.add_paragraph()
    p2.text = "Automated Civil & Metro Viaduct Construction Monitoring via Computer Vision & Drone Telemetry"
    p2.font.size = Pt(14)
    p2.font.color.rgb = ACCENT_CYAN

    # 3 Architecture Pillars
    col_w = Inches(3.64)
    gap = Inches(0.39)
    top_pos = Inches(2.2)
    h_pos = Inches(4.5)

    # Col 1: Multi-Pass Perception
    add_card(s1, Inches(0.8), top_pos, col_w, h_pos, "1. Per-Class Perception")
    tb = s1.shapes.add_textbox(Inches(1.0), top_pos + Inches(0.7), col_w - Inches(0.4), h_pos - Inches(0.9))
    tf = tb.text_frame
    tf.word_wrap = True
    bullets1 = [
        ("Grounding DINO + SAM 2", "Zero-shot open-vocabulary detection coupled with prompt-guided instance segmentation."),
        ("Multi-Pass Architecture", "Dedicated per-class passes for piers, pier caps, girders, and track slabs eliminating false merges."),
        ("False-Positive Verification", "SigLIP2 zero-shot cross-examination filters scaffolding, debris, and edge artifacts."),
        ("Tiled High-Res Inspection", "768px sliding window with 30% overlap resolves slender rebar cages & distant elements.")
    ]
    for i, (b_title, b_desc) in enumerate(bullets1):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = f"• {b_title}: "
        p.font.size = Pt(11)
        p.font.bold = True
        p.font.color.rgb = ACCENT_GREEN
        run = p.add_run()
        run.text = b_desc
        run.font.bold = False
        run.font.color.rgb = TEXT_MUTED
        p.space_after = Pt(10)

    # Col 2: Telemetry & Spatial Deduplication
    add_card(s1, Inches(0.8) + col_w + gap, top_pos, col_w, h_pos, "2. Telemetry & Deduplication")
    tb = s1.shapes.add_textbox(Inches(1.0) + col_w + gap, top_pos + Inches(0.7), col_w - Inches(0.4), h_pos - Inches(0.9))
    tf = tb.text_frame
    tf.word_wrap = True
    bullets2 = [
        ("Full Drone Telemetry Extraction", "Parses GPS coordinates, relative altitude, gimbal pitch, and heading from DJI EXIF."),
        ("Zero Double Counting", "Spatial IoU and coordinate clustering prevent identical piers/girders from being tallied across flights."),
        ("Automated Sector Clustering", "Groups continuous linear viaducts into 100m geo-sectors (e.g. Perungudi, Sholinganallur)."),
        ("Spatial Gate Perimeter", "Polygon ROI drawing wizard discards off-site background structures.")
    ]
    for i, (b_title, b_desc) in enumerate(bullets2):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = f"• {b_title}: "
        p.font.size = Pt(11)
        p.font.bold = True
        p.font.color.rgb = ACCENT_AMBER
        run = p.add_run()
        run.text = b_desc
        run.font.bold = False
        run.font.color.rgb = TEXT_MUTED
        p.space_after = Pt(10)

    # Col 3: Milestone Analytics
    add_card(s1, Inches(0.8) + (col_w + gap) * 2, top_pos, col_w, h_pos, "3. Milestone-Based Progress")
    tb = s1.shapes.add_textbox(Inches(1.0) + (col_w + gap) * 2, top_pos + Inches(0.7), col_w - Inches(0.4), h_pos - Inches(0.9))
    tf = tb.text_frame
    tf.word_wrap = True
    bullets3 = [
        ("Finish-Based Tracking", "Tracks completion rather than start to eliminate concurrency headaches as girders launch mid-substructure."),
        ("Macro Milestones", "Substructure (Piers/Caps) → Superstructure (Girders) → Rail Deck (Track Plinth)."),
        ("Deterministic Site State", "Domain-aware state engine replaces generic floor VLMs with physical civil asset stages."),
        ("Executive UI Completion Bar", "Clean continuous progress timeline with micro-milestone status dots.")
    ]
    for i, (b_title, b_desc) in enumerate(bullets3):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = f"• {b_title}: "
        p.font.size = Pt(11)
        p.font.bold = True
        p.font.color.rgb = ACCENT_PURPLE
        run = p.add_run()
        run.text = b_desc
        run.font.bold = False
        run.font.color.rgb = TEXT_MUTED
        p.space_after = Pt(10)

    # =========================================================================
    # SLIDE 2: End-to-End Processing Workflow
    # =========================================================================
    s2 = prs.slides.add_slide(blank_layout)
    set_slide_background(s2)

    # Header
    tb2 = s2.shapes.add_textbox(Inches(0.8), Inches(0.6), Inches(11.7), Inches(1.2))
    tf2 = tb2.text_frame
    tf2.word_wrap = True
    p1 = tf2.paragraphs[0]
    p1.text = "End-to-End Pipeline Workflow"
    p1.font.size = Pt(28)
    p1.font.bold = True
    p1.font.color.rgb = TEXT_WHITE
    p2 = tf2.add_paragraph()
    p2.text = "From raw aerial inspection imagery to verified engineering quantities and milestone progress"
    p2.font.size = Pt(14)
    p2.font.color.rgb = ACCENT_CYAN

    # 4 Sequential Workflow Steps
    step_w = Inches(2.72)
    step_gap = Inches(0.28)
    step_top = Inches(2.2)
    step_h = Inches(4.5)

    steps_data = [
        ("Stage 1", "Ingestion & Telemetry", ACCENT_CYAN, [
            "Upload drone captures (JPEG/MPO/PNG)",
            "Extract EXIF metadata: GPS, Altitude, Camera model, Focal length",
            "Spatial geo-clustering into 100m viaduct sectors",
            "Direct binary header validation for headless server environments"
        ]),
        ("Stage 2", "Perception Engine", ACCENT_GREEN, [
            "Tiled multi-pass detection (GDINO)",
            "Dedicated taxonomy: pile caps, piers, pier caps, girders, deck track",
            "High-precision polygon masks via SAM 2",
            "SigLIP2 visual verification demoting uncertain detections to review tier"
        ]),
        ("Stage 3", "Spatial Deduplication", ACCENT_AMBER, [
            "Camera pose & GPS spatial correlation",
            "Intersection-over-Union bounding box matching across flight frames",
            "Prevents multi-angle double counting of same physical pier/span",
            "Enforces perimeter ROI clipping wizard"
        ]),
        ("Stage 4", "Milestone Analytics", ACCENT_PURPLE, [
            "Evaluate macro & micro milestone completion states",
            "Replace vertical building VLMs with horizontal civil taxonomy",
            "Export structured progress counts CSV & PostgreSQL mirror",
            "Live UI rendering: milestone progress bar, interactive map, inspection crops"
        ])
    ]

    for i, (badge, title, col, points) in enumerate(steps_data):
        left_pos = Inches(0.8) + i * (step_w + step_gap)
        add_card(s2, left_pos, step_top, step_w, step_h, f"{badge}: {title}")
        tb = s2.shapes.add_textbox(left_pos + Inches(0.15), step_top + Inches(0.8), step_w - Inches(0.3), step_h - Inches(1.0))
        tf = tb.text_frame
        tf.word_wrap = True
        for j, pt in enumerate(points):
            p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
            p.text = f"• {pt}"
            p.font.size = Pt(11)
            p.font.color.rgb = TEXT_WHITE if j == 0 else TEXT_MUTED
            p.space_after = Pt(12)

    # =========================================================================
    # SLIDE 3: Key Accomplishments, Fixes & Current Status
    # =========================================================================
    s3 = prs.slides.add_slide(blank_layout)
    set_slide_background(s3)

    # Header
    tb3 = s3.shapes.add_textbox(Inches(0.8), Inches(0.6), Inches(11.7), Inches(1.2))
    tf3 = tb3.text_frame
    tf3.word_wrap = True
    p1 = tf3.paragraphs[0]
    p1.text = "Key Accomplishments & Platform Hardening"
    p1.font.size = Pt(28)
    p1.font.bold = True
    p1.font.color.rgb = TEXT_WHITE
    p2 = tf3.add_paragraph()
    p2.text = "Production verification, debugging log analysis, and performance milestones delivered"
    p2.font.size = Pt(14)
    p2.font.color.rgb = ACCENT_CYAN

    # 2 Large Summary Cards
    half_w = Inches(5.66)
    half_h = Inches(4.5)
    c1_left = Inches(0.8)
    c2_left = Inches(6.86)

    # Card 1: Critical Server Fixes Delivered
    add_card(s3, c1_left, step_top, half_w, half_h, "Resolved Server & Production Blockers")
    tb = s3.shapes.add_textbox(c1_left + Inches(0.2), step_top + Inches(0.7), half_w - Inches(0.4), half_h - Inches(0.9))
    tf = tb.text_frame
    tf.word_wrap = True
    fixes = [
        ("Pipeline Argument Fix (`--pass-mode`)", "Resolved fatal `invalid choice: 'per_class'` CLI parser crash that previously caused newly uploaded runs to hang indefinitely in Queued."),
        ("Worker Error Handling & Settle", "Engineered fail-safe termination propagation in `app_server.py` so background worker exceptions cleanly report errors instead of leaving jobs in limbo."),
        ("Headless Server Image Validation", "Replaced PIL GUI dependency with raw magic-byte stream parsing, allowing headless Linux servers to accept high-res MPO/JPEG aerial images flawlessly."),
        ("Eliminated Building VLM Hallucinations", "Replaced vertical floor questions ('ground floor slab pouring') with horizontal civil viaduct state detection directly anchored to physical assets."),
        ("UI Milestone Simplification", "Removed cluttered milestone tick buttons, retaining only the clean green loading bar and discrete status indicators.")
    ]
    for i, (fix_t, fix_d) in enumerate(fixes):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = f"✓ {fix_t}: "
        p.font.size = Pt(10.5)
        p.font.bold = True
        p.font.color.rgb = ACCENT_GREEN
        run = p.add_run()
        run.text = fix_d
        run.font.bold = False
        run.font.color.rgb = TEXT_MUTED
        p.space_after = Pt(8)

    # Card 2: Current Operational Status & Data Integrity
    add_card(s3, c2_left, step_top, half_w, half_h, "Active Projects & Verification Status")
    tb = s3.shapes.add_textbox(c2_left + Inches(0.2), step_top + Inches(0.7), half_w - Inches(0.4), half_h - Inches(0.9))
    tf = tb.text_frame
    tf.word_wrap = True
    statuses = [
        ("Multi-Project Database Isolation", "Verified all project records (`metro-omr`, `metro-test-3-2`, etc.) maintain complete, persistent analysis stores in independent `data.json` registries."),
        ("Verified Metro Viaduct Datasets", "`metro-omr` (5 captures) and `metro-test-3-2` (3 captures) fully segmented with accurate substructure and girder counts."),
        ("Automated Spatial Geofencing", "Captures clustered automatically into Perungudi and Sholinganallur geo-sectors with 100m coordinate radiuses."),
        ("Single-Click Git Deployment", "All codebase fixes, pipeline enhancements, and server handlers committed and synchronized to `origin/main` for seamless `git pull` on remote GPU servers.")
    ]
    for i, (stat_t, stat_d) in enumerate(statuses):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = f"★ {stat_t}: "
        p.font.size = Pt(11)
        p.font.bold = True
        p.font.color.rgb = ACCENT_CYAN
        run = p.add_run()
        run.text = stat_d
        run.font.bold = False
        run.font.color.rgb = TEXT_MUTED
        p.space_after = Pt(12)

    prs.save(str(output_path))
    print(f"Presentation saved to: {output_path}")

if __name__ == "__main__":
    out = Path("C:/Users/ASUS/Desktop/construction monitoring/Infrastructure_Progress_Monitoring_Workflow.pptx")
    create_deck(out)
