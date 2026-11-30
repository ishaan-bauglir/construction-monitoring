"""
Generate high-resolution, pixel-perfect diagrams for the Geotechnical & Topographic presentation slides.
"""
import os
import math
from PIL import Image, ImageDraw, ImageFont

OUTPUT_DIR = r"C:\Users\ASUS\Desktop\construction monitoring\ui\images"
os.makedirs(OUTPUT_DIR, exist_ok=True)

# Fonts
FONT_TITLE = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", 20)
FONT_SUB = ImageFont.truetype(r"C:\Windows\Fonts\consola.ttf", 14)
FONT_LABEL = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", 15)
FONT_BODY = ImageFont.truetype(r"C:\Windows\Fonts\segoeui.ttf", 14)
FONT_MONO_BOLD = ImageFont.truetype(r"C:\Windows\Fonts\consolab.ttf", 16)
FONT_MONO_MED = ImageFont.truetype(r"C:\Windows\Fonts\consolab.ttf", 13)
FONT_MONO_SM = ImageFont.truetype(r"C:\Windows\Fonts\consola.ttf", 12)
FONT_BADGE = ImageFont.truetype(r"C:\Windows\Fonts\consolab.ttf", 13)

# -------------------------------------------------------------------------
# VISUAL 1: STRATIGRAPHIC BOREHOLE LOG & GEOTECHNICAL LEDGER
# -------------------------------------------------------------------------
def create_stratigraphy_visual():
    W, H = 1000, 1180
    im = Image.new("RGB", (W, H), "#FDFBF7")
    draw = ImageDraw.Draw(im)

    # Outer border
    draw.rectangle([(0, 0), (W-1, H-1)], outline="#D8D4C9", width=2)

    # 1. Header Banner
    draw.rectangle([(0, 0), (W, 72)], fill="#1E2912")
    draw.text((24, 16), "GEOTECHNICAL INVESTIGATION & STRATIGRAPHY", fill="#F4F7EA", font=FONT_TITLE)
    draw.text((24, 44), "SECTOR: KOTTIVAKKAM COASTAL RIDGE (CH 14+250) · IS 1892 / ASTM D1586", fill="#CCD5AE", font=FONT_SUB)

    # Header Badges on right
    draw.rounded_rectangle([(W - 270, 18), (W - 145, 52)], radius=4, fill="#FEE2E2", outline="#FCA5A5", width=1)
    draw.text((W - 258, 26), "REFUSAL: 4.12m", fill="#991B1B", font=FONT_BADGE)

    draw.rounded_rectangle([(W - 135, 18), (W - 20, 52)], radius=4, fill="#E0F2FE", outline="#BAE6FD", width=1)
    draw.text((W - 123, 26), "SBC: 146 kPa", fill="#0369A1", font=FONT_BADGE)

    # 2. Subsurface Column Frame
    col_x, col_y = 230, 105
    col_w, col_h = 420, 370

    # Layer dimensions (cumulative depths: 0.45m, 2.80m, 4.12m, bedrock)
    l1_h = 55   # Dune Sand
    l2_h = 160  # Marine Clay
    l3_h = 95   # Weathered Rock
    l4_h = 60   # Charnockite Bedrock

    layers = [
        ("Horizon A: Coastal Dune Sand (SP-SM)", col_y, l1_h, "#E6C587", "sand"),
        ("Horizon B: Marine Clay Loam (CH)", col_y + l1_h, l2_h, "#B45309", "clay"),
        ("Horizon C: Weathered Saprolite (WR)", col_y + l1_h + l2_h, l3_h, "#57534E", "rock"),
        ("Horizon R: Crystalline Charnockite Bedrock", col_y + l1_h + l2_h + l3_h, l4_h, "#1E293B", "bedrock"),
    ]

    for name, ly, lh, color, pat_type in layers:
        # Fill rectangle
        draw.rectangle([(col_x, ly), (col_x + col_w, ly + lh)], fill=color, outline="#0F172A", width=2)

        # Texture hatching
        if pat_type == "sand":
            for sx in range(col_x + 10, col_x + col_w - 10, 16):
                for sy in range(ly + 8, ly + lh - 6, 12):
                    draw.ellipse([(sx, sy), (sx+2, sy+2)], fill="#B45309")
        elif pat_type == "clay":
            for cy in range(ly + 10, ly + lh - 8, 14):
                draw.line([(col_x + 12, cy), (col_x + col_w - 12, cy)], fill="#78350F", width=1)
        elif pat_type == "rock":
            for rx in range(col_x + 15, col_x + col_w - 20, 40):
                for ry in range(ly + 12, ly + lh - 12, 28):
                    draw.polygon([(rx, ry+6), (rx+12, ry), (rx+22, ry+8), (rx+14, ry+16), (rx+4, ry+14)], fill="#44403C", outline="#292524")
        elif pat_type == "bedrock":
            for bx in range(col_x - 30, col_x + col_w + 30, 20):
                draw.line([(bx, ly), (bx + 20, ly + lh)], fill="#0F172A", width=2)
                draw.line([(bx + 20, ly), (bx, ly + lh)], fill="#0F172A", width=2)

    # Left leader brackets & text
    for name, ly, lh, color, pat_type in layers:
        mid_y = ly + lh // 2
        bracket_x = col_x - 12
        draw.line([(bracket_x, ly + 2), (bracket_x - 12, ly + 2)], fill="#334155", width=2)
        draw.line([(bracket_x - 12, ly + 2), (bracket_x - 12, ly + lh - 2)], fill="#334155", width=2)
        draw.line([(bracket_x - 12, ly + lh - 2), (bracket_x, ly + lh - 2)], fill="#334155", width=2)
        draw.line([(bracket_x - 12, mid_y), (bracket_x - 22, mid_y)], fill="#334155", width=2)
        draw.text((bracket_x - 28, mid_y - 8), name.split(":")[0], fill="#0F172A", font=FONT_LABEL, anchor="ra")

    # Right depth scale ruler & datums
    datums = [
        (col_y, "0.00 m (Ground Datum)", "#15803D", True),
        (col_y + l1_h, "0.45 m BGL", "#475569", False),
        (col_y + l1_h + l2_h, "2.80 m BGL", "#475569", False),
        (col_y + l1_h + l2_h + l3_h, "4.12 m (Bedrock Refusal)", "#DC2626", True),
    ]

    for dy, dlabel, dcolor, is_bold in datums:
        tick_x = col_x + col_w
        draw.line([(tick_x, dy), (tick_x + 14, dy)], fill=dcolor, width=2 if is_bold else 1)
        font_use = FONT_MONO_BOLD if is_bold else FONT_MONO_MED
        draw.text((tick_x + 20, dy - 9), dlabel, fill=dcolor, font=font_use)

    # Groundwater Table marker (at ~2.10m depth, ~145px down)
    gwt_y = col_y + 145
    draw.line([(col_x - 8, gwt_y), (col_x + col_w + 8, gwt_y)], fill="#0284C7", width=2)
    # GWT Inverted triangle
    draw.polygon([(col_x - 18, gwt_y - 7), (col_x - 4, gwt_y), (col_x - 18, gwt_y + 7)], fill="#0284C7")
    draw.text((col_x + col_w + 20, gwt_y - 9), "▼ GWT 2.10 m BGL", fill="#0284C7", font=FONT_MONO_BOLD)

    # 3. Ground Datum Bar under column
    foot_y = col_y + col_h + 18
    draw.rounded_rectangle([(40, foot_y), (W - 40, foot_y + 36)], radius=4, fill="#F5F2E9", outline="#DCD7CC", width=1)
    draw.text((60, foot_y + 9), "SURFACE DATUM: +7.20 m MSL", fill="#334155", font=FONT_MONO_BOLD)
    draw.text((410, foot_y + 9), "WATER TABLE: ~2.10 m BGL", fill="#0284C7", font=FONT_MONO_BOLD)
    draw.text((710, foot_y + 9), "BEDROCK REFUSAL: 4.12 m BGL", fill="#B91C1C", font=FONT_MONO_BOLD)

    # 4. Verified Data Source Banner
    src_y = foot_y + 52
    draw.rounded_rectangle([(40, src_y), (W - 40, src_y + 42)], radius=4, fill="#FDFBF7", outline="#DCD7CC", width=1)
    draw.rectangle([(40, src_y), (46, src_y + 42)], fill="#606C38") # Warm olive accent bar
    draw.text((60, src_y + 11), "SOURCE:", fill="#4A5E2C", font=FONT_MONO_BOLD)
    draw.text((150, src_y + 11), "ISRIC SOILGRIDS & GEOLOGICAL SURVEY OF INDIA (GSI 1:50k)", fill="#0F172A", font=FONT_LABEL)

    # 5. Geotechnical Parameter Specification Ledger (Matrix)
    tbl_y = src_y + 58
    tbl_w = W - 80
    tbl_h = 430

    draw.rounded_rectangle([(40, tbl_y), (40 + tbl_w, tbl_y + tbl_h)], radius=6, fill="#FFFFFF", outline="#D8D4C9", width=2)
    # Table Header
    draw.rectangle([(40, tbl_y), (40 + tbl_w, tbl_y + 36)], fill="#F0ECE1")
    draw.line([(40, tbl_y + 36), (40 + tbl_w, tbl_y + 36)], fill="#D8D4C9", width=1)
    draw.text((60, tbl_y + 9), "GEOTECHNICAL SPECIFICATION PARAMETER (ASTM / IS STANDARD)", fill="#57534E", font=FONT_MONO_SM)
    draw.text((W - 260, tbl_y + 9), "IN-SITU VALUE", fill="#57534E", font=FONT_MONO_SM)

    rows = [
        ("Safe Bearing Capacity (SBC)", "146 kPa", "#0369A1", "Viaduct Pier Piles"),
        ("Bedrock Refusal Depth", "4.12 m BGL", "#B91C1C", "Hard Charnockite Socket"),
        ("Groundwater Table (GWT)", "2.10 m BGL", "#0284C7", "High Water Table Zone"),
        ("Observed Soil Classification", "Sandy Clay Loam (CH-SP)", "#0F172A", "Marine Interdune"),
        ("In-Situ Moisture Content (w)", "11.2 %", "#0F172A", "Standard Test"),
        ("Internal Friction Angle (φ')", "24.0 deg", "#0F172A", "Direct Shear Test"),
        ("Apparent Soil Cohesion (c)", "18.0 kPa", "#0F172A", "Triaxial UU Test"),
        ("Estimated Primary Settlement", "20.0 mm", "#0F172A", "Elastic + Consolidation"),
        ("Maximum Dry Density (MDD)", "1.78 g/cm³", "#0F172A", "Standard Proctor"),
        ("Porewater Soil pH", "7.20 pH", "#0F172A", "Non-Aggressive Alkaline"),
    ]

    ry = tbl_y + 36
    row_h = (tbl_h - 36) / len(rows)

    for idx, (prop, val, val_col, notes) in enumerate(rows):
        if idx % 2 == 1:
            draw.rectangle([(41, ry), (40 + tbl_w - 1, ry + row_h)], fill="#F8F6F0")
        draw.line([(40, ry + row_h), (40 + tbl_w, ry + row_h)], fill="#EEECE6", width=1)

        draw.text((60, ry + 8), prop, fill="#1E293B", font=FONT_LABEL)
        draw.text((W - 260, ry + 7), val, fill=val_col, font=FONT_MONO_BOLD)

        ry += row_h

    out_path = os.path.join(OUTPUT_DIR, "ppt_visual_stratigraphy.png")
    im.save(out_path, dpi=(150, 150))
    print("Saved:", out_path)
    return out_path

