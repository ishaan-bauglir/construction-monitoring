import os
import pptx
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from PIL import Image

def build_presentation():
    prs = pptx.Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    # Elegant architectural gallery palette matching Universal_Construction_Monitoring_Overview.pptx
    COLOR_BG = RGBColor(245, 242, 235)         # Warm museum off-white (#F5F2EB)
    COLOR_CARD_BG = RGBColor(255, 255, 255)    # Crisp white card surface (#FFFFFF)
    COLOR_TEXT = RGBColor(18, 18, 18)           # Deep rich charcoal black (#121212)
    COLOR_MUTED = RGBColor(85, 80, 75)         # Subtle dark slate (#55504B)
    COLOR_BORDER = RGBColor(222, 217, 209)     # Crisp subtle warm border (#DED9D1)
    COLOR_EMERALD = RGBColor(16, 185, 129)     # Emerald green
    COLOR_AMBER = RGBColor(245, 158, 11)       # Amber orange
    COLOR_BLUE = RGBColor(2, 132, 199)         # Deep cyan / blue

    FONT_HEAD = "Georgia"
    FONT_BODY = "Segoe UI"

    img_dir = r"C:\Users\ASUS\Desktop\tool_images"
    tut_dir = r"C:\Users\ASUS\Desktop\tutorial images"
    splits_img = r"C:\Users\ASUS\Desktop\splits.jpg"

    def add_bg(slide):
        bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(7.5))
        bg.fill.solid()
        bg.fill.fore_color.rgb = COLOR_BG
        bg.line.fill.background()
        return bg

    def add_card(slide, left_in, top_in, width_in, height_in, border_color=None, bg_color=None):
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left_in), Inches(top_in), Inches(width_in), Inches(height_in))
        card.fill.solid()
        card.fill.fore_color.rgb = bg_color or COLOR_CARD_BG
        card.line.color.rgb = border_color or COLOR_BORDER
        card.line.width = Pt(1.2)
        card.adjustments[0] = 0.025
        return card

    def add_fitted_card_and_image(slide, img_path, left_in, top_in, max_w_in, max_h_in, pad_in=0.10):
        if not os.path.exists(img_path):
            print(f"Warning: image not found: {img_path}")
            return None
        with Image.open(img_path) as im:
            img_w, img_h = im.size
        aspect = img_w / img_h

        inner_w = max_w_in - 2 * pad_in
        inner_h = max_h_in - 2 * pad_in
        inner_aspect = inner_w / inner_h

        if aspect > inner_aspect:
            w = inner_w
            h = inner_w / aspect
        else:
            h = inner_h
            w = inner_h * aspect

        card_w = w + 2 * pad_in
        card_h = h + 2 * pad_in
        card_x = left_in + (max_w_in - card_w) / 2
        card_y = top_in + (max_h_in - card_h) / 2

        img_x = card_x + pad_in
        img_y = card_y + pad_in

        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(card_x), Inches(card_y), Inches(card_w), Inches(card_h))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = COLOR_BORDER
        card.line.width = Pt(1.2)
        card.adjustments[0] = 0.025

        pic = slide.shapes.add_picture(img_path, Inches(img_x), Inches(img_y), width=Inches(w), height=Inches(h))

        rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(img_x), Inches(img_y), Inches(w), Inches(h))
        rect.fill.background()
        rect.line.color.rgb = COLOR_BORDER
        rect.line.width = Pt(1)

        return card_x, card_y, card_w, card_h

    def add_fitted_image(slide, img_path, left_in, top_in, max_w_in, max_h_in, border=True, border_color=None):
        if not os.path.exists(img_path):
            print(f"Warning: image not found: {img_path}")
            return None
        with Image.open(img_path) as im:
            img_w, img_h = im.size
        aspect = img_w / img_h
        box_aspect = max_w_in / max_h_in

        if aspect > box_aspect:
            w = max_w_in
            h = max_w_in / aspect
            x = left_in
            y = top_in + (max_h_in - h) / 2
        else:
            h = max_h_in
            w = max_h_in * aspect
            y = top_in
            x = left_in + (max_w_in - w) / 2

        pic = slide.shapes.add_picture(img_path, Inches(x), Inches(y), width=Inches(w), height=Inches(h))
        if border:
            rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
            rect.fill.background()
            rect.line.color.rgb = border_color or COLOR_BORDER
            rect.line.width = Pt(1)
        return pic

    # =========================================================================
    # SLIDE 1: Cover
    # =========================================================================
    s1 = prs.slides.add_slide(blank_layout)
    add_bg(s1)

    rule1 = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(5.666), Inches(2.2), Inches(2.0), Inches(0.03))
    rule1.fill.solid()
    rule1.fill.fore_color.rgb = COLOR_TEXT
    rule1.line.fill.background()

    tx = s1.shapes.add_textbox(Inches(1.0), Inches(2.5), Inches(11.333), Inches(3.0))
    tf = tx.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = "REMOTE CONSTRUCTION PROGRESS MONITORING"
    p.font.name = FONT_HEAD
    p.font.size = Pt(36)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT
    p.alignment = PP_ALIGN.CENTER

    p2 = tf.add_paragraph()
    p2.text = "AUTOMATED COMPUTER VISION & GEOSPATIAL INTELLIGENCE"
    p2.font.name = FONT_BODY
    p2.font.size = Pt(14)
    p2.font.bold = True
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(14)
    p2.alignment = PP_ALIGN.CENTER

    p3 = tf.add_paragraph()
    p3.text = "BY G ISHAAN"
    p3.font.name = FONT_BODY
    p3.font.size = Pt(16)
    p3.font.bold = True
    p3.font.color.rgb = COLOR_TEXT
    p3.space_before = Pt(24)
    p3.alignment = PP_ALIGN.CENTER

    # =========================================================================
    # SLIDE 2: Tracking Sites Made Easy (Upload & Instant Output)
    # =========================================================================
    s2 = prs.slides.add_slide(blank_layout)
    add_bg(s2)

    tx2 = s2.shapes.add_textbox(Inches(0.9), Inches(0.35), Inches(11.533), Inches(1.35))
    tf2 = tx2.text_frame
    tf2.word_wrap = True
    p = tf2.paragraphs[0]
    p.text = "Construction sites are split across various regions. Tracking what's going on in each has never been easy."
    p.font.name = FONT_HEAD
    p.font.size = Pt(18)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf2.add_paragraph()
    p2.text = "The construction monitoring tool that I have built is aimed at making progress tracking seamless, automated, and effortless."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(13)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(4)

    p3 = tf2.add_paragraph()
    p3.text = "Just upload the images (or the full folder if there are many images) and get your progress summary out within minutes."
    p3.font.name = FONT_BODY
    p3.font.size = Pt(13)
    p3.font.bold = True
    p3.font.color.rgb = COLOR_TEXT
    p3.space_before = Pt(4)

    add_fitted_card_and_image(s2, os.path.join(img_dir, "main_dashboard_and_uploadcreen.png"), 0.9, 1.85, 11.533, 5.25)

    # =========================================================================
    # SLIDE 3: The 3 AI Models Working Together (Drawn Out Flow)
    # =========================================================================
    s3 = prs.slides.add_slide(blank_layout)
    add_bg(s3)

    tx3 = s3.shapes.add_textbox(Inches(0.9), Inches(0.35), Inches(11.533), Inches(1.2))
    tf3 = tx3.text_frame
    tf3.word_wrap = True
    p = tf3.paragraphs[0]
    p.text = "How The AI Models Work Together: 3 State-of-the-Art Engines in Synergy"
    p.font.name = FONT_HEAD
    p.font.size = Pt(22)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf3.add_paragraph()
    p2.text = "A multi-stage validation chain where each model performs what it does best: Detect -> Segment -> Verify."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(13)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(4)

    # 3 Horizontal Cards with Arrows
    card_w = 3.4
    card_h = 5.2
    gap = 0.5
    start_x = 0.9
    top_y = 1.7

    # Card 1: Grounding DINO
    add_card(s3, start_x, top_y, card_w, card_h)
    tx_c1 = s3.shapes.add_textbox(Inches(start_x + 0.2), Inches(top_y + 0.2), Inches(card_w - 0.4), Inches(card_h - 0.4))
    tf_c1 = tx_c1.text_frame
    tf_c1.word_wrap = True

    p = tf_c1.paragraphs[0]
    p.text = "STEP 1 · DETECTION"
    p.font.name = FONT_BODY
    p.font.size = Pt(10)
    p.font.bold = True
    p.font.color.rgb = COLOR_BLUE

    p = tf_c1.add_paragraph()
    p.text = "Grounding DINO"
    p.font.name = FONT_HEAD
    p.font.size = Pt(18)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT
    p.space_before = Pt(4)

    p = tf_c1.add_paragraph()
    p.text = "Draws Bounding Box"
    p.font.name = FONT_BODY
    p.font.size = Pt(12)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT
    p.space_before = Pt(2)

    p = tf_c1.add_paragraph()
    p.text = "• Open-vocabulary visual text-prompt detection.\n• Takes engineer prompts (e.g. \"concrete viaduct girder\", \"pier column\", \"chassis frame\").\n• Scans the entire frame or high-res tiles to locate all candidate objects.\n• Outputs precise bounding box coordinates [x1, y1, x2, y2] with confidence scores."
    p.font.name = FONT_BODY
    p.font.size = Pt(11)
    p.font.color.rgb = COLOR_MUTED
    p.space_before = Pt(12)

    # Connector Arrow 1 -> 2
    arrow1 = s3.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(start_x + card_w + 0.08), Inches(top_y + 2.3), Inches(0.34), Inches(0.24))
    arrow1.fill.solid()
    arrow1.fill.fore_color.rgb = COLOR_TEXT
    arrow1.line.fill.background()

    # Card 2: SAM 2
    x2 = start_x + card_w + gap
    add_card(s3, x2, top_y, card_w, card_h)
    tx_c2 = s3.shapes.add_textbox(Inches(x2 + 0.2), Inches(top_y + 0.2), Inches(card_w - 0.4), Inches(card_h - 0.4))
    tf_c2 = tx_c2.text_frame
    tf_c2.word_wrap = True

    p = tf_c2.paragraphs[0]
    p.text = "STEP 2 · SEGMENTATION"
    p.font.name = FONT_BODY
    p.font.size = Pt(10)
    p.font.bold = True
    p.font.color.rgb = COLOR_EMERALD

    p = tf_c2.add_paragraph()
    p.text = "SAM 2 (Meta)"
    p.font.name = FONT_HEAD
    p.font.size = Pt(18)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT
    p.space_before = Pt(4)

    p = tf_c2.add_paragraph()
    p.text = "Draws Segment Mask"
    p.font.name = FONT_BODY
    p.font.size = Pt(12)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT
    p.space_before = Pt(2)

    p = tf_c2.add_paragraph()
    p.text = "• Segment Anything 2 (Meta) promptable instance masking.\n• Ingests each candidate box from Grounding DINO as a visual geometric prompt.\n• Computes pixel-exact binary segmentation masks hugging the physical contours of piers, girders, and slabs.\n• Completely isolates the physical structure from background clutter, sky, and roads."
    p.font.name = FONT_BODY
    p.font.size = Pt(11)
    p.font.color.rgb = COLOR_MUTED
    p.space_before = Pt(12)

    # Connector Arrow 2 -> 3
    arrow2 = s3.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(x2 + card_w + 0.08), Inches(top_y + 2.3), Inches(0.34), Inches(0.24))
    arrow2.fill.solid()
    arrow2.fill.fore_color.rgb = COLOR_TEXT
    arrow2.line.fill.background()

    # Card 3: SigLIP 2
    x3 = x2 + card_w + gap
    add_card(s3, x3, top_y, card_w, card_h)
    tx_c3 = s3.shapes.add_textbox(Inches(x3 + 0.2), Inches(top_y + 0.2), Inches(card_w - 0.4), Inches(card_h - 0.4))
    tf_c3 = tx_c3.text_frame
    tf_c3.word_wrap = True

    p = tf_c3.paragraphs[0]
    p.text = "STEP 3 · VERIFICATION"
    p.font.name = FONT_BODY
    p.font.size = Pt(10)
    p.font.bold = True
    p.font.color.rgb = COLOR_AMBER

    p = tf_c3.add_paragraph()
    p.text = "SigLIP 2 (Google)"
    p.font.name = FONT_HEAD
    p.font.size = Pt(18)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT
    p.space_before = Pt(4)

    p = tf_c3.add_paragraph()
    p.text = "Verifies & Labels Correctly"
    p.font.name = FONT_BODY
    p.font.size = Pt(12)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT
    p.space_before = Pt(2)

    p = tf_c3.add_paragraph()
    p.text = "• Google Vision-Language zero-shot crop verifier.\n• Evaluates the masked crop against project taxonomies vs. negative distractors.\n• Rejects false positives (parked cars, tree canopies, shadows, distant residential buildings).\n• Validates genuine milestone progress with confirmed engineering stamps."
    p.font.name = FONT_BODY
    p.font.size = Pt(11)
    p.font.color.rgb = COLOR_MUTED
    p.space_before = Pt(12)

    # =========================================================================
    # SLIDE 4: High-Resolution Tiled Patch Inference ("splits.jpg")
    # =========================================================================
    s4 = prs.slides.add_slide(blank_layout)
    add_bg(s4)

    tx4 = s4.shapes.add_textbox(Inches(0.9), Inches(0.35), Inches(11.533), Inches(1.2))
    tf4 = tx4.text_frame
    tf4.word_wrap = True
    p = tf4.paragraphs[0]
    p.text = "High-Resolution Tiled Inference: Detecting Small Elements Across Massive Aerial Frames"
    p.font.name = FONT_HEAD
    p.font.size = Pt(20)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf4.add_paragraph()
    p2.text = "Standard vision models compress 4K/8K drone photos down to 800px, blurring fine rebars and distant girders. Our pipeline uses intelligent overlapping sliding-window tiles."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(12.5)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(3)

    # Left: splits.jpg card
    add_fitted_card_and_image(s4, splits_img, 0.9, 1.7, 6.6, 5.3)

    # Right: Technical explanation card
    add_card(s4, 7.7, 1.7, 4.733, 5.3)
    tx_s4_r = s4.shapes.add_textbox(Inches(7.9), Inches(1.9), Inches(4.333), Inches(4.9))
    tf_s4_r = tx_s4_r.text_frame
    tf_s4_r.word_wrap = True

    steps = [
        ("1. Overlapping Patch Extraction", "Large aerial drone frames are sliced into overlapping sliding-window patches. Horizontal and vertical overlap ensures elements crossing tile boundaries are never bisected or missed."),
        ("2. Native Resolution Window Detection", "Grounding DINO scans every patch at full optical resolution. Small structures, rebars, bolts, and distant piers are identified with high sensitivity without downsampling distortion."),
        ("3. Global Coordinate Concatenation", "Local bounding boxes detected within each patch are mathematically projected back to global image coordinates using tile offset matrices."),
        ("4. Non-Maximum Merging (Max IoU = 0.5)", "Overlapping duplicate boxes across neighboring patches are fused using IoU/IoA non-maximum suppression, yielding unified, clean full-frame detections.")
    ]

    for idx, (st_title, st_desc) in enumerate(steps):
        p = tf_s4_r.paragraphs[0] if idx == 0 else tf_s4_r.add_paragraph()
        p.text = st_title
        p.font.name = FONT_HEAD
        p.font.size = Pt(13)
        p.font.bold = True
        p.font.color.rgb = COLOR_TEXT
        if idx > 0:
            p.space_before = Pt(10)

        p2 = tf_s4_r.add_paragraph()
        p2.text = st_desc
        p2.font.name = FONT_BODY
        p2.font.size = Pt(10.5)
        p2.font.color.rgb = COLOR_MUTED
        p2.space_before = Pt(2)

    # =========================================================================
    # SLIDE 5: Embedded GPS Coordinates & Regional Locality
    # =========================================================================
    s5 = prs.slides.add_slide(blank_layout)
    add_bg(s5)

    tx5 = s5.shapes.add_textbox(Inches(0.9), Inches(0.35), Inches(11.533), Inches(1.2))
    tf5 = tx5.text_frame
    tf5.word_wrap = True
    p = tf5.paragraphs[0]
    p.text = "Automated Geospatial Intelligence: GPS Metadata In Every Image"
    p.font.name = FONT_HEAD
    p.font.size = Pt(22)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf5.add_paragraph()
    p2.text = "Drone photos contain embedded EXIF GPS telemetry—enabling automated regional locality clustering and corridor tracking across massive projects."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(13)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(3)

    # Left: map-image.png (Spatial Geo-Tracker with metadata screenshot)
    map_img_path = os.path.join(tut_dir, "map-image.png")
    add_fitted_card_and_image(s5, map_img_path, 0.9, 1.7, 4.4, 5.3)

    # Right: 3 Key Geo Capabilities
    add_card(s5, 5.5, 1.7, 6.933, 5.3)
    tx_s5_r = s5.shapes.add_textbox(Inches(5.75), Inches(1.9), Inches(6.4), Inches(4.9))
    tf_s5_r = tx_s5_r.text_frame
    tf_s5_r.word_wrap = True

    geo_points = [
        ("1. Automated EXIF GPS Telemetry Extraction",
         "The pipeline automatically reads GPS Latitude, Longitude, Altitude, Compass Heading (Yaw), and Camera Gimbal Pitch directly from image EXIF metadata upon upload. Zero manual data entry or GPS logging required by the engineer."),
        ("2. Locality & Regional Clustering Across Massive Sites",
         "By calculating Haversine spatial distances, images are automatically grouped into distinct physical localities and regional sectors (e.g. Sholinganallur Sector 1, Kottivakkam Sector 2). A photo taken 15 km away is immediately placed in its correct regional bucket."),
        ("3. Linear Corridor & Waypoint Flight Tracking",
         "For linear infrastructure (metro viaducts, highways, pipelines, rail corridors), the tool tracks sequential drone flight paths, calculates chainage stations (CH 0000 to CH 0400M), and clusters progress along the physical survey alignment."),
        ("4. Universal Offline Reverse Geocoding",
         "Integrates built-in regional gazetteers (e.g. Chennai Metro Phase 2 OMR alignment) to map raw coordinates to human-readable site names, currencies, and administrative zones automatically.")
    ]

    for idx, (gp_title, gp_desc) in enumerate(geo_points):
        p = tf_s5_r.paragraphs[0] if idx == 0 else tf_s5_r.add_paragraph()
        p.text = gp_title
        p.font.name = FONT_HEAD
        p.font.size = Pt(13.5)
        p.font.bold = True
        p.font.color.rgb = COLOR_TEXT
        if idx > 0:
            p.space_before = Pt(8)

        p2 = tf_s5_r.add_paragraph()
        p2.text = gp_desc
        p2.font.name = FONT_BODY
        p2.font.size = Pt(10.5)
        p2.font.color.rgb = COLOR_MUTED
        p2.space_before = Pt(2)

    # =========================================================================
    # SLIDE 6: Regional Locality & Linear Chainage Progress
    # =========================================================================
    s6 = prs.slides.add_slide(blank_layout)
    add_bg(s6)

    tx6 = s6.shapes.add_textbox(Inches(0.9), Inches(0.35), Inches(11.533), Inches(1.2))
    tf6 = tx6.text_frame
    tf6.word_wrap = True
    p = tf6.paragraphs[0]
    p.text = "Mapping Spatial Localities to Engineering Milestones & Chainage Graphs"
    p.font.name = FONT_HEAD
    p.font.size = Pt(21)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf6.add_paragraph()
    p2.text = "Once pictures are geographically grouped, element detections roll up into sequential milestones for each sector and the entire corridor."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(13)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(3)

    # Top Image: Sector timeline screenshot (Sholinganallur Sector 1)
    sec_img_path = os.path.join(tut_dir, "Screenshot 2026-10-27 120236.png")
    add_fitted_card_and_image(s6, sec_img_path, 0.9, 1.7, 11.533, 1.8)

    # Bottom Image: Chainage graph
    chain_img_path = os.path.join(img_dir, "chainage graph.png")
    add_fitted_card_and_image(s6, chain_img_path, 0.9, 3.7, 11.533, 3.4)

    # =========================================================================
    # SLIDE 7: Buildings to Infrastructure
    # =========================================================================
    s7 = prs.slides.add_slide(blank_layout)
    add_bg(s7)

    tx7 = s7.shapes.add_textbox(Inches(0.9), Inches(0.4), Inches(11.533), Inches(1.3))
    tf7 = tx7.text_frame
    tf7.word_wrap = True
    p = tf7.paragraphs[0]
    p.text = "Originally intended for buildings and towers—now expanded to civil infrastructure."
    p.font.name = FONT_HEAD
    p.font.size = Pt(20)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf7.add_paragraph()
    p2.text = "From segmenting columns and structural floor slabs in high-rises to tracking viaduct spans, piers, and highway corridors."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(13)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(4)

    add_fitted_card_and_image(s7, os.path.join(img_dir, "tool_working_with_building.png"), 0.9, 1.9, 5.5, 5.1)
    add_fitted_card_and_image(s7, os.path.join(img_dir, "tool_working_with-metro.png"), 6.9, 1.9, 5.5, 5.1)

    # =========================================================================
    # SLIDE 8: The Big Reality Check: Construction is Incredibly Diverse
    # =========================================================================
    s8 = prs.slides.add_slide(blank_layout)
    add_bg(s8)

    tx8 = s8.shapes.add_textbox(Inches(0.9), Inches(0.4), Inches(11.533), Inches(1.2))
    tf8 = tx8.text_frame
    tf8.word_wrap = True
    p = tf8.paragraphs[0]
    p.text = "The Big Reality Check: L&T & Contractors Work Across Vastly Different Sectors"
    p.font.name = FONT_HEAD
    p.font.size = Pt(21)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf8.add_paragraph()
    p2.text = "Airports, Stadiums, Power Plants, Dams, and Bridges all have fundamentally different engineering sciences and components."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(13)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(3)

    # 4 Sectors Across
    col_w = 2.65
    gap_col = 0.28
    y_top = 1.75
    card_h_s8 = 5.25

    sec_data = [
        ("Airports", os.path.join(img_dir, "L&T airport sample image.jpg"), "Runways, taxiways, terminals, aprons, and control tower foundations."),
        ("Stadiums", os.path.join(img_dir, "L&T stadium sample imahe.jpg"), "Bowl seating tiers, structural trusses, precast stands, pitch subgrade."),
        ("Power Plants", os.path.join(img_dir, "LTpowerplantsampleimage.jpg"), "Boiler houses, cooling towers, turbine pedestals, transformer yards."),
        ("Dams & Bridges", os.path.join(img_dir, "LTdam.jpg"), "Spillways, barrage piers, abutments, cable stays, and launched spans.")
    ]

    for i, (title, img_p, desc) in enumerate(sec_data):
        x = 0.9 + i * (col_w + gap_col)
        add_card(s8, x, y_top, col_w, card_h_s8)
        tx_box = s8.shapes.add_textbox(Inches(x + 0.1), Inches(y_top + 0.15), Inches(col_w - 0.2), Inches(0.4))
        p = tx_box.text_frame.paragraphs[0]
        p.text = title
        p.font.name = FONT_HEAD
        p.font.size = Pt(13)
        p.font.bold = True
        p.font.color.rgb = COLOR_TEXT

        add_fitted_image(s8, img_p, x + 0.15, y_top + 0.6, col_w - 0.3, 2.3)

        tx_desc = s8.shapes.add_textbox(Inches(x + 0.12), Inches(y_top + 3.1), Inches(col_w - 0.24), Inches(1.9))
        tf_d = tx_desc.text_frame
        tf_d.word_wrap = True
        p = tf_d.paragraphs[0]
        p.text = desc
        p.font.name = FONT_BODY
        p.font.size = Pt(11)
        p.font.color.rgb = COLOR_MUTED

    # =========================================================================
    # SLIDE 9: Truly Universal: Configurable For Any Project
    # =========================================================================
    s9 = prs.slides.add_slide(blank_layout)
    add_bg(s9)

    tx9 = s9.shapes.add_textbox(Inches(0.9), Inches(0.4), Inches(11.533), Inches(1.3))
    tf9 = tx9.text_frame
    tf9.word_wrap = True
    p = tf9.paragraphs[0]
    p.text = "Hence To Make This Tool Truly Universal: It Has Been Made 100% Configurable"
    p.font.name = FONT_HEAD
    p.font.size = Pt(21)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf9.add_paragraph()
    p2.text = "All the user has to do is define the engineering stages and prompt taxonomy for their desired project—the engine adapts automatically."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(13)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(4)

    add_fitted_card_and_image(s9, os.path.join(img_dir, "configuration_field.png"), 0.9, 1.9, 11.533, 5.15)

    # =========================================================================
    # SLIDE 10: Multi-Sector Showcase (Metro & Ship)
    # =========================================================================
    s10 = prs.slides.add_slide(blank_layout)
    add_bg(s10)

    tx10 = s10.shapes.add_textbox(Inches(0.9), Inches(0.4), Inches(11.533), Inches(1.3))
    tf10 = tx10.text_frame
    tf10.word_wrap = True
    p = tf10.paragraphs[0]
    p.text = "Proven Execution Across Totally Different Domains: Civil Metro to Shipbuilding"
    p.font.name = FONT_HEAD
    p.font.size = Pt(21)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf10.add_paragraph()
    p2.text = "Tracking civil foundations, viaduct spans, pier caps, or shipyard hull assembly and drydock stages without modifying code."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(13)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(4)

    add_fitted_card_and_image(s10, os.path.join(img_dir, "tool_working_with-metro.png"), 0.9, 1.9, 5.5, 5.1)
    add_fitted_card_and_image(s10, os.path.join(img_dir, "tool_working_with_ship.png"), 6.9, 1.9, 5.5, 5.1)

    # =========================================================================
    # SLIDE 11: Multi-Sector Showcase (Statue & Cars)
    # =========================================================================
    s11 = prs.slides.add_slide(blank_layout)
    add_bg(s11)

    tx11 = s11.shapes.add_textbox(Inches(0.9), Inches(0.4), Inches(11.533), Inches(1.3))
    tf11 = tx11.text_frame
    tf11.word_wrap = True
    p = tf11.paragraphs[0]
    p.text = "And Configured for Specialized Builds: Monument Statues to Automotive Assembly"
    p.font.name = FONT_HEAD
    p.font.size = Pt(21)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf11.add_paragraph()
    p2.text = "Segmenting unique architectural tiers on monuments, or identifying chassis frames, engine blocks, and sub-assemblies on manufacturing lines."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(13)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(4)

    add_fitted_card_and_image(s11, os.path.join(img_dir, "tool_working_with_statue.png"), 0.9, 1.9, 5.5, 5.1)
    add_fitted_card_and_image(s11, os.path.join(img_dir, "tool_working_with_car.jpg"), 6.9, 1.9, 5.5, 5.1)

    # =========================================================================
    # SLIDE 12: Hands-Free Cloud & Drone Automation
    # =========================================================================
    s12 = prs.slides.add_slide(blank_layout)
    add_bg(s12)

    tx12 = s12.shapes.add_textbox(Inches(0.9), Inches(0.4), Inches(11.533), Inches(1.3))
    tf12 = tx12.text_frame
    tf12.word_wrap = True
    p = tf12.paragraphs[0]
    p.text = "Fully Autonomous: Background Cloud & Camera Drone Synchronization"
    p.font.name = FONT_HEAD
    p.font.size = Pt(22)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf12.add_paragraph()
    p2.text = "It can even be configured to run completely automatically without human intervention."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(13)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(4)

    # Left Card: Cloud Storage Sync
    c12_w = 5.5
    c12_h = 4.8
    add_card(s12, 0.9, 1.9, c12_w, c12_h)
    tx_c12_1 = s12.shapes.add_textbox(Inches(1.2), Inches(2.2), Inches(4.9), Inches(4.2))
    tf_c12_1 = tx_c12_1.text_frame
    tf_c12_1.word_wrap = True
    p = tf_c12_1.paragraphs[0]
    p.text = "Cloud Storage Sync (Google Drive)"
    p.font.name = FONT_HEAD
    p.font.size = Pt(17)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf_c12_1.add_paragraph()
    p2.text = "• Connect your Google Drive or cloud repository once.\n• Background watcher monitors for incoming survey folders and drone dumps.\n• New photos are automatically ingested, geotagged, and processed.\n• The site dashboard updates in real time with zero manual file transfers."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(12)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(14)

    # Right Card: Direct Drone Authorization
    add_card(s12, 6.9, 1.9, c12_w, c12_h)
    tx_c12_2 = s12.shapes.add_textbox(Inches(7.2), Inches(2.2), Inches(4.9), Inches(4.2))
    tf_c12_2 = tx_c12_2.text_frame
    tf_c12_2.word_wrap = True
    p = tf_c12_2.paragraphs[0]
    p.text = "Direct Drone Key Authorization"
    p.font.name = FONT_HEAD
    p.font.size = Pt(17)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf_c12_2.add_paragraph()
    p2.text = "• Authorize drone camera hardware keys directly in the settings panel.\n• Stream aerial inspection passes immediately upon landing.\n• Extracts telemetry directly from drone streams (DJI M4T, Matrice, Skydio).\n• Automated corridor alignment and instant progress calculation."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(12)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(14)

    # =========================================================================
    # SLIDE 13: Under The Hood: Technical Details (4 Columns)
    # =========================================================================
    s13 = prs.slides.add_slide(blank_layout)
    add_bg(s13)

    tx13 = s13.shapes.add_textbox(Inches(0.9), Inches(0.35), Inches(11.533), Inches(1.1))
    tf13 = tx13.text_frame
    tf13.word_wrap = True
    p = tf13.paragraphs[0]
    p.text = "Under The Hood: Every Technical Detail"
    p.font.name = FONT_HEAD
    p.font.size = Pt(22)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    p2 = tf13.add_paragraph()
    p2.text = "A simple, highly structured engineering architecture designed for production speed, zero hallucination, and precision."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(12.5)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(3)

    cols_data = [
        ("1. 3 AI Models in Synergy", [
            ("Grounding DINO", "Text-prompt object detection scanning full frames and tiled patches."),
            ("SAM 2 (Meta)", "High-fidelity binary pixel segmentation masks hugging structure contours."),
            ("SigLIP 2 (Google)", "Vision-language zero-shot crop verifier rejecting distractors.")
        ]),
        ("2. Geospatial & EXIF Telemetry", [
            ("Drone GPS & Heading", "Extracts latitude, longitude, altitude, and gimbal pitch from EXIF."),
            ("Spatial Clustering", "Haversine clustering assigns photos to regional sectors automatically."),
            ("Corridor Ribbon ROI", "RANSAC line fitting tightly hugs civil viaducts and ignores city blocks.")
        ]),
        ("3. Sequential Milestone Engine", [
            ("Configured Sequences", "Projects follow natural engineering sequences (Earthwork -> Sub -> Super)."),
            ("Prompt-to-Stage Mapping", "Visual prompts match parent milestones to compute real % completion."),
            ("Zero Slop / Hardcoding", "Strictly user-configured. No fake progress or hallucinated milestones.")
        ]),
        ("4. Chainage & Integration", [
            ("Linear Chainage Graph", "Plots element counts along physical stationing (CH 0000 - CH 0400M)."),
            ("Power BI & PDF Export", "Executive reports, Gantt schedules, and high-res audit dossiers."),
            ("Local CPU & GPU Runtime", "Runs locally on Snapdragon X / ARM laptop or scaled on multi-GPU server.")
        ])
    ]

    col4_w = 2.68
    col4_gap = 0.27
    col4_h = 5.5

    for i, (col_head, items) in enumerate(cols_data):
        x = 0.9 + i * (col4_w + col4_gap)
        add_card(s13, x, 1.55, col4_w, col4_h)

        tx_col = s13.shapes.add_textbox(Inches(x + 0.12), Inches(1.7), Inches(col4_w - 0.24), Inches(col4_h - 0.3))
        tf_c = tx_col.text_frame
        tf_c.word_wrap = True

        p = tf_c.paragraphs[0]
        p.text = col_head
        p.font.name = FONT_HEAD
        p.font.size = Pt(12.5)
        p.font.bold = True
        p.font.color.rgb = COLOR_TEXT

        for it_title, it_desc in items:
            p = tf_c.add_paragraph()
            p.text = it_title
            p.font.name = FONT_BODY
            p.font.size = Pt(11)
            p.font.bold = True
            p.font.color.rgb = COLOR_TEXT
            p.space_before = Pt(8)

            p2 = tf_c.add_paragraph()
            p2.text = it_desc
            p2.font.name = FONT_BODY
            p2.font.size = Pt(9.5)
            p2.font.color.rgb = COLOR_MUTED
            p2.space_before = Pt(1)

    # =========================================================================
    # SLIDE 14: Closing
    # =========================================================================
    s14 = prs.slides.add_slide(blank_layout)
    add_bg(s14)

    rule14 = s14.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(5.666), Inches(2.6), Inches(2.0), Inches(0.03))
    rule14.fill.solid()
    rule14.fill.fore_color.rgb = COLOR_TEXT
    rule14.line.fill.background()

    tx14 = s14.shapes.add_textbox(Inches(1.0), Inches(2.9), Inches(11.333), Inches(2.5))
    tf14 = tx14.text_frame
    tf14.word_wrap = True
    p = tf14.paragraphs[0]
    p.text = "THANK YOU"
    p.font.name = FONT_HEAD
    p.font.size = Pt(44)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT
    p.alignment = PP_ALIGN.CENTER

    p2 = tf14.add_paragraph()
    p2.text = "BY G ISHAAN"
    p2.font.name = FONT_BODY
    p2.font.size = Pt(17)
    p2.font.bold = True
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(14)
    p2.alignment = PP_ALIGN.CENTER

    # Save to both target locations
    target_primary = r"C:\Users\ASUS\Desktop\Universal_Construction_Monitoring_Overview.pptx"
    target_copy = r"C:\Users\ASUS\Desktop\Universal_Construction_Monitoring_AI_and_Geo.pptx"

    prs.save(target_primary)
    print(f"Saved primary deck to: {target_primary}")

    prs.save(target_copy)
    print(f"Saved copy deck to: {target_copy}")

if __name__ == "__main__":
    build_presentation()
