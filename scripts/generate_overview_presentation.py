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

    COLOR_BG = RGBColor(249, 249, 247)       # Off-white #F9F9F7
    COLOR_CARD_BG = RGBColor(255, 255, 255)  # Clean white card #FFFFFF
    COLOR_TEXT = RGBColor(17, 17, 17)         # Solid black #111111
    COLOR_MUTED = RGBColor(70, 70, 70)       # Subdued dark gray
    COLOR_BORDER = RGBColor(220, 220, 215)   # Subtle light border
    FONT_FAMILY = "Segoe UI"

    def add_bg(slide):
        bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(7.5))
        bg.fill.solid()
        bg.fill.fore_color.rgb = COLOR_BG
        bg.line.fill.background()
        return bg

    def add_fitted_image(slide, img_path, left_in, top_in, max_w_in, max_h_in, border=True):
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
            rect.line.color.rgb = COLOR_BORDER
            rect.line.width = Pt(1)
        return pic

    # -------------------------------------------------------------------------
    # SLIDE 1: Cover
    # -------------------------------------------------------------------------
    s1 = prs.slides.add_slide(blank_layout)
    add_bg(s1)

    tx_box = s1.shapes.add_textbox(Inches(1.5), Inches(2.3), Inches(10.333), Inches(2.8))
    tf = tx_box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE

    p1 = tf.paragraphs[0]
    p1.text = "REMOTE CONSTRUCTION PROGRESS MONITORING"
    p1.font.name = FONT_FAMILY
    p1.font.size = Pt(40)
    p1.font.bold = True
    p1.font.color.rgb = COLOR_TEXT
    p1.alignment = PP_ALIGN.CENTER

    p2 = tf.add_paragraph()
    p2.text = "BY G ISHAAN"
    p2.font.name = FONT_FAMILY
    p2.font.size = Pt(20)
    p2.font.bold = True
    p2.font.color.rgb = COLOR_TEXT
    p2.space_before = Pt(28)
    p2.alignment = PP_ALIGN.CENTER

    # -------------------------------------------------------------------------
    # SLIDE 2: Tracking Sites Made Easy
    # -------------------------------------------------------------------------
    s2 = prs.slides.add_slide(blank_layout)
    add_bg(s2)

    # Top text
    tx_box = s2.shapes.add_textbox(Inches(1.0), Inches(0.55), Inches(11.333), Inches(1.2))
    tf = tx_box.text_frame
    tf.word_wrap = True
    p1 = tf.paragraphs[0]
    p1.text = "Construction sites are split across various regions. Tracking what's going on in each can be cumbersome or hard."
    p1.font.name = FONT_FAMILY
    p1.font.size = Pt(18)
    p1.font.bold = True
    p1.font.color.rgb = COLOR_TEXT

    p2 = tf.add_paragraph()
    p2.text = "The construction monitoring tool that I have built is aimed at making progress tracking across various sites a little easier."
    p2.font.name = FONT_FAMILY
    p2.font.size = Pt(17)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(6)

    # Image
    img_dash = os.path.join(img_dir, "main_dashboard_and_uploadcreen.png")
    add_fitted_image(s2, img_dash, 1.0, 1.85, 11.333, 4.45)

    # Bottom text
    tx_box = s2.shapes.add_textbox(Inches(1.0), Inches(6.45), Inches(11.333), Inches(0.7))
    tf = tx_box.text_frame
    tf.word_wrap = True
    p3 = tf.paragraphs[0]
    p3.text = "Just upload the images (or the full folder if there are many images) and get your progress summary out within minutes."
    p3.font.name = FONT_FAMILY
    p3.font.size = Pt(16)
    p3.font.bold = True
    p3.font.color.rgb = COLOR_TEXT
    p3.alignment = PP_ALIGN.CENTER

    # -------------------------------------------------------------------------
    # SLIDE 3: Buildings to Infrastructure
    # -------------------------------------------------------------------------
    s3 = prs.slides.add_slide(blank_layout)
    add_bg(s3)

    # Col 1: Buildings & Towers
    tx1 = s3.shapes.add_textbox(Inches(0.8), Inches(0.6), Inches(5.6), Inches(1.1))
    tf1 = tx1.text_frame
    tf1.word_wrap = True
    p = tf1.paragraphs[0]
    p.text = "The tool was originally intended to be built to work for buildings and towers and will work straight out of the box with them."
    p.font.name = FONT_FAMILY
    p.font.size = Pt(16)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    img_bldg = os.path.join(img_dir, "tool_working_with_building.png")
    add_fitted_image(s3, img_bldg, 0.8, 1.85, 5.6, 5.0)

    # Col 2: Metro & Roads
    tx2 = s3.shapes.add_textbox(Inches(6.9), Inches(0.6), Inches(5.6), Inches(1.1))
    tf2 = tx2.text_frame
    tf2.word_wrap = True
    p = tf2.paragraphs[0]
    p.text = "Over the past month I've also made the tool work effortlessly with metro projects and road projects."
    p.font.name = FONT_FAMILY
    p.font.size = Pt(16)
    p.font.bold = True
    p.font.color.rgb = COLOR_TEXT

    img_metro = os.path.join(img_dir, "tool_working_with_metro.png")
    add_fitted_image(s3, img_metro, 6.9, 1.85, 5.6, 5.0)

    # -------------------------------------------------------------------------
    # SLIDE 4: The Big Reality Check
    # -------------------------------------------------------------------------
    s4 = prs.slides.add_slide(blank_layout)
    add_bg(s4)

    # Header & Statement 1
    tx = s4.shapes.add_textbox(Inches(0.8), Inches(0.4), Inches(11.733), Inches(1.15))
    tf = tx.text_frame
    tf.word_wrap = True
    p_head = tf.paragraphs[0]
    p_head.text = "The Big Reality Check"
    p_head.font.name = FONT_FAMILY
    p_head.font.size = Pt(24)
    p_head.font.bold = True
    p_head.font.color.rgb = COLOR_TEXT

    p_sub = tf.add_paragraph()
    p_sub.text = "But L&T works in numerous sectors and works in vastly different types of projects ranging from airports to stadiums to powerplants and dams."
    p_sub.font.name = FONT_FAMILY
    p_sub.font.size = Pt(15)
    p_sub.font.bold = True
    p_sub.font.color.rgb = COLOR_MUTED
    p_sub.space_before = Pt(4)

    # 4 photos across
    sectors = [
        ("Airports", os.path.join(img_dir, "L&T airport sample image.jpg")),
        ("Stadiums", os.path.join(img_dir, "L&T stadium sample imahe.jpg")),
        ("Power Plants", os.path.join(img_dir, "LTpowerplantsampleimage.jpg")),
        ("Dams", os.path.join(img_dir, "LTdam.jpg")),
    ]
    x_start = 0.8
    col_w = 2.75
    gap = 0.24
    for i, (label, path) in enumerate(sectors):
        x = x_start + i * (col_w + gap)
        add_fitted_image(s4, path, x, 1.6, col_w, 1.65)
        # Label below
        lbl_box = s4.shapes.add_textbox(Inches(x), Inches(3.28), Inches(col_w), Inches(0.35))
        lbl_tf = lbl_box.text_frame
        lbl_tf.word_wrap = True
        lbl_p = lbl_tf.paragraphs[0]
        lbl_p.text = label
        lbl_p.font.name = FONT_FAMILY
        lbl_p.font.size = Pt(12)
        lbl_p.font.bold = True
        lbl_p.font.color.rgb = COLOR_TEXT
        lbl_p.alignment = PP_ALIGN.CENTER

    # Statement 2: totally different science
    tx_diff = s4.shapes.add_textbox(Inches(0.8), Inches(3.7), Inches(11.733), Inches(0.55))
    tf_diff = tx_diff.text_frame
    tf_diff.word_wrap = True
    p_d = tf_diff.paragraphs[0]
    p_d.text = "Each of these projects have a vastly different science to them, and have totally different methods of engineering that often share nothing in common with one another."
    p_d.font.name = FONT_FAMILY
    p_d.font.size = Pt(15)
    p_d.font.bold = True
    p_d.font.color.rgb = COLOR_TEXT

    # 3 component diagrams showing different methods
    components = [
        ("Stadium Engineering: Bowl, tiers, pitch", os.path.join(img_dir, "components_of_a_stadium.jpg")),
        ("Power Plant: Boilers, cooling units, steam cycles", os.path.join(img_dir, "components_of_a_powerplant.jpg")),
        ("Bridge / Infrastructure: Piers, caps, launched spans", os.path.join(img_dir, "components_of_a_bridge.jpg")),
    ]
    c_w = 3.75
    c_gap = 0.24
    c_start = 0.8
    for i, (label, path) in enumerate(components):
        x = c_start + i * (c_w + c_gap)
        add_fitted_image(s4, path, x, 4.35, c_w, 2.3)
        lbl_box = s4.shapes.add_textbox(Inches(x), Inches(6.72), Inches(c_w), Inches(0.4))
        lbl_tf = lbl_box.text_frame
        lbl_tf.word_wrap = True
        lbl_p = lbl_tf.paragraphs[0]
        lbl_p.text = label
        lbl_p.font.name = FONT_FAMILY
        lbl_p.font.size = Pt(11)
        lbl_p.font.bold = True
        lbl_p.font.color.rgb = COLOR_MUTED
        lbl_p.alignment = PP_ALIGN.CENTER

    # -------------------------------------------------------------------------
    # SLIDE 5: Configurable For Any Project
    # -------------------------------------------------------------------------
    s5 = prs.slides.add_slide(blank_layout)
    add_bg(s5)

    tx5 = s5.shapes.add_textbox(Inches(1.0), Inches(0.5), Inches(11.333), Inches(1.2))
    tf5 = tx5.text_frame
    tf5.word_wrap = True
    p1 = tf5.paragraphs[0]
    p1.text = "Hence to make this tool truly universal, it has been made configurable, to work with any and all construction projects."
    p1.font.name = FONT_FAMILY
    p1.font.size = Pt(18)
    p1.font.bold = True
    p1.font.color.rgb = COLOR_TEXT

    p2 = tf5.add_paragraph()
    p2.text = "All the user has to do is fill in the engineering details of their desired project,"
    p2.font.name = FONT_FAMILY
    p2.font.size = Pt(16)
    p2.font.color.rgb = COLOR_MUTED
    p2.space_before = Pt(4)

    # Configuration Field screenshot
    img_cfg = os.path.join(img_dir, "configuration_field.png")
    add_fitted_image(s5, img_cfg, 1.0, 1.8, 11.333, 4.5)

    tx5_bot = s5.shapes.add_textbox(Inches(1.0), Inches(6.45), Inches(11.333), Inches(0.6))
    tf5_bot = tx5_bot.text_frame
    tf5_bot.word_wrap = True
    p3 = tf5_bot.paragraphs[0]
    p3.text = "and then the project is now configured to work with whatever the engineer desires."
    p3.font.name = FONT_FAMILY
    p3.font.size = Pt(18)
    p3.font.bold = True
    p3.font.color.rgb = COLOR_TEXT
    p3.alignment = PP_ALIGN.CENTER

    # -------------------------------------------------------------------------
    # SLIDE 6: Multi-Project Showcase Grid
    # -------------------------------------------------------------------------
    s6 = prs.slides.add_slide(blank_layout)
    add_bg(s6)

    grid = [
        ("Here we see the tool working with a metro project", os.path.join(img_dir, "tool_working_with_metro.png"), 0.8, 0.5),
        ("Over here we can see it can also detect the stages and progress of a ship being built", os.path.join(img_dir, "tool_working_with_ship.png"), 6.9, 0.5),
        ("With a statue being built", os.path.join(img_dir, "tool_working_with_statue.png"), 0.8, 3.9),
        ("And it can even be configured to work with cars!", os.path.join(img_dir, "tool_working_with_car.jpg"), 6.9, 3.9),
    ]

    panel_w = 5.6
    panel_h = 2.45
    for title, path, px, py in grid:
        # Title
        tbox = s6.shapes.add_textbox(Inches(px), Inches(py), Inches(panel_w), Inches(0.45))
        ttf = tbox.text_frame
        ttf.word_wrap = True
        tp = ttf.paragraphs[0]
        tp.text = title
        tp.font.name = FONT_FAMILY
        tp.font.size = Pt(13)
        tp.font.bold = True
        tp.font.color.rgb = COLOR_TEXT

        # Image
        add_fitted_image(s6, path, px, py + 0.45, panel_w, panel_h)

    # -------------------------------------------------------------------------
    # SLIDE 7: Some Extra Features
    # -------------------------------------------------------------------------
    s7 = prs.slides.add_slide(blank_layout)
    add_bg(s7)

    tx7 = s7.shapes.add_textbox(Inches(1.0), Inches(0.7), Inches(11.333), Inches(0.8))
    tf7 = tx7.text_frame
    tf7.word_wrap = True
    p_head = tf7.paragraphs[0]
    p_head.text = "Some Extra Features"
    p_head.font.name = FONT_FAMILY
    p_head.font.size = Pt(28)
    p_head.font.bold = True
    p_head.font.color.rgb = COLOR_TEXT

    tx7_body = s7.shapes.add_textbox(Inches(1.0), Inches(1.6), Inches(11.333), Inches(1.3))
    tf7_b = tx7_body.text_frame
    tf7_b.word_wrap = True
    p_desc = tf7_b.paragraphs[0]
    p_desc.text = "It can even be configured to work completely automatically, by just connecting it to your storage space (like google drive) or just typing in the camera drone's authorization key to automatically upload images to the tool as its taken to remove the need of a middle man and long waits for file transfers."
    p_desc.font.name = FONT_FAMILY
    p_desc.font.size = Pt(17)
    p_desc.font.bold = False
    p_desc.font.color.rgb = COLOR_TEXT

    # Two large clean feature cards below
    cards = [
        ("Cloud Storage Sync (Google Drive)",
         "Connect your cloud folder once. The tool automatically watches for new site images, processes them, and delivers updated progress summaries without any manual uploading.",
         1.0),
        ("Direct Drone Key Authorization",
         "Type in the camera drone's authorization key. As soon as the drone captures aerial photos over the site, they are streamed straight into the system—eliminating SD card transfers, wait times, and middlemen.",
         6.8)
    ]
    card_w = 5.5
    card_h = 3.4
    for c_title, c_text, cx in cards:
        # Card shape
        card_rect = s7.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(cx), Inches(3.2), Inches(card_w), Inches(card_h))
        card_rect.fill.solid()
        card_rect.fill.fore_color.rgb = COLOR_CARD_BG
        card_rect.line.color.rgb = COLOR_BORDER
        card_rect.line.width = Pt(1.5)

        # Card text
        c_box = s7.shapes.add_textbox(Inches(cx + 0.35), Inches(3.55), Inches(card_w - 0.7), Inches(card_h - 0.7))
        c_tf = c_box.text_frame
        c_tf.word_wrap = True

        cp1 = c_tf.paragraphs[0]
        cp1.text = c_title
        cp1.font.name = FONT_FAMILY
        cp1.font.size = Pt(18)
        cp1.font.bold = True
        cp1.font.color.rgb = COLOR_TEXT

        cp2 = c_tf.add_paragraph()
        cp2.text = c_text
        cp2.font.name = FONT_FAMILY
        cp2.font.size = Pt(15)
        cp2.font.color.rgb = COLOR_MUTED
        cp2.space_before = Pt(14)

    # -------------------------------------------------------------------------
    # SLIDE 8: Closing
    # -------------------------------------------------------------------------
    s8 = prs.slides.add_slide(blank_layout)
    add_bg(s8)

    tx8 = s8.shapes.add_textbox(Inches(1.5), Inches(2.3), Inches(10.333), Inches(2.8))
    tf8 = tx8.text_frame
    tf8.word_wrap = True
    tf8.vertical_anchor = MSO_ANCHOR.MIDDLE

    p1 = tf8.paragraphs[0]
    p1.text = "THANK YOU"
    p1.font.name = FONT_FAMILY
    p1.font.size = Pt(52)
    p1.font.bold = True
    p1.font.color.rgb = COLOR_TEXT
    p1.alignment = PP_ALIGN.CENTER

    p2 = tf8.add_paragraph()
    p2.text = "BY G ISHAAN"
    p2.font.name = FONT_FAMILY
    p2.font.size = Pt(20)
    p2.font.bold = True
    p2.font.color.rgb = COLOR_TEXT
    p2.space_before = Pt(26)
    p2.alignment = PP_ALIGN.CENTER

    prs.save(output_path)
    print(f"Presentation successfully saved to: {output_path}")

if __name__ == "__main__":
    create_presentation()