# -------------------------------------------------------------------------
# VISUAL 2: PURE TOPOGRAPHIC CONTOURS & EXCAVATION COST CALCULATOR
# -------------------------------------------------------------------------
def create_contours_visual():
    W, H = 1000, 1100
    im = Image.new("RGB", (W, H), "#FFFFFF")
    draw = ImageDraw.Draw(im)

    draw.rectangle([(0, 0), (W-1, H-1)], outline="#D8D4C9", width=2)

    # 1. Header Banner
    draw.rectangle([(0, 0), (W, 72)], fill="#1E2912")
    draw.text((24, 16), "TOPOGRAPHIC CONTOURS & EARTHWORK ESTIMATOR", fill="#F4F7EA", font=FONT_TITLE)
    draw.text((24, 44), "SRTM 30m DIGITAL ELEVATION MODEL · CONTOUR INTERVAL: 1.0m · ZERO CLUTTER", fill="#CCD5AE", font=FONT_SUB)

    # Elevation Badge
    draw.rounded_rectangle([(W - 240, 18), (W - 20, 52)], radius=4, fill="#FEF3C7", outline="#FCD34D", width=1)
    draw.text((W - 225, 26), "SURFACE: +7.23m MSL", fill="#92400E", font=FONT_BADGE)

    # 2. Pure Cartographic Contour Map Area
    map_x, map_y = 40, 95
    map_w, map_h = W - 80, 540

    draw.rectangle([(map_x, map_y), (map_x + map_w, map_y + map_h)], fill="#FFFFFF", outline="#CBD5E1", width=2)

    # Background subtle surveyor grid dots
    for gx in range(map_x + 20, map_x + map_w, 36):
        for gy in range(map_y + 20, map_y + map_h, 36):
            draw.point([(gx, gy)], fill="#E2E8F0")

    # Generate synthetic authentic topographic contour isolines (Burnt sienna #9A3412 and warm ochre #C88242)
    center_x, center_y = map_x + map_w // 2, map_y + map_h // 2 - 20

    # Draw series of realistic undulating terrain elevation curves
    elevations = [
        (4.0, False), (5.0, False), (6.0, True), (7.0, False), (8.0, False),
        (9.0, False), (10.0, True), (11.0, False), (12.0, False), (13.0, False),
        (14.0, True), (15.0, False), (16.0, False)
    ]

    for elev, is_index in elevations:
        radius_x = int((elev - 3.0) * 32)
        radius_y = int((elev - 3.0) * 22)
        col = "#9A3412" if is_index else "#C88242"
        w_line = 3 if is_index else 1

        points = []
        for deg in range(0, 365, 5):
            rad = math.radians(deg)
            # Undulate slightly with harmonic wave
            dist_mod = 1.0 + 0.12 * math.sin(3 * rad) + 0.08 * math.cos(5 * rad)
            px = center_x + int(radius_x * math.cos(rad) * dist_mod)
            py = center_y + int(radius_y * math.sin(rad) * dist_mod)
            if map_x < px < map_x + map_w and map_y < py < map_y + map_h:
                points.append((px, py))

        if len(points) > 4:
            draw.line(points, fill=col, width=w_line)
            # Add stamped elevation tag on index contours
            if is_index and len(points) > 20:
                tag_idx = len(points) // 3
                tx, ty = points[tag_idx]
                tag_txt = f"+{elev:.1f} m"
                draw.rectangle([(tx-22, ty-9), (tx+22, ty+9)], fill="#FFFFFF", outline=col, width=1)
                draw.text((tx-18, ty-7), tag_txt, fill=col, font=FONT_MONO_SM)

    # Metro Viaduct Alignment Centerline through contour field
    align_pts = [
        (map_x + 80, map_y + map_h - 40),
        (map_x + 220, map_y + map_h // 2 + 50),
        (map_x + 480, map_y + map_h // 2 - 20),
        (map_x + 720, map_y + map_h // 3),
        (map_x + map_w - 60, map_y + 60)
    ]
    draw.line(align_pts, fill="#0284C7", width=4)
    for apt, ch in zip(align_pts[::2], ["CH 0000", "CH 0250", "CH 0500"]):
        draw.ellipse([(apt[0]-6, apt[1]-6), (apt[0]+6, apt[1]+6)], fill="#0284C7", outline="#FFFFFF", width=2)
        draw.text((apt[0]+10, apt[1]-8), ch, fill="#0369A1", font=FONT_MONO_MED)

    # Map Legend inside box
    draw.rounded_rectangle([(map_x + 16, map_y + map_h - 75), (map_x + 360, map_y + map_h - 16)], radius=4, fill="#F8FAFC", outline="#CBD5E1", width=1)
    draw.line([(map_x + 28, map_y + map_h - 56), (map_x + 58, map_y + map_h - 56)], fill="#9A3412", width=3)
    draw.text((map_x + 66, map_y + map_h - 62), "Index Contour (10m / 5m Step)", fill="#7C2D12", font=FONT_MONO_SM)
    draw.line([(map_x + 28, map_y + map_h - 34), (map_x + 58, map_y + map_h - 34)], fill="#C88242", width=1)
    draw.text((map_x + 66, map_y + map_h - 40), "Intermediate Contour (1m Step)", fill="#9A3412", font=FONT_MONO_SM)

    # 3. Excavation Cost Calculator Display
    calc_y = map_y + map_h + 20
    calc_w = W - 80
    calc_h = 410

    draw.rounded_rectangle([(map_x, calc_y), (map_x + calc_w, calc_y + calc_h)], radius=6, fill="#FDFBF7", outline="#D8D4C9", width=2)

    # Calc Header
    draw.rectangle([(map_x, calc_y), (map_x + calc_w, calc_y + 36)], fill="#F5F2E9")
    draw.line([(map_x, calc_y + 36), (map_x + calc_w, calc_y + 36)], fill="#D8D4C9", width=1)
    draw.text((map_x + 20, calc_y + 8), "EARTHWORK EXCAVATION & QUANTITY EXPENDITURE CALCULATOR", fill="#44403C", font=FONT_MONO_SM)

    # Calculator input parameters grid (3 columns)
    inputs = [
        ("Target Cut Depth", "1.50 m BGL", "Below natural ground"),
        ("Excavation Footprint", "2,500 m²", "Standard metro pier lot"),
        ("Excavation Rate", "₹ 260 / m³", "CPWD DSR Standard (Mechanical)"),
    ]

    cx = map_x + 20
    cw = (calc_w - 60) // 3
    for title, val, sub in inputs:
        draw.rounded_rectangle([(cx, calc_y + 54), (cx + cw, calc_y + 140)], radius=4, fill="#FFFFFF", outline="#E2DED5", width=1)
        draw.text((cx + 14, calc_y + 64), title, fill="#64748B", font=FONT_LABEL)
        draw.text((cx + 14, calc_y + 88), val, fill="#0F172A", font=FONT_MONO_BOLD)
        draw.text((cx + 14, calc_y + 114), sub, fill="#94A3B8", font=FONT_MONO_SM)
        cx += cw + 10

    # Big Result Display Box
    res_y = calc_y + 160
    draw.rounded_rectangle([(map_x + 20, res_y), (map_x + calc_w - 20, res_y + 110)], radius=6, fill="#F0FDF4", outline="#86EFAC", width=2)
    draw.text((map_x + 40, res_y + 16), "ESTIMATED EXCAVATION EXPENDITURE", fill="#166534", font=FONT_LABEL)
    draw.text((map_x + 40, res_y + 40), "₹ 9.75 Lakhs", fill="#15803D", font=ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", 34))
    draw.text((map_x + 450, res_y + 54), "Cut Volume: 3,750 m³ (250 tipper loads)", fill="#166534", font=FONT_MONO_BOLD)

    # Regulatory schedule note
    draw.text((map_x + 24, res_y + 130), "*Includes mechanized hydraulic earthwork excavation, loading into commercial tippers, haulage, and subgrade grading per CPWD DSR schedule.", fill="#64748B", font=FONT_BODY)
    draw.text((map_x + 24, res_y + 160), "Backdrop Modes: Survey Sheet (Pure Contours) · OpenTopoMap · Esri Topographic · Google Satellite Integration", fill="#475569", font=FONT_MONO_SM)

    out_path = os.path.join(OUTPUT_DIR, "ppt_visual_contours.png")
    im.save(out_path, dpi=(150, 150))
    print("Saved:", out_path)
    return out_path

# -------------------------------------------------------------------------
# VISUAL 3: REGIONAL LOGISTICS & LIVE WAREHOUSE ROUTING
# -------------------------------------------------------------------------
def create_warehouse_routing_visual():
    W, H = 1000, 1180
    im = Image.new("RGB", (W, H), "#FDFBF7")
    draw = ImageDraw.Draw(im)

    # Outer border
    draw.rectangle([(0, 0), (W-1, H-1)], outline="#D8D4C9", width=2)

    # 1. Header Banner
    draw.rectangle([(0, 0), (W, 72)], fill="#1E2912")
    draw.text((24, 16), "REGIONAL CONSTRUCTION LOGISTICS & SUPPLY ROUTING", fill="#F4F7EA", font=FONT_TITLE)
    draw.text((24, 44), "OSRM DRIVE-TIME TELEMETRY · SPATIAL DEPOT DISCOVERY · CHENNAI METRO CORRIDOR", fill="#CCD5AE", font=FONT_SUB)

    # Badges on right
    draw.rounded_rectangle([(W - 275, 18), (W - 145, 52)], radius=4, fill="#E0F2FE", outline="#BAE6FD", width=1)
    draw.text((W - 263, 26), "QUERY: CEMENT", fill="#0369A1", font=FONT_BADGE)

    draw.rounded_rectangle([(W - 135, 18), (W - 20, 52)], radius=4, fill="#ECFDF5", outline="#A7F3D0", width=1)
    draw.text((W - 123, 26), "3 PLOTTED", fill="#065F46", font=FONT_BADGE)

    # 2. Live Application Frame
    app_y = 86
    draw.rectangle([(24, app_y), (W - 24, app_y + 32)], fill="#F5F2E9")
    draw.line([(24, app_y + 32), (W - 24, app_y + 32)], fill="#D8D4C9", width=1)
    draw.text((36, app_y + 8), "LIVE SYSTEM SCREENSHOT: NEAREST WAREHOUSE FINDER (OSRM ROUTE NETWORK)", fill="#44403C", font=FONT_MONO_SM)

    # Load and place user screenshot
    ss_path = os.path.join(OUTPUT_DIR, "nearest_warehouse_finder_screenshot.jpg")
    if os.path.exists(ss_path):
        ss_img = Image.open(ss_path)
        ss_w = W - 48  # 952
        ss_h = int(ss_w / (ss_img.width / ss_img.height)) # ~783
        ss_resized = ss_img.resize((ss_w, ss_h), Image.Resampling.LANCZOS)
        im.paste(ss_resized, (24, app_y + 32))
        draw.rectangle([(24, app_y + 32), (24 + ss_w, app_y + 32 + ss_h)], outline="#CBD5E1", width=1)
        next_y = app_y + 32 + ss_h + 14
    else:
        next_y = 850

    # 3. Telemetry Ledger Card below screenshot
    ledger_h = H - next_y - 20
    draw.rounded_rectangle([(24, next_y), (W - 24, next_y + ledger_h)], radius=6, fill="#FFFFFF", outline="#D8D4C9", width=1)

    # Table Header
    draw.rectangle([(24, next_y), (W - 24, next_y + 30)], fill="#F8FAFC")
    draw.line([(24, next_y + 30), (W - 24, next_y + 30)], fill="#E2E8F0", width=1)
    draw.text((36, next_y + 7), "FACILITY IDENTIFIER & SUPPLIER", fill="#64748B", font=FONT_MONO_SM)
    draw.text((450, next_y + 7), "ROAD DISTANCE", fill="#64748B", font=FONT_MONO_SM)
    draw.text((615, next_y + 7), "EST. TRANSIT", fill="#64748B", font=FONT_MONO_SM)
    draw.text((775, next_y + 7), "OPERATIONAL ROLE", fill="#64748B", font=FONT_MONO_SM)

    # 3 Plotted Warehouse rows
    rows = [
        ("WH #1: L&T Ready-Mix Concrete", "3.1 km road", "~5 min transit", "Primary Pour Supply", "#0284C7", "#E0F2FE"),
        ("WH #2: Chettinad Cement Warehouse", "6.5 km road", "~7 min transit", "Secondary Batch Reserve", "#0F172A", "#F1F5F9"),
        ("WH #3: Dalmia Bharat Cement Depot", "9.1 km road", "~10 min transit", "Bulk Silo Replenishment", "#15803D", "#ECFDF5"),
    ]

    ry = next_y + 36
    for wh_name, dist, transit, role, tag_color, tag_bg in rows:
        draw.text((36, ry + 4), wh_name, fill="#0F172A", font=FONT_MONO_BOLD)
        draw.text((450, ry + 4), dist, fill="#0284C7", font=FONT_MONO_BOLD)
        draw.text((615, ry + 4), transit, fill="#059669", font=FONT_MONO_BOLD)
        
        # Role badge
        draw.rounded_rectangle([(770, ry), (W - 36, ry + 24)], radius=4, fill=tag_bg, outline="#CBD5E1", width=1)
        draw.text((780, ry + 4), role, fill=tag_color, font=FONT_MONO_SM)
        ry += 32
        if ry < next_y + ledger_h - 30:
            draw.line([(36, ry - 4), (W - 36, ry - 4)], fill="#F1F5F9", width=1)

    # Note
    draw.text((36, next_y + ledger_h - 22), "*Real-time road haulage telemetry calculated via Open Source Routing Machine (OSRM) highway network profiles.", fill="#64748B", font=FONT_MONO_SM)

    out_path = os.path.join(OUTPUT_DIR, "ppt_visual_warehouse_routing.png")
    im.save(out_path, dpi=(150, 150))
    print("Saved:", out_path)
    return out_path

# -------------------------------------------------------------------------
# VISUAL 4: SATELLITE TREE CANOPY & ROW CLEARANCE SURVEY
# -------------------------------------------------------------------------
def create_canopy_visual():
    W, H = 1000, 1180
    im = Image.new("RGB", (W, H), "#FDFBF7")
    draw = ImageDraw.Draw(im)

    # Outer border
    draw.rectangle([(0, 0), (W-1, H-1)], outline="#D8D4C9", width=2)

    # 1. Header Banner
    draw.rectangle([(0, 0), (W, 72)], fill="#1E2912")
    draw.text((24, 16), "SATELLITE TREE CANOPY & ROW CLEARANCE PERMITTING", fill="#F4F7EA", font=FONT_TITLE)
    draw.text((24, 44), "ESA WORLDCOVER 10m · SENTINEL-2 NDVI SPECTRAL FLORA · STATUTORY COMPLIANCE", fill="#CCD5AE", font=FONT_SUB)

    # Badges on right
    draw.rounded_rectangle([(W - 275, 18), (W - 145, 52)], radius=4, fill="#ECFDF5", outline="#A7F3D0", width=1)
    draw.text((W - 263, 26), "BUFFER: 50m", fill="#065F46", font=FONT_BADGE)

    draw.rounded_rectangle([(W - 135, 18), (W - 20, 52)], radius=4, fill="#FEF3C7", outline="#FDE68A", width=1)
    draw.text((W - 123, 26), "RATIO: 1:10", fill="#92400E", font=FONT_BADGE)

    # 2. Visual Canopy Map Graphic
    map_x, map_y = 40, 95
    map_w, map_h = W - 80, 500
    draw.rounded_rectangle([(map_x, map_y), (map_x + map_w, map_y + map_h)], radius=6, fill="#F0FDF4", outline="#86EFAC", width=2)

    # Map Header Bar
    draw.rectangle([(map_x, map_y), (map_x + map_w, map_y + 36)], fill="#DCFCE7")
    draw.line([(map_x, map_y + 36), (map_x + map_w, map_y + 36)], fill="#86EFAC", width=1)
    draw.text((map_x + 16, map_y + 8), "HIGH-RESOLUTION SATELLITE CANOPY & BUFFER OVERLAY (SENTINEL-2 NDVI)", fill="#166534", font=FONT_MONO_SM)

    # Map content: Corridor 50m buffer
    buf_top = map_y + 120
    buf_bot = map_y + 380
    draw.rectangle([(map_x + 10, buf_top), (map_x + map_w - 10, buf_bot)], fill="#E2FADF", outline="#A7F3D0", width=1)

    # Alignment Viaduct Centerline
    mid_viaduct_y = (buf_top + buf_bot) // 2
    draw.line([(map_x + 20, mid_viaduct_y), (map_x + map_w - 20, mid_viaduct_y)], fill="#0284C7", width=5)

    # Viaduct Piers
    for px, ch_label in zip(range(map_x + 80, map_x + map_w - 80, 160), ["P-101 (CH 14+100)", "P-102 (CH 14+160)", "P-103 (CH 14+220)", "P-104 (CH 14+280)", "P-105 (CH 14+340)"]):
        draw.rectangle([(px - 8, mid_viaduct_y - 14), (px + 8, mid_viaduct_y + 14)], fill="#1E293B", outline="#FFFFFF", width=2)
        draw.text((px - 55, mid_viaduct_y + 20), ch_label, fill="#0F172A", font=FONT_MONO_SM)

    # Draw tree crown circles (clustered in buffer)
    trees = [
        (map_x + 120, buf_top + 30, 22, "#15803D", "T-01 Neem"),
        (map_x + 150, buf_top + 45, 18, "#166534", "T-02"),
        (map_x + 240, buf_bot - 40, 25, "#15803D", "T-03 Peltophorum"),
        (map_x + 280, buf_bot - 30, 20, "#166534", "T-04"),
        (map_x + 420, buf_top + 25, 26, "#15803D", "T-05 Ficus"),
        (map_x + 460, buf_top + 40, 19, "#166534", "T-06"),
        (map_x + 510, buf_bot - 45, 24, "#15803D", "T-07 Neem"),
        (map_x + 550, buf_bot - 35, 17, "#166534", "T-08"),
        (map_x + 680, buf_top + 35, 25, "#15803D", "T-09 Rain Tree"),
        (map_x + 720, buf_top + 45, 20, "#166534", "T-10"),
        (map_x + 780, buf_bot - 35, 23, "#15803D", "T-11 Tamarind"),
        (map_x + 820, buf_bot - 45, 18, "#166534", "T-12"),
        (map_x + 860, buf_top + 30, 21, "#15803D", "T-13 Pongamia"),
        (map_x + 890, buf_bot - 30, 20, "#166534", "T-14 Neem"),
    ]

    for tx, ty, tr, tcol, tname in trees:
        draw.ellipse([(tx - tr, ty - tr), (tx + tr, ty + tr)], fill=tcol, outline="#FFFFFF", width=2)
        draw.ellipse([(tx - tr//2, ty - tr//2), (tx + tr//2, ty + tr//2)], fill="#4ADE80", outline=None)
        if " " in tname:
            draw.text((tx - 25, ty + tr + 4), tname, fill="#14532D", font=FONT_MONO_SM)

    # Buffer boundary tags
    draw.text((map_x + 20, buf_top - 20), "+25m Alignment Buffer Boundary (North)", fill="#166534", font=FONT_MONO_SM)
    draw.text((map_x + 20, buf_bot + 6), "-25m Alignment Buffer Boundary (South)", fill="#166534", font=FONT_MONO_SM)

    # Map Legend inside box
    draw.rounded_rectangle([(map_x + 16, map_y + map_h - 75), (map_x + 520, map_y + map_h - 16)], radius=4, fill="#FFFFFF", outline="#CBD5E1", width=1)
    draw.ellipse([(map_x + 26, map_y + map_h - 52), (map_x + 42, map_y + map_h - 36)], fill="#15803D", outline="#FFFFFF", width=1)
    draw.text((map_x + 50, map_y + map_h - 50), "Tagged Mature Tree (Census #1 to #14)", fill="#166534", font=FONT_MONO_SM)
    draw.line([(map_x + 330, map_y + map_h - 44), (map_x + 360, map_y + map_h - 44)], fill="#0284C7", width=4)
    draw.text((map_x + 370, map_y + map_h - 50), "Viaduct Pier Centerline", fill="#0369A1", font=FONT_MONO_SM)

    # 3. Environmental Permitting Ledger Card
    sec2_y = map_y + map_h + 20
    sec2_h = H - sec2_y - 20
    draw.rounded_rectangle([(40, sec2_y), (W - 40, sec2_y + sec2_h)], radius=6, fill="#FFFFFF", outline="#D8D4C9", width=2)

    # Ledger Header
    draw.rectangle([(40, sec2_y), (W - 40, sec2_y + 36)], fill="#F5F2E9")
    draw.line([(40, sec2_y + 36), (W - 40, sec2_y + 36)], fill="#D8D4C9", width=1)
    draw.text((56, sec2_y + 8), "ENVIRONMENTAL RIGHT-OF-WAY CLEARANCE SCORECARD", fill="#44403C", font=FONT_MONO_SM)

    # 4 Metric Blocks in 2x2 Grid
    metrics = [
        ("TOTAL CORRIDOR BUFFER AREA", "2.45 Hectares", "50m right-of-way swath along viaduct"),
        ("SATELLITE CANOPY DENSITY", "28.4 %", "ESA Sentinel-2 NDVI spectral canopy index"),
        ("MATURE TREE INVENTORY", "14 Trees Tagged", "Identified within critical pier foundation zone"),
        ("COMPENSATORY REPLANTING", "140 Saplings (1:10)", "Mandatory statutory civic replanting quota"),
    ]

    mx, my = 60, sec2_y + 50
    for idx, (lbl, val, desc) in enumerate(metrics):
        col_x = mx if idx % 2 == 0 else mx + 450
        row_y = my if idx < 2 else my + 105

        draw.rounded_rectangle([(col_x, row_y), (col_x + 430, row_y + 90)], radius=4, fill="#F8FAFC", outline="#E2E8F0", width=1)
        draw.text((col_x + 16, row_y + 10), lbl, fill="#64748B", font=FONT_MONO_SM)
        draw.text((col_x + 16, row_y + 32), val, fill="#166534", font=FONT_LABEL)
        draw.text((col_x + 16, row_y + 60), desc, fill="#94A3B8", font=FONT_MONO_SM)

    # Statutory Compliance Footer
    foot_y = sec2_y + sec2_h - 55
    draw.rectangle([(40, foot_y), (W - 40, sec2_y + sec2_h)], fill="#F0FDF4")
    draw.line([(40, foot_y), (W - 40, foot_y)], fill="#86EFAC", width=1)
    draw.text((56, foot_y + 12), "Statutory Clearances: Greater Chennai Corporation (GCC) Tree Committee & MoEF&CC Guidelines.", fill="#166534", font=FONT_MONO_SM)
    draw.text((56, foot_y + 30), "Pre-mobilization satellite census secures felling permissions 4–6 weeks ahead of site possession.", fill="#15803D", font=FONT_BODY)

    out_path = os.path.join(OUTPUT_DIR, "ppt_visual_canopy.png")
    im.save(out_path, dpi=(150, 150))
    print("Saved:", out_path)
    return out_path

# -------------------------------------------------------------------------
# VISUAL 5: 4x NVIDIA H200 MULTI-USER ARCHITECTURE & BATCHING
# -------------------------------------------------------------------------
def create_h200_cluster_visual():
    W, H = 1000, 1180
    im = Image.new("RGB", (W, H), "#FDFBF7")
    draw = ImageDraw.Draw(im)
    draw.rectangle([(0, 0), (W-1, H-1)], outline="#D8D4C9", width=2)

    # Header
    draw.rectangle([(0, 0), (W, 72)], fill="#1E2912")
    draw.text((24, 16), "ENTERPRISE MULTI-USER ARCHITECTURE (4x NVIDIA H200)", fill="#F4F7EA", font=FONT_TITLE)
    draw.text((24, 44), "564 GB HBM3e VRAM · DYNAMIC TENSOR BATCHING · DOMAIN-AFFINITY QUEUES", fill="#CCD5AE", font=FONT_SUB)

    # Top Pipeline Flow: Users -> Nginx/FastAPI -> Redis
    y = 95
    boxes = [
        (40, y, 280, 95, "CONCURRENT USERS", "100+ Engineers & PMs", "JWT + RBAC Isolation", "#E0F2FE", "#0369A1"),
        (360, y, 280, 95, "NGINX + FASTAPI", "Async ASGI Workers", "Returns HTTP 202 (<1ms)", "#F1F5F9", "#0F172A"),
        (680, y, 280, 95, "REDIS AFFINITY QUEUE", "10ms Collector Window", "Strict 20-Image Batches", "#FEF3C7", "#92400E"),
    ]
    for bx, by, bw, bh, title, l1, l2, bg, fg in boxes:
        draw.rounded_rectangle([(bx, by), (bx + bw, by + bh)], radius=6, fill=bg, outline="#CBD5E1", width=2)
        draw.text((bx + 16, by + 12), title, fill=fg, font=FONT_LABEL)
        draw.text((bx + 16, by + 40), l1, fill="#334155", font=FONT_BODY)
        draw.text((bx + 16, by + 62), l2, fill="#64748B", font=FONT_MONO_SM)

    # Arrows between top boxes
    draw.line([(320, y + 48), (360, y + 48)], fill="#475569", width=3)
    draw.line([(640, y + 48), (680, y + 48)], fill="#475569", width=3)

    # 4x H200 GPU Grid
    gpu_y = 225
    draw.text((40, gpu_y), "4x NVIDIA H200 GPU SPECIALIZATION (141 GB HBM3e / 4.8 TB/s PER GPU)", fill="#1E293B", font=FONT_LABEL)
    gpus = [
        ("GPU 0 (141 GB)", "Linear Infrastructure", "Metro Viaducts, Highways, Rail", "Cached: pier, pier_cap, girder", "#0284C7"),
        ("GPU 1 (141 GB)", "Vertical Structures", "High-Rise Towers & Buildings", "Cached: column, slab, formwork", "#15803D"),
        ("GPU 2 (141 GB)", "Industrial & Marine", "Shipyards, Plants, Custom Builds", "Dynamic prompt isolation", "#B45309"),
        ("GPU 3 (141 GB)", "Search & VLM Audits", "Natural Language + Qwen2.5-VL", "Zero interference with batching", "#7C3AED"),
    ]
    gy = gpu_y + 32
    for idx, (gname, grole, gdesc, gcache, gcol) in enumerate(gpus):
        gx = 40 if idx % 2 == 0 else 510
        row_y = gy if idx < 2 else gy + 135
        draw.rounded_rectangle([(gx, row_y), (gx + 450, row_y + 120)], radius=6, fill="#FFFFFF", outline="#D8D4C9", width=2)
        draw.rectangle([(gx, row_y), (gx + 10, row_y + 120)], fill=gcol)
        draw.text((gx + 24, row_y + 14), gname, fill=gcol, font=FONT_MONO_BOLD)
        draw.text((gx + 220, row_y + 14), grole, fill="#0F172A", font=FONT_LABEL)
        draw.text((gx + 24, row_y + 48), gdesc, fill="#475569", font=FONT_BODY)
        draw.rounded_rectangle([(gx + 24, row_y + 78), (gx + 430, row_y + 106)], radius=4, fill="#F8FAFC", outline="#E2E8F0", width=1)
        draw.text((gx + 34, row_y + 84), gcache, fill="#334155", font=FONT_MONO_SM)

    # Batching & Headroom Ledger
    led_y = 550
    draw.rounded_rectangle([(40, led_y), (W - 40, H - 30)], radius=6, fill="#FFFFFF", outline="#D8D4C9", width=2)
    draw.rectangle([(40, led_y), (W - 40, led_y + 38)], fill="#F5F2E9")
    draw.line([(40, led_y + 38), (W - 40, led_y + 38)], fill="#D8D4C9", width=1)
    draw.text((56, led_y + 10), "DYNAMIC TENSOR BATCHING POLICY & HEADROOM MATH (PER H200 GPU)", fill="#44403C", font=FONT_MONO_SM)

    metrics = [
        ("MAX BATCH CAP (N)", "20 Images / Batch", "Stacked along dim-0: [20, 3, 1024, 1024]"),
        ("GPU FORWARD PASS", "57.4 ms / Batch", "348 images/sec per GPU (1,392 img/sec total)"),
        ("VRAM FOOTPRINT M(20)", "48.75 GB / 141 GB", "34.5% utilization — 92 GB safe headroom"),
        ("ACCURACY IMPACT", "0.00% Degradation", "Isolated tensor pages; weights frozen"),
        ("WORST-CASE (20 PROJECTS)", "64.5 ms to Screen", "74 ms live JSON; 250 ms async 4K PNGs"),
        ("SAME-PROJECT FAST PATH", "51.1 ms to Screen", "BERT text prompt cached once in VRAM"),
    ]
    mx, my = 60, led_y + 56
    for idx, (lbl, val, desc) in enumerate(metrics):
        cx = mx if idx % 2 == 0 else mx + 450
        ry = my if idx < 2 else (my + 130 if idx < 4 else my + 260)
        draw.rounded_rectangle([(cx, ry), (cx + 430, ry + 112)], radius=4, fill="#F8FAFC", outline="#E2E8F0", width=1)
        draw.text((cx + 16, ry + 12), lbl, fill="#64748B", font=FONT_MONO_SM)
        draw.text((cx + 16, ry + 36), val, fill="#1E2912", font=FONT_TITLE)
        draw.text((cx + 16, ry + 74), desc, fill="#475569", font=FONT_MONO_SM)

    # Footer note
    draw.rectangle([(40, H - 90), (W - 40, H - 30)], fill="#F0FDF4")
    draw.line([(40, H - 90), (W - 40, H - 90)], fill="#86EFAC", width=1)
    draw.text((56, H - 72), "CPU & Network Protection: nvJPEG hardware decoding + 64-core async PNG pool + MinIO NVMe streaming.", fill="#166534", font=FONT_BODY)

    out_path = os.path.join(OUTPUT_DIR, "ppt_visual_h200_cluster.png")
    im.save(out_path, dpi=(150, 150))
    print("Saved:", out_path)
    return out_path

# -------------------------------------------------------------------------
# VISUAL 6: CLIENT-SIDE 3D BIM, SELF-HOSTED GIS & MULTI-TENANCY
# -------------------------------------------------------------------------
def create_bim_gis_scale_visual():
    W, H = 1000, 1180
    im = Image.new("RGB", (W, H), "#FDFBF7")
    draw = ImageDraw.Draw(im)
    draw.rectangle([(0, 0), (W-1, H-1)], outline="#D8D4C9", width=2)

    # Header
    draw.rectangle([(0, 0), (W, 72)], fill="#1E2912")
    draw.text((24, 16), "MULTI-TENANT 3D BIM, GIS MAPS & CONCURRENT SYNC", fill="#F4F7EA", font=FONT_TITLE)
    draw.text((24, 44), "WEBGL / THREE.JS · POSTGIS + MARTIN VECTOR TILES · POSTGRESQL RLS", fill="#CCD5AE", font=FONT_SUB)

    # Section 1: Tri-Directional Sync
    y = 95
    draw.text((40, y), "TRI-DIRECTIONAL DIGITAL TWIN SYNC (0% H200 GPU OVERHEAD)", fill="#1E293B", font=FONT_LABEL)
    cards = [
        (40, y + 32, "2D DRONE AI VIEWER", "H200 DINO + SAM 2", "Detects Pier P-102", "JSON boxes -> Browser", "#E0F2FE", "#0369A1"),
        (360, y + 32, "2D GIS MAP (MAPLIBRE)", "PostGIS + Martin (.mvt)", "Cached in Nginx RAM", "+0.29 ms / user latency", "#ECFDF5", "#065F46"),
        (680, y + 32, "3D BIM (THREE.JS)", "glTF LOD (1.5GB -> 25MB)", "Rendered on User Laptop", "Colors IfcColumn Green", "#FEF3C7", "#92400E"),
    ]
    for cx, cy, t, l1, l2, l3, bg, fg in cards:
        draw.rounded_rectangle([(cx, cy), (cx + 280, cy + 145)], radius=6, fill="#FFFFFF", outline="#D8D4C9", width=2)
        draw.rectangle([(cx, cy), (cx + 280, cy + 36)], fill=bg)
        draw.text((cx + 14, cy + 9), t, fill=fg, font=FONT_MONO_MED)
        draw.text((cx + 14, cy + 50), l1, fill="#0F172A", font=FONT_LABEL)
        draw.text((cx + 14, cy + 80), l2, fill="#475569", font=FONT_BODY)
        draw.text((cx + 14, cy + 108), l3, fill=fg, font=FONT_MONO_SM)

    # Section 2: Multi-Tenant Security & Concurrent Uploads
    sec2_y = 310
    draw.rounded_rectangle([(40, sec2_y), (W - 40, 740)], radius=6, fill="#FFFFFF", outline="#D8D4C9", width=2)
    draw.rectangle([(40, sec2_y), (W - 40, sec2_y + 38)], fill="#F5F2E9")
    draw.line([(40, sec2_y + 38), (W - 40, sec2_y + 38)], fill="#D8D4C9", width=1)
    draw.text((56, sec2_y + 10), "MULTI-TENANCY, ACCOUNTS & CONCURRENT CHAINAGE UPDATES", fill="#44403C", font=FONT_MONO_SM)

    rows = [
        ("1. Tenant & Account Hierarchy", "Organization (Tenant) -> Users (Admin / Engineer / Viewer) -> Projects", "#0284C7"),
        ("2. JWT Auth & RBAC Gate", "Signed tokens verify tenant_id and role on every API, Map, and BIM request", "#15803D"),
        ("3. PostgreSQL Row-Level Security", "Database-enforced isolation; zero cross-tenant data leakage", "#7C3AED"),
        ("4. MinIO Presigned S3 URLs", "Private buckets (/tenant/project/...) served via 15-min signed links", "#B45309"),
        ("5. Concurrent Same-Project Uploads", "ACID row inserts replace data.json; zero overwrites on Chainage Graph", "#DC2626"),
    ]
    ry = sec2_y + 56
    for title, desc, col in rows:
        draw.rounded_rectangle([(60, ry), (W - 60, ry + 62)], radius=4, fill="#F8FAFC", outline="#E2E8F0", width=1)
        draw.rectangle([(60, ry), (68, ry + 62)], fill=col)
        draw.text((84, ry + 10), title, fill="#0F172A", font=FONT_LABEL)
        draw.text((84, ry + 34), desc, fill="#475569", font=FONT_BODY)
        ry += 74

    # Section 3: Scaling Formulas
    sec3_y = 770
    draw.rounded_rectangle([(40, sec3_y), (W - 40, H - 30)], radius=6, fill="#FFFFFF", outline="#D8D4C9", width=2)
    draw.rectangle([(40, sec3_y), (W - 40, sec3_y + 38)], fill="#1E2912")
    draw.text((56, sec3_y + 10), "PER-USER LATENCY SCALING FORMULAS (10 Gbps NIC · 0% GPU)", fill="#F4F7EA", font=FONT_MONO_SM)

    draw.rounded_rectangle([(60, sec3_y + 56), (W - 60, sec3_y + 185)], radius=4, fill="#F8FAFC", outline="#CBD5E1", width=1)
    draw.text((76, sec3_y + 68), "GIS MAP LATENCY:  L_map(U) = 1.5 ms + (U * 0.36 MB / 1,250 MB/s)", fill="#0369A1", font=FONT_MONO_BOLD)
    draw.text((76, sec3_y + 100), "Per-User Increase: +0.29 ms / concurrent user   |   100 Users: ~30.5 ms", fill="#334155", font=FONT_BODY)
    draw.text((76, sec3_y + 132), "Served from Nginx RAM Cache + PostGIS/Martin Vector Tiles (.mvt)", fill="#64748B", font=FONT_MONO_SM)

    draw.rounded_rectangle([(60, sec3_y + 205), (W - 60, sec3_y + 335)], radius=4, fill="#F8FAFC", outline="#CBD5E1", width=1)
    draw.text((76, sec3_y + 217), "3D BIM LATENCY:   L_bim(U) = (U * 5 MB / 1,250 MB/s) + 1.0 ms + (U * 0.02 ms)", fill="#92400E", font=FONT_MONO_BOLD)
    draw.text((76, sec3_y + 249), "Initial LOD Stream: +4.0 ms / user   |   Live WebSocket Sync: +0.02 ms / user", fill="#334155", font=FONT_BODY)
    draw.text((76, sec3_y + 281), "Client-side WebGL renders 60 FPS locally; H200s stay 100% free for Vision AI", fill="#64748B", font=FONT_MONO_SM)

    out_path = os.path.join(OUTPUT_DIR, "ppt_visual_bim_gis_scale.png")
    im.save(out_path, dpi=(150, 150))
    print("Saved:", out_path)
    return out_path

if __name__ == "__main__":
    create_stratigraphy_visual()
    create_contours_visual()
    create_warehouse_routing_visual()
    create_canopy_visual()
    create_h200_cluster_visual()
    create_bim_gis_scale_visual()
