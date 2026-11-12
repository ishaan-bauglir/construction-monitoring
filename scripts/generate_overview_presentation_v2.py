import os
import pptx
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from PIL import Image

def create_presentation():
    prs = pptx.Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    img_dir = r"C:\Users\ASUS\Desktop\tool_images"
    output_path = r"C:\Users\ASUS\Desktop\construction monitoring\Universal_Construction_Monitoring_Overview.pptx"

    # Elegant architectural gallery palette
    COLOR_BG = RGBColor(245, 242, 235)         # Warm museum off-white (#F5F2EB)
    COLOR_CARD_BG = RGBColor(255, 255, 255)    # Crisp white card surface (#FFFFFF)
    COLOR_TEXT = RGBColor(18, 18, 18)           # Deep rich charcoal black (#121212)
    COLOR_MUTED = RGBColor(85, 80, 75)         # Subtle dark slate (#55504B)
    COLOR_BORDER = RGBColor(222, 217, 209)     # Crisp subtle warm border (#DED9D1)

    FONT_HEAD = "Georgia"
    FONT_BODY = "Segoe UI"

    def add_bg(slide):
        bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(7.5))
        bg.fill.solid()
        bg.fill.fore_color.rgb = COLOR_BG
        bg.line.fill.background()
        return bg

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

    # -------------------------------------------------------------------------
    # SLIDE 1: Cover
    # -------------------------------------------------------------------------
    s1 = prs.slides.add_slide(blank_layout)
    add_bg(s1)

    rule1 = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(5.666), Inches(2.3), Inches(2.0), Inches(0.03))
    rule1.fill.solid()
    rule1.fill.fore_color.rgb = COLOR_TEXT
    rule1.line.fill.background()

    tx_box = s1.shapes.add_textbox(Inches(1.5), Inches(2.6), Inches(10.333), Inches(2.8))
    tf = tx_box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE

    p1 = tf.paragraphs[0]
    p1.text = "REMOTE CONSTRUCTION PROGRESS MONITORING"
    p1.font.name = FONT_HEAD
    p1.font.size = Pt(38)
    p1.font.bold = True
    p1.font.color.rgb = COLOR_TEXT
    p1.alignment = PP_ALIGN.CENTER

    p2 = tf.add_paragraph()
    p2.text = "BY G ISHAAN"
    p2.font.name = FONT_BODY
    p2.font.size = Pt(17)
    p2.font.bold = True
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(30)
    p2.alignment = PP_ALIGN.CENTER

    # -------------------------------------------------------------------------
    # SLIDE 2: Tracking Sites Made Easy
    # -------------------------------------------------------------------------
    s2 = prs.slides.add_slide(blank_layout)
    add_bg(s2)

    tx_box = s2.shapes.add_textbox(Inches(1.0), Inches(0.45), Inches(11.333), Inches(1.15))
    tf = tx_box.text_frame
    tf.word_wrap = True

    p1 = tf.paragraphs[0]
    p1.text = "Construction sites are split across various regions. Tracking what's going on in each can be cumbersome or hard."
    p1.font.name = FONT_HEAD
    p1.font.size = Pt(18)
    p1.font.bold = True
    p1.font.color.rgb = COLOR_TEXT

    p2 = tf.add_paragraph()
    p2.text = "The construction monitoring tool that I have built is aimed at making progress tracking across various sites a little easier."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(16)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(5)

    img_dash = os.path.join(img_dir, "main_dashboard_and_uploadcreen.png")
    add_fitted_card_and_image(s2, img_dash, 1.0, 1.75, 11.333, 4.65)

    tx_bot = s2.shapes.add_textbox(Inches(1.0), Inches(6.55), Inches(11.333), Inches(0.55))
    tf_bot = tx_bot.text_frame
    tf_bot.word_wrap = True
    p3 = tf_bot.paragraphs[0]
    p3.text = "Just upload the images (or the full folder if there are many images) and get your progress summary out within minutes."
    p3.font.name = FONT_BODY
    p3.font.size = Pt(15)
    p3.font.bold = True
    p3.font.color.rgb = COLOR_TEXT
    p3.alignment = PP_ALIGN.CENTER

    # -------------------------------------------------------------------------
    # SLIDE 3: Progress Summary Outputs (Chainage Graph & Timeline Progress Bar)
    # -------------------------------------------------------------------------
    s3 = prs.slides.add_slide(blank_layout)
    add_bg(s3)

    tx3 = s3.shapes.add_textbox(Inches(1.0), Inches(0.4), Inches(11.333), Inches(1.0))
    tf3 = tx3.text_frame
    tf3.word_wrap = True
    p1 = tf3.paragraphs[0]
    p1.text = "...and get your progress summary out within minutes."
    p1.font.name = FONT_HEAD
    p1.font.size = Pt(21)
    p1.font.bold = True
    p1.font.color.rgb = COLOR_TEXT

    p2 = tf3.add_paragraph()
    p2.text = "All site data is represented in the form of a chainage graph (which can also be configured to work with any other type of graph)."
    p2.font.name = FONT_BODY
    p2.font.size = Pt(15)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(3)

    # Top: Sector Timeline Progress Bar
    img_bar = os.path.join(img_dir, "green_progress_bar.png")
    add_fitted_card_and_image(s3, img_bar, 1.0, 1.5, 11.333, 1.7)

    # Bottom: Corridor Chainage Graph Matrix
    img_chainage = os.path.join(img_dir, "chainage graph.png")
    add_fitted_card_and_image(s3, img_chainage, 1.0, 3.35, 11.333, 3.5)

    tx3_bot = s3.shapes.add_textbox(Inches(1.0), Inches(6.92), Inches(11.333), Inches(0.45))
    tf3_b = tx3_bot.text_frame
    tf3_b.word_wrap = True
    p3 = tf3_b.paragraphs[0]
    p3.text = "Milestones (Earthwork -> Substructure -> Superstructure) mapped along active physical chainage stations."
    p3.font.name = FONT_BODY
    p3.font.size = Pt(12)
    p3.font.color.rgb = COLOR_MUTED
    p3.alignment = PP_ALIGN.CENTER

    # -------------------------------------------------------------------------
    # SLIDE 4: Buildings to Infrastructure
    # -------------------------------------------------------------------------
    s4 = prs.slides.add_slide(blank_layout)
    add_bg(s4)

    # Left Column: Buildings
    tx1 = s4.shapes.add_textbox(Inches(0.9), Inches(0.45), Inches(5.5), Inches(1.15))
    tf1 = tx1.text_frame
    tf1.word_wrap = True
    p = tf1.paragraphs[0]
    p.text = "The tool was originally intended to be built to work for buildings and towers and will work straight out of the box with them."
    p.font.name = FONT_HEAD
    p.font.size = Pt(16)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    card_w4 = 5.5
    card_h4 = 4.4
    card_y4 = 1.75

    c1 = s4.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.9), Inches(card_y4), Inches(card_w4), Inches(card_h4))
    c1.fill.solid()
    c1.fill.fore_color.rgb = COLOR_CARD_BG
    c1.line.color.rgb = COLOR_BORDER
    c1.line.width = Pt(1.2)
    c1.adjustments[0] = 0.025

    img_bldg = os.path.join(img_dir, "tool_working_with_building.png")
    add_fitted_image(s4, img_bldg, 1.05, card_y4 + 0.15, 5.2, 4.1, border=True)

    cap1 = s4.shapes.add_textbox(Inches(0.9), Inches(6.3), Inches(5.5), Inches(0.6))
    tf_cap1 = cap1.text_frame
    tf_cap1.word_wrap = True
    pcap1 = tf_cap1.paragraphs[0]
    pcap1.text = "Segmenting columns, structural slabs, and construction progress floors out-of-the-box."
    pcap1.font.name = FONT_BODY
    pcap1.font.size = Pt(12)
    pcap1.font.color.rgb = COLOR_MUTED

    # Right Column: Metros & Roads
    tx2 = s4.shapes.add_textbox(Inches(6.9), Inches(0.45), Inches(5.5), Inches(1.15))
    tf2 = tx2.text_frame
    tf2.word_wrap = True
    p = tf2.paragraphs[0]
    p.text = "Over the past month I've also made the tool work effortlessly with metro projects and road projects."
    p.font.name = FONT_HEAD
    p.font.size = Pt(16)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    c2 = s4.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(6.9), Inches(card_y4), Inches(card_w4), Inches(card_h4))
    c2.fill.solid()
    c2.fill.fore_color.rgb = COLOR_CARD_BG
    c2.line.color.rgb = COLOR_BORDER
    c2.line.width = Pt(1.2)
    c2.adjustments[0] = 0.025

    img_metro = os.path.join(img_dir, "tool_working_with-metro.png")
    add_fitted_image(s4, img_metro, 7.05, card_y4 + 0.15, 5.2, 4.1, border=True)

    cap2 = s4.shapes.add_textbox(Inches(6.9), Inches(6.3), Inches(5.5), Inches(0.6))
    tf_cap2 = cap2.text_frame
    tf_cap2.word_wrap = True
    pcap2 = tf_cap2.paragraphs[0]
    pcap2.text = "Tracking civil foundations, viaduct spans, pier caps, and highway corridors."
    pcap2.font.name = FONT_BODY
    pcap2.font.size = Pt(12)
    pcap2.font.color.rgb = COLOR_MUTED

    # -------------------------------------------------------------------------
    # SLIDE 5: The Big Reality Check
    # -------------------------------------------------------------------------
    s5 = prs.slides.add_slide(blank_layout)
    add_bg(s5)

    tx5 = s5.shapes.add_textbox(Inches(0.9), Inches(0.35), Inches(11.533), Inches(1.15))
    tf5 = tx5.text_frame
    tf5.word_wrap = True
    p_head = tf5.paragraphs[0]
    p_head.text = "The Big Reality Check"
    p_head.font.name = FONT_HEAD
    p_head.font.size = Pt(24)
    p_head.font.bold = True
    p_head.font.color.rgb = COLOR_TEXT

    p_sub = tf5.add_paragraph()
    p_sub.text = "But L&T works in numerous sectors and works in vastly different types of projects ranging from airports to stadiums to powerplants and dams."
    p_sub.font.name = FONT_BODY
    p_sub.font.size = Pt(15)
    p_sub.font.bold = True
    p_sub.font.color.rgb = COLOR_MUTED
    p_sub.space_before = Pt(3)

    sectors = [
        ("Airports", os.path.join(img_dir, "L&T airport sample image.jpg")),
        ("Stadiums", os.path.join(img_dir, "L&T stadium sample imahe.jpg")),
        ("Power Plants", os.path.join(img_dir, "LTpowerplantsampleimage.jpg")),
        ("Dams", os.path.join(img_dir, "LTdam.jpg")),
    ]
    x_start = 0.9
    col_w = 2.68
    gap = 0.25
    for i, (label, path) in enumerate(sectors):
        x = x_start + i * (col_w + gap)
        add_fitted_card_and_image(s5, path, x, 1.55, col_w, 1.6)
        lbl_box = s5.shapes.add_textbox(Inches(x), Inches(3.2), Inches(col_w), Inches(0.3))
        lbl_tf = lbl_box.text_frame
        lbl_tf.word_wrap = True
        lbl_p = lbl_tf.paragraphs[0]
        lbl_p.text = label
        lbl_p.font.name = FONT_BODY
        lbl_p.font.size = Pt(11)
        lbl_p.font.bold = True
        lbl_p.font.color.rgb = COLOR_TEXT
        lbl_p.alignment = PP_ALIGN.CENTER

    tx_diff = s5.shapes.add_textbox(Inches(0.9), Inches(3.6), Inches(11.533), Inches(0.5))
    tf_diff = tx_diff.text_frame
    tf_diff.word_wrap = True
    p_d = tf_diff.paragraphs[0]
    p_d.text = "Each of these projects have a vastly different science to them, and have totally different methods of engineering that often share nothing in common with one another."
    p_d.font.name = FONT_HEAD
    p_d.font.size = Pt(15)
    p_d.font.bold = True
    p_d.font.color.rgb = COLOR_TEXT

    components = [
        ("Stadium Engineering: Bowl, tiers, pitch", os.path.join(img_dir, "components_of_a_stadium.jpg")),
        ("Power Plant: Boilers, cooling units, steam cycles", os.path.join(img_dir, "components_of_a_powerplant.jpg")),
        ("Bridge / Infrastructure: Piers, caps, launched spans", os.path.join(img_dir, "components_of_a_bridge.jpg")),
    ]
    c_w = 3.65
    c_gap = 0.29
    c_start = 0.9
    for i, (label, path) in enumerate(components):
        x = c_start + i * (c_w + c_gap)
        add_fitted_card_and_image(s5, path, x, 4.25, c_w, 2.3)
        lbl_box = s5.shapes.add_textbox(Inches(x), Inches(6.65), Inches(c_w), Inches(0.35))
        lbl_tf = lbl_box.text_frame
        lbl_tf.word_wrap = True
        lbl_p = lbl_tf.paragraphs[0]
        lbl_p.text = label
        lbl_p.font.name = FONT_BODY
        lbl_p.font.size = Pt(11)
        lbl_p.font.bold = True
        lbl_p.font.color.rgb = COLOR_MUTED
        lbl_p.alignment = PP_ALIGN.CENTER

    # -------------------------------------------------------------------------
    # SLIDE 6: Configurable For Any Project
    # -------------------------------------------------------------------------
    s6 = prs.slides.add_slide(blank_layout)
    add_bg(s6)

    tx6 = s6.shapes.add_textbox(Inches(1.0), Inches(0.45), Inches(11.333), Inches(1.15))
    tf6 = tx6.text_frame
    tf6.word_wrap = True
    p1 = tf6.paragraphs[0]
    p1.text = "Hence to make this tool truly universal, it has been made configurable, to work with any and all construction projects."
    p1.font.name = FONT_HEAD
    p1.font.size = Pt(19)
    p1.font.bold = True
    p1.font.color.rgb = COLOR_TEXT

    p2 = tf6.add_paragraph()
    p2.text = "All the user has to do is fill in the engineering details of their desired project,"
    p2.font.name = FONT_BODY
    p2.font.size = Pt(16)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(4)

    img_cfg = os.path.join(img_dir, "configuration_field.png")
    add_fitted_card_and_image(s6, img_cfg, 1.0, 1.75, 11.333, 4.65)

    tx6_bot = s6.shapes.add_textbox(Inches(1.0), Inches(6.55), Inches(11.333), Inches(0.55))
    tf6_bot = tx6_bot.text_frame
    tf6_bot.word_wrap = True
    p3 = tf6_bot.paragraphs[0]
    p3.text = "and then the project is now configured to work with whatever the engineer desires."
    p3.font.name = FONT_BODY
    p3.font.size = Pt(17)
    p3.font.bold = True
    p3.font.color.rgb = COLOR_TEXT
    p3.alignment = PP_ALIGN.CENTER

    # -------------------------------------------------------------------------
    # SLIDE 7: Universal Flexibility (Part 1: Metro & Ship - 2 per slide!)
    # -------------------------------------------------------------------------
    s7 = prs.slides.add_slide(blank_layout)
    add_bg(s7)

    tx7_top = s7.shapes.add_textbox(Inches(0.9), Inches(0.45), Inches(11.533), Inches(0.6))
    tf7_t = tx7_top.text_frame
    tf7_t.word_wrap = True
    p_lead = tf7_t.paragraphs[0]
    p_lead.text = "Here we see the tool working across totally different sectors:"
    p_lead.font.name = FONT_HEAD
    p_lead.font.size = Pt(21)
    p_lead.font.bold = True
    p_lead.font.color.rgb = COLOR_TEXT

    # Left: Metro
    tx_m = s7.shapes.add_textbox(Inches(0.9), Inches(1.15), Inches(5.5), Inches(0.55))
    tf_m = tx_m.text_frame
    tf_m.word_wrap = True
    pm = tf_m.paragraphs[0]
    pm.text = "Here we see the tool working with a metro project"
    pm.font.name = FONT_BODY
    pm.font.size = Pt(16)
    pm.font.bold = True
    pm.font.color.rgb = COLOR_TEXT

    img_metro = os.path.join(img_dir, "tool_working_with-metro.png")
    add_fitted_card_and_image(s7, img_metro, 0.9, 1.8, 5.5, 4.4)

    cap_m = s7.shapes.add_textbox(Inches(0.9), Inches(6.35), Inches(5.5), Inches(0.6))
    tf_cap_m = cap_m.text_frame
    tf_cap_m.word_wrap = True
    pcm = tf_cap_m.paragraphs[0]
    pcm.text = "Detecting viaduct girders, piers, and active construction frames against geospatial coordinates."
    pcm.font.name = FONT_BODY
    pcm.font.size = Pt(12)
    pcm.font.color.rgb = COLOR_MUTED

    # Right: Ship
    tx_s = s7.shapes.add_textbox(Inches(6.9), Inches(1.15), Inches(5.5), Inches(0.55))
    tf_s = tx_s.text_frame
    tf_s.word_wrap = True
    ps = tf_s.paragraphs[0]
    ps.text = "Over here we can see it can also detect the stages and progress of a ship being built"
    ps.font.name = FONT_BODY
    ps.font.size = Pt(16)
    ps.font.bold = True
    ps.font.color.rgb = COLOR_TEXT

    img_ship = os.path.join(img_dir, "tool_working_with_ship.png")
    add_fitted_card_and_image(s7, img_ship, 6.9, 1.8, 5.5, 4.4)

    cap_s = s7.shapes.add_textbox(Inches(6.9), Inches(6.35), Inches(5.5), Inches(0.6))
    tf_cap_s = cap_s.text_frame
    tf_cap_s.word_wrap = True
    pcs = tf_cap_s.paragraphs[0]
    pcs.text = "Tracking hull assembly, drydock progress, and deck milestones without custom re-training."
    pcs.font.name = FONT_BODY
    pcs.font.size = Pt(12)
    pcs.font.color.rgb = COLOR_MUTED

    # -------------------------------------------------------------------------
    # SLIDE 8: Universal Flexibility (Part 2: Statue & Cars - 2 per slide!)
    # -------------------------------------------------------------------------
    s8 = prs.slides.add_slide(blank_layout)
    add_bg(s8)

    tx8_top = s8.shapes.add_textbox(Inches(0.9), Inches(0.45), Inches(11.533), Inches(0.6))
    tf8_t = tx8_top.text_frame
    tf8_t.word_wrap = True
    p_lead8 = tf8_t.paragraphs[0]
    p_lead8.text = "And configured for specialized, non-traditional builds:"
    p_lead8.font.name = FONT_HEAD
    p_lead8.font.size = Pt(21)
    p_lead8.font.bold = True
    p_lead8.font.color.rgb = COLOR_TEXT

    # Left: Statue
    tx_st = s8.shapes.add_textbox(Inches(0.9), Inches(1.15), Inches(5.5), Inches(0.55))
    tf_st = tx_st.text_frame
    tf_st.word_wrap = True
    pst = tf_st.paragraphs[0]
    pst.text = "With a statue being built"
    pst.font.name = FONT_BODY
    pst.font.size = Pt(16)
    pst.font.bold = True
    pst.font.color.rgb = COLOR_TEXT

    img_statue = os.path.join(img_dir, "tool_working_with_statue.png")
    add_fitted_card_and_image(s8, img_statue, 0.9, 1.8, 5.5, 4.4)

    cap_st = s8.shapes.add_textbox(Inches(0.9), Inches(6.35), Inches(5.5), Inches(0.6))
    tf_cap_st = cap_st.text_frame
    tf_cap_st.word_wrap = True
    pcst = tf_cap_st.paragraphs[0]
    pcst.text = "Segmenting unique architectural tiers, scaffolding, and monument assembly stages."
    pcst.font.name = FONT_BODY
    pcst.font.size = Pt(12)
    pcst.font.color.rgb = COLOR_MUTED

    # Right: Cars
    tx_c = s8.shapes.add_textbox(Inches(6.9), Inches(1.15), Inches(5.5), Inches(0.55))
    tf_c = tx_c.text_frame
    tf_c.word_wrap = True
    pc = tf_c.paragraphs[0]
    pc.text = "and it can even work with cars!"
    pc.font.name = FONT_BODY
    pc.font.size = Pt(16)
    pc.font.bold = True
    pc.font.color.rgb = COLOR_TEXT

    img_car = os.path.join(img_dir, "tool_working_with_car.jpg")
    add_fitted_card_and_image(s8, img_car, 6.9, 1.8, 5.5, 4.4)

    cap_c = s8.shapes.add_textbox(Inches(6.9), Inches(6.35), Inches(5.5), Inches(0.6))
    tf_cap_c = cap_c.text_frame
    tf_cap_c.word_wrap = True
    pcc = tf_cap_c.paragraphs[0]
    pcc.text = "Identifying chassis frames, engine blocks, and sub-assemblies on an active manufacturing line."
    pcc.font.name = FONT_BODY
    pcc.font.size = Pt(12)
    pcc.font.color.rgb = COLOR_MUTED

    # -------------------------------------------------------------------------
    # SLIDE 9: Some Extra Features
    # -------------------------------------------------------------------------
    s9 = prs.slides.add_slide(blank_layout)
    add_bg(s9)

    tx9 = s9.shapes.add_textbox(Inches(1.0), Inches(0.55), Inches(11.333), Inches(0.7))
    tf9 = tx9.text_frame
    tf9.word_wrap = True
    p_head9 = tf9.paragraphs[0]
    p_head9.text = "Some Extra Features"
    p_head9.font.name = FONT_HEAD
    p_head9.font.size = Pt(26)
    p_head9.font.bold = True
    p_head9.font.color.rgb = COLOR_TEXT

    tx9_body = s9.shapes.add_textbox(Inches(1.0), Inches(1.35), Inches(11.333), Inches(1.3))
    tf9_b = tx9_body.text_frame
    tf9_b.word_wrap = True
    p_desc9 = tf9_b.paragraphs[0]
    p_desc9.text = "It can even be configured to work completely automatically, by just connecting it to your storage space (like google drive) or just typing in the camera drone's authorization key to automatically upload images to the tool as its taken to remove the need of a middle man and long waits for file transfers."
    p_desc9.font.name = FONT_BODY
    p_desc9.font.size = Pt(17)
    p_desc9.font.bold = False
    p_desc9.font.color.rgb = COLOR_TEXT

    f_cards = [
        ("Cloud Storage Sync (Google Drive)",
         "Connect your cloud folder once. The tool automatically watches for new site images, processes them in the background, and delivers updated progress summaries without any manual uploading or file sorting.",
         1.0),
        ("Direct Drone Key Authorization",
         "Type in the camera drone's authorization key. As soon as the drone captures aerial photos over the site, they are streamed straight into the tool—eliminating SD card transfers, wait times, and middlemen.",
         6.8)
    ]
    card_w = 5.5
    card_h = 3.6
    for c_title, c_text, cx in f_cards:
        card = s9.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(cx), Inches(3.0), Inches(card_w), Inches(card_h))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = COLOR_BORDER
        card.line.width = Pt(1.2)
        card.adjustments[0] = 0.025

        c_box = s9.shapes.add_textbox(Inches(cx + 0.4), Inches(3.35), Inches(card_w - 0.8), Inches(card_h - 0.7))
        c_tf = c_box.text_frame
        c_tf.word_wrap = True

        cp1 = c_tf.paragraphs[0]
        cp1.text = c_title
        cp1.font.name = FONT_HEAD
        cp1.font.size = Pt(18)
        cp1.font.bold = True
        cp1.font.color.rgb = COLOR_TEXT

        cp2 = c_tf.add_paragraph()
        cp2.text = c_text
        cp2.font.name = FONT_BODY
        cp2.font.size = Pt(15)
        cp2.font.color.rgb = COLOR_MUTED
        cp2.space_before = Pt(16)

    # -------------------------------------------------------------------------
    # SLIDE 10: Technical Details (Under The Hood)
    # -------------------------------------------------------------------------
    s10 = prs.slides.add_slide(blank_layout)
    add_bg(s10)

    tx10 = s10.shapes.add_textbox(Inches(0.8), Inches(0.35), Inches(11.733), Inches(0.9))
    tf10 = tx10.text_frame
    tf10.word_wrap = True
    p10_head = tf10.paragraphs[0]
    p10_head.text = "Under The Hood: Every Technical Detail"
    p10_head.font.name = FONT_HEAD
    p10_head.font.size = Pt(24)
    p10_head.font.bold = True
    p10_head.font.color.rgb = COLOR_TEXT

    p10_sub = tf10.add_paragraph()
    p10_sub.text = "Here is exactly how the system works behind the scenes—simple, highly structured, and without any fluff:"
    p10_sub.font.name = FONT_BODY
    p10_sub.font.size = Pt(14)
    p10_sub.font.bold = True
    p10_sub.font.color.rgb = COLOR_MUTED
    p10_sub.space_before = Pt(3)

    tech_columns = [
        ("1. The 3 AI Models Working Together", [
            ("Grounding DINO", "Takes your plain-text visual prompts (e.g. chassis frame, pier cap, engine) and scans the full image to find candidate bounding boxes."),
            ("SigLIP 2 Double-Check", "Google's vision-language model crops each box and verifies what is actually inside. It reclassifies labels or drops false positives using a strict margin threshold."),
            ("SAM 2 Segmentation", "Segment Anything 2 takes the verified boxes and paints pixel-perfect masks around every element.")
        ]),
        ("2. Active Workspace & Geo-Tracking", [
            ("Convex-Hull ROI", "Builds a boundary around the real construction zone. Ignores parked cars, distant roads, and neighbor buildings so only site work is counted."),
            ("Drone Telemetry EXIF", "Extracts GPS coordinates, flight altitude, and camera angles directly from image metadata to place shots accurately on an interactive map."),
            ("Temporal Baseline Tracking", "Compares new site captures against previous dates to highlight added, modified, or completed site elements.")
        ]),
        ("3. Sequential Milestones Engine", [
            ("User-Configured Stages", "Projects follow natural engineering sequences (e.g. Earthwork -> Substructure -> Superstructure)."),
            ("Prompt-to-Stage Mapping", "Visual prompts match directly to their parent milestone, calculating exact completion percentages automatically."),
            ("Zero Slop / User-Driven", "Nothing is hardcoded. The pipeline runs strictly on the prompts and milestone names the engineer configures.")
        ]),
        ("4. Chainage Matrix & Automation", [
            ("Corridor Chainage Graph", "Plots element detections along physical chainage stations (CH 0000 to CH 0400M) across active sectors."),
            ("Multi-Graph Flexibility", "Easily re-mapped to Gantt schedules, S-curves, or percentage bars depending on what the team wants."),
            ("Hands-Free Pipeline", "Watches Google Drive or authenticates drone camera keys to ingest, process, and report with zero human middlemen.")
        ])
    ]

    t_start = 0.8
    t_w = 2.76
    t_gap = 0.23
    t_top = 1.35
    t_h = 5.75

    for i, (col_title, items) in enumerate(tech_columns):
        cx = t_start + i * (t_w + t_gap)
        card = s10.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(cx), Inches(t_top), Inches(t_w), Inches(t_h))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = COLOR_BORDER
        card.line.width = Pt(1.2)
        card.adjustments[0] = 0.02

        c_box = s10.shapes.add_textbox(Inches(cx + 0.15), Inches(t_top + 0.18), Inches(t_w - 0.3), Inches(t_h - 0.36))
        c_tf = c_box.text_frame
        c_tf.word_wrap = True

        head_p = c_tf.paragraphs[0]
        head_p.text = col_title
        head_p.font.name = FONT_HEAD
        head_p.font.size = Pt(13)
        head_p.font.bold = True
        head_p.font.color.rgb = COLOR_TEXT

        for item_title, item_desc in items:
            ip = c_tf.add_paragraph()
            ip.text = item_title
            ip.font.name = FONT_BODY
            ip.font.size = Pt(11)
            ip.font.bold = True
            ip.font.color.rgb = COLOR_TEXT
            ip.space_before = Pt(9)

            dp = c_tf.add_paragraph()
            dp.text = item_desc
            dp.font.name = FONT_BODY
            dp.font.size = Pt(10)
            dp.font.color.rgb = COLOR_MUTED
            dp.space_before = Pt(2)

    # -------------------------------------------------------------------------
    # SLIDE 11: Closing
    # -------------------------------------------------------------------------
    s11 = prs.slides.add_slide(blank_layout)
    add_bg(s11)

    rule11 = s11.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(5.666), Inches(2.3), Inches(2.0), Inches(0.03))
    rule11.fill.solid()
    rule11.fill.fore_color.rgb = COLOR_TEXT
    rule11.line.fill.background()

    tx11 = s11.shapes.add_textbox(Inches(1.5), Inches(2.6), Inches(10.333), Inches(2.8))
    tf11 = tx11.text_frame
    tf11.word_wrap = True
    tf11.vertical_anchor = MSO_ANCHOR.MIDDLE

    p1 = tf11.paragraphs[0]
    p1.text = "THANK YOU"
    p1.font.name = FONT_HEAD
    p1.font.size = Pt(50)
    p1.font.bold = True
    p1.font.color.rgb = COLOR_TEXT
    p1.alignment = PP_ALIGN.CENTER

    p2 = tf11.add_paragraph()
    p2.text = "BY G ISHAAN"
    p2.font.name = FONT_BODY
    p2.font.size = Pt(18)
    p2.font.bold = True
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(26)
    p2.alignment = PP_ALIGN.CENTER

    prs.save(output_path)
    print(f"Presentation successfully saved to: {output_path}")

if __name__ == "__main__":
    create_presentation()
