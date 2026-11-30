"""
Build and format new Geotechnical, Topographic, Logistics, and Canopy slides in the presentation.
"""
import os
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.shapes import MSO_SHAPE
from pptx.dml.color import RGBColor

BASE_PPTX = r"C:\Users\ASUS\Desktop\Universal_Construction_Monitoring_AI_and_Geo_backup.pptx"
IMG_STRATA = r"C:\Users\ASUS\Desktop\construction monitoring\ui\images\ppt_visual_stratigraphy.png"
IMG_CONTOURS = r"C:\Users\ASUS\Desktop\construction monitoring\ui\images\ppt_visual_contours.png"
IMG_WAREHOUSE = r"C:\Users\ASUS\Desktop\construction monitoring\ui\images\ppt_visual_warehouse_routing.png"
IMG_CANOPY = r"C:\Users\ASUS\Desktop\construction monitoring\ui\images\ppt_visual_canopy.png"
IMG_H200 = r"C:\Users\ASUS\Desktop\construction monitoring\ui\images\ppt_visual_h200_cluster.png"
IMG_BIM_GIS = r"C:\Users\ASUS\Desktop\construction monitoring\ui\images\ppt_visual_bim_gis_scale.png"

# Color Palette matching existing presentation
BG_COLOR = RGBColor(0xF5, 0xF2, 0xEB)       # Warm Cream / Off-White
CARD_BG = RGBColor(0xFF, 0xFF, 0xFF)        # White card fill
CARD_BORDER = RGBColor(0xDE, 0xD9, 0xD1)    # Muted warm grey border
TEXT_TITLE = RGBColor(0x12, 0x12, 0x12)     # Deep Charcoal Black
TEXT_SUB = RGBColor(0x6A, 0x64, 0x5D)       # Subtle Charcoal Subtitle
TEXT_HEADING = RGBColor(0x12, 0x12, 0x12)   # Card Section Heading
TEXT_BODY = RGBColor(0x55, 0x50, 0x4B)      # Card Body Text

def add_full_bleed_slide(prs, title_text, sub_text, img_path, sections):
    """
    Creates a slide matching the exact design language of the presentation.
    """
    blank_layout = prs.slide_layouts[6] if len(prs.slide_layouts) > 6 else prs.slide_layouts[0]
    slide = prs.slides.add_slide(blank_layout)

    # 1. Background full-bleed rectangle
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(13.333), Inches(7.50))
    bg.fill.solid()
    bg.fill.fore_color.rgb = BG_COLOR
    bg.line.fill.background() # No line

    # 2. Slide Title & Subtitle Box
    title_box = slide.shapes.add_textbox(Inches(0.90), Inches(0.35), Inches(11.53), Inches(1.20))
    tf_title = title_box.text_frame
    tf_title.word_wrap = True
    tf_title.margin_left = tf_title.margin_top = tf_title.margin_right = tf_title.margin_bottom = 0

    # Title paragraph
    p_title = tf_title.paragraphs[0]
    p_title.text = title_text
    p_title.font.name = "Georgia"
    p_title.font.size = Pt(22)
    p_title.font.bold = True
    p_title.font.color.rgb = TEXT_TITLE

    # Subtitle paragraph
    p_sub = tf_title.add_paragraph()
    p_sub.text = sub_text
    p_sub.font.name = "Segoe UI"
    p_sub.font.size = Pt(12)
    p_sub.font.color.rgb = TEXT_SUB
    p_sub.space_before = Pt(4)

    # 3. Left Card Frame for Picture
    left_card_w = Inches(5.30)
    left_card_h = Inches(5.40)
    left_card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        Inches(0.90), Inches(1.65), left_card_w, left_card_h
    )
    left_card.fill.solid()
    left_card.fill.fore_color.rgb = CARD_BG
    left_card.line.color.rgb = CARD_BORDER
    left_card.line.width = Pt(1)

    # Insert Picture inside left card
    img_pad = Inches(0.12)
    img_shape = slide.shapes.add_picture(
        img_path,
        Inches(0.90) + img_pad,
        Inches(1.65) + img_pad,
        left_card_w - (img_pad * 2),
        left_card_h - (img_pad * 2)
    )

    # 4. Right Card Frame for Technical Content
    right_card_x = Inches(6.45)
    right_card_w = Inches(5.98)
    right_card_h = Inches(5.40)
    right_card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        right_card_x, Inches(1.65), right_card_w, right_card_h
    )
    right_card.fill.solid()
    right_card.fill.fore_color.rgb = CARD_BG
    right_card.line.color.rgb = CARD_BORDER
    right_card.line.width = Pt(1)

    # Text inside right card
    tb_content = slide.shapes.add_textbox(
        right_card_x + Inches(0.25),
        Inches(1.80),
        right_card_w - Inches(0.50),
        right_card_h - Inches(0.35)
    )
    tf_content = tb_content.text_frame
    tf_content.word_wrap = True
    tf_content.margin_left = tf_content.margin_top = tf_content.margin_right = tf_content.margin_bottom = 0

    first = True
    for sec_head, sec_body in sections:
        p_head = tf_content.paragraphs[0] if first else tf_content.add_paragraph()
        p_head.text = sec_head
        p_head.font.name = "Georgia"
        p_head.font.size = Pt(13)
        p_head.font.bold = True
        p_head.font.color.rgb = TEXT_HEADING
        if not first:
            p_head.space_before = Pt(10)

        p_body = tf_content.add_paragraph()
        p_body.text = sec_body
        p_body.font.name = "Segoe UI"
        p_body.font.size = Pt(10.5)
        p_body.font.color.rgb = TEXT_BODY
        p_body.space_before = Pt(2.5)
        first = False

    return slide

def update_presentation():
    # Start fresh from the pristine 14-slide backup
    prs = Presentation(BASE_PPTX)
    print("Initial slide count from base:", len(prs.slides))

    # --- SLIDE 1 (Slide 7): SUB-SURFACE GEOLOGICAL INTELLIGENCE ---
    s1_title = "Subsurface Geological Intelligence: Dynamic Stratigraphy & Lithology Profiling"
    s1_sub = "Continuous micro-zonation and dynamic 2D borehole logs derived from GSI and ISRIC SoilGrids databases—synchronized to drone capture coordinates."
    s1_sections = [
        ("1. Dynamic Subsurface Micro-Zonation Across Corridors",
         "Linear infrastructure corridors span drastically differing ground strata. The pipeline continuously interpolates regional soil horizons along the survey alignment (e.g. Chennai Metro Line 3 OMR corridor), transitioning dynamically from northern coastal dune sands (refusal at 4.12m) to southern marine marshlands (refusal at 2.42m)."),
        ("2. Automated 2D Stratigraphic Borehole Column",
         "Directly synced to image GPS telemetry, the system renders a standardized 2D horizon column with USCS soil texture hatching, left leader brackets, right metric depth datums, and an authentic inverted-triangle Groundwater Table (GWT) marker—all morphing dynamically per capture location."),
        ("3. Authoritative Survey Data Sources (Zero Artificial Slop)",
         "Built exclusively on verified regional geotechnical databases: the Geological Survey of India (GSI 1:50,000 Lithology & Bedrock Database) and ISRIC World Soil Information (Global SoilGrids 250m). Delivers verified regional engineering data without artificial guesses."),
        ("4. High-Precision Geotechnical Parameter Ledger",
         "Automatically compiles key civil parameters into a clean specification matrix: Safe Bearing Capacity (SBC: 146–207 kPa), Bedrock Refusal Depth, Groundwater Table, Soil Cohesion (c), Internal Friction Angle (φ'), Settlement, and Maximum Dry Density for viaduct pier foundation socketing.")
    ]
    new_s1 = add_full_bleed_slide(prs, s1_title, s1_sub, IMG_STRATA, s1_sections)

    # --- SLIDE 2 (Slide 8): TOPOGRAPHIC ELEVATION CONTOURS ---
    s2_title = "Topographic Elevation Contours & Automated Earthwork Cost Estimation"
    s2_sub = "Pure cartographic elevation contours from global SRTM digital elevation grids paired with real-time excavation quantity and CPWD expenditure estimation."
    s2_sections = [
        ("1. Global SRTM Digital Elevation Grid (30m Resolution)",
         "Queries real-time elevation topography for any active coordinate along the corridor without requiring pre-flight LiDAR or ground survey benchmark establishment. Delivers instant surface datum MSL calculation for elevated and at-grade civil sectors."),
        ("2. Pure Cartographic Contours (Zero Urban Clutter)",
         "Extracts clean, verified elevation isolines formatted to professional cartographic survey sheet standards: deep burnt sienna index contours with stamped elevation tags, and warm ochre intermediate contours (1m fine, 2m standard, 5m macro) free of urban clutter."),
        ("3. Real-Time Excavation Quantity Engine",
         "Dynamically calculates earthwork cut volume (m³) based on target foundation cut depth below ground level and sector footprint area (e.g. 3,750 m³ for a 1.5m cut across a standard 2,500 m² sector lot), updating instantly as engineering parameters adjust."),
        ("4. CPWD Delhi Schedule of Rates (DSR) Standards",
         "Integrates official government civil cost schedules (CPWD DSR rate ₹260/m³ for mechanized hydraulic excavation and commercial tipper haulage) to deliver immediate, verified expenditure tallies for commercial and viaduct substructure planning.")
    ]
    new_s2 = add_full_bleed_slide(prs, s2_title, s2_sub, IMG_CONTOURS, s2_sections)

    # --- SLIDE 3 (Slide 9): REGIONAL LOGISTICS & WAREHOUSE ROUTING ---
    s3_title = "Regional Construction Logistics: Automated Nearest Supply Hub Routing"
    s3_sub = "Instant spatial discovery of certified material facilities, live stockpile telemetry, and real-time OSRM transit route optimization."
    s3_sections = [
        ("1. Automated Material Depot Discovery & Querying",
         "Automatically scans regional geospatial databases around active corridor coordinates to identify verified supply hubs: Ready-Mix Concrete batching plants (L&T RMC), cement warehouses (Chettinad, Dalmia Bharat), steel yards (JSW Fe 550D), and aggregate quarries."),
        ("2. Real-Time OSRM Road Distance & Drive-Time Telemetry",
         "Calculates actual arterial highway distances and commercial tipper transit times via Open Source Routing Machine (OSRM) highway profiles (e.g. WH #1 L&T RMC at 3.1 km / ~5 mins, WH #2 Chettinad at 6.5 km / ~7 mins, WH #3 Dalmia Bharat at 9.1 km / ~10 mins)."),
        ("3. Concrete Pour Setting & Slump Segregation Prevention",
         "Crucial for high-grade viaduct pier and diaphragm wall pours (M50/M60 mix). Instant transit routing guarantees mixer trucks arrive within the mandatory 90-minute initial setting window, eliminating transit bottlenecks and batch rejection."),
        ("4. Dynamic Live Application Interface & Corridor Mapping",
         "Integrated directly within the monitoring dashboard, allowing site engineers to toggle commodity layers (cement, steel, aggregate), fit all plotted supply coordinates, and inspect turn-by-turn routing along major arterial highways.")
    ]
    new_s3 = add_full_bleed_slide(prs, s3_title, s3_sub, IMG_WAREHOUSE, s3_sections)

    # --- SLIDE 4 (Slide 10): ENVIRONMENTAL TREE CANOPY CLEARANCE ---
    s4_title = "Environmental Clearance Compliance: Satellite Tree Canopy Permitting"
    s4_sub = "Multi-spectral satellite vegetation density and tree count assessment for construction right-of-way clearance permitting."
    s4_sections = [
        ("1. European Space Agency (ESA WorldCover 10m) Multi-Spectral Analytics",
         "Combines ESA WorldCover global 10m land cover classification with Copernicus Sentinel-2 multi-spectral imagery to accurately survey canopy biomass and vegetation coverage across the project right-of-way without manual ground surveys."),
        ("2. Crown Canopy Density & NDVI Vegetation Index Mapping",
         "Computes Normalized Difference Vegetation Index (NDVI) across the corridor swath, distinguishing dense mature tree canopies (28.4% crown cover density) from low scrub, paved shoulders, and urban building footprints."),
        ("3. Alignment Buffer Tree Census & Spatial Inventory",
         "Performs an automated mature tree census within the mandatory 50m pier foundation buffer (~14 mature canopy trees tagged, including Neem, Peltophorum, and Rain Trees), generating exact geo-tagged coordinates for municipal clearance applications."),
        ("4. Statutory 1:10 Compensatory Replanting & Rapid NOC Clearances",
         "Automatically computes mandatory civic replanting quotas (140 saplings at standard 1:10 ratio) compliant with MoEF&CC and GCC Tree Committee regulations, enabling contractors to secure felling NOCs 4–6 weeks prior to mobilization.")
    ]
    new_s4 = add_full_bleed_slide(prs, s4_title, s4_sub, IMG_CANOPY, s4_sections)

    # --- SLIDE 5 (Slide 17): ENTERPRISE MULTI-USER 4x H200 ARCHITECTURE ---
    s5_title = "Enterprise Multi-User Scale: 4x NVIDIA H200 Dynamic Batching"
    s5_sub = "Decoupled FastAPI + Redis + 4x H200 GPU cluster processing 1,392 4K images/sec with 57.4 ms batch latency and zero accuracy loss."
    s5_sections = [
        ("1. Decoupled Async Ingestion (Nginx + FastAPI + Redis)",
         "Replaces single-threaded HTTP handling with stateless FastAPI ASGI workers behind Nginx. Photo uploads stream to MinIO NVMe storage and return HTTP 202 in <1 ms, while Redis manages domain-affinity queues."),
        ("2. Dynamic Tensor Batching (20-Image Cap = 57.4 ms)",
         "Concurrent requests within a 10 ms collector window stack along dimension 0 ([20, 3, 1024, 1024]). Each H200 processes 20 images in 57.4 ms using only 48.75 GB / 141 GB VRAM (34.5%), with 0.00% accuracy degradation."),
        ("3. 4-GPU Specialization & Domain-Affinity Queues",
         "GPU 0 handles Linear Infra (Metro/Roads), GPU 1 handles Vertical Towers, GPU 2 handles Industrial/Marine, and GPU 3 powers Interactive Search & VLM audits—keeping BERT text prompts permanently cached in VRAM."),
        ("4. Asynchronous 64-Core Render Pool & nvJPEG",
         "Interactive JSON bounding boxes stream to all 20 users via WebSockets in ~64.5 ms, while a 64-core CPU pool and nvJPEG hardware decoders bake 4K PNGs to disk asynchronously without blocking the GPUs.")
    ]
    new_s5 = add_full_bleed_slide(prs, s5_title, s5_sub, IMG_H200, s5_sections)

    # --- SLIDE 6 (Slide 18): MULTI-TENANT 3D BIM, GIS MAPS & CONCURRENT SYNC ---
    s6_title = "Multi-Tenant 3D BIM, Self-Hosted GIS & Concurrent Sync"
    s6_sub = "Client-side WebGL 3D BIM, PostGIS + Martin vector map tiles, and PostgreSQL Row-Level Security—scaling to 100+ users with 0% GPU overhead."
    s6_sections = [
        ("1. Client-Side 3D BIM (glTF LOD Streaming)",
         "Raw 1.5 GB IFC/Revit models are decimated once into 25 MB glTF / 3D Tiles and rendered at 60 FPS on the user's laptop via Three.js/WebGL. The server only pushes lightweight JSON state updates (e.g. IfcColumn_P102 -> Green)."),
        ("2. Self-Hosted GIS Vector Tiles (PostGIS + Martin)",
         "Replaces public tile dependencies with PostGIS spatial tables and Martin vector tiles cached in Nginx RAM. Map pan/zoom latency scales at just +0.29 ms per concurrent user (~30.5 ms for 100 simultaneous users)."),
        ("3. Multi-Tenancy, JWT Auth & Row-Level Security",
         "Strict Organization -> User (Admin/Engineer/Viewer) -> Project hierarchy. JWT tokens, PostgreSQL Row-Level Security (RLS), and 15-minute MinIO presigned S3 URLs guarantee complete cross-tenant data isolation."),
        ("4. Zero-Collision Concurrent Chainage Updates",
         "Replaces monolithic data.json files with ACID PostgreSQL transactions. When multiple engineers upload different photos to the same project simultaneously, both rows insert safely and update the Chainage Graph live.")
    ]
    new_s6 = add_full_bleed_slide(prs, s6_title, s6_sub, IMG_BIM_GIS, s6_sections)

    # Reorder the newly added slides:
    # e1..e4 -> Slides 7, 8, 9, 10 (indices 6, 7, 8, 9)
    # e5..e6 -> Slides 17, 18 (indices 16, 17, right before Under The Hood & THANK YOU)
    sldIdLst = prs.slides._sldIdLst
    e6 = sldIdLst[-1]
    e5 = sldIdLst[-2]
    e4 = sldIdLst[-3]
    e3 = sldIdLst[-4]
    e2 = sldIdLst[-5]
    e1 = sldIdLst[-6]

    for elem in (e6, e5, e4, e3, e2, e1):
        sldIdLst.remove(elem)

    # Insert Geo/Logistics/Canopy right after Slide 6 (indices 6, 7, 8, 9)
    sldIdLst.insert(6, e1)
    sldIdLst.insert(7, e2)
    sldIdLst.insert(8, e3)
    sldIdLst.insert(9, e4)

    # Insert Enterprise H200 & BIM/GIS right before Under The Hood (indices 16, 17)
    sldIdLst.insert(16, e5)
    sldIdLst.insert(17, e6)

    print("Reordered slides. New count:", len(prs.slides))

    # --- UPDATE SLIDE 19 (Under The Hood - Card 2) ---
    # In the 20-slide presentation, Under The Hood is slide 19 (index 18)
    slide_hood = prs.slides[18]
    print("Slide 17 title:", slide_hood.shapes[1].text_frame.paragraphs[0].text)

    # Update Card 2 (Geospatial & Subsurface Engine)
    for s in slide_hood.shapes:
        if s.has_text_frame and ("2. Geospatial" in s.text_frame.text or "EXIF Telemetry" in s.text_frame.text):
            tf = s.text_frame
            tf.clear()
            p0 = tf.paragraphs[0]
            p0.text = "2. Geospatial & Subsurface Engine"
            p0.font.name = "Georgia"
            p0.font.size = Pt(13)
            p0.font.bold = True
            p0.font.color.rgb = TEXT_TITLE

            items = [
                ("Drone GPS & Telemetry", "Extracts latitude, longitude, altitude, and gimbal pitch from EXIF."),
                ("Subsurface Lithology Engine", "GSI 1:50k & SoilGrids micro-zonation calculating dynamic SBC and refusal."),
                ("Digital Elevation Contours", "SRTM 30m terrain isolines with CPWD DSR earthwork expenditure estimation."),
                ("Logistics & Canopy Routing", "OSRM haul distance routing and ESA WorldCover satellite environmental compliance.")
            ]
            for head, body in items:
                ph = tf.add_paragraph()
                ph.text = head
                ph.font.name = "Georgia"
                ph.font.size = Pt(10.5)
                ph.font.bold = True
                ph.font.color.rgb = TEXT_TITLE
                ph.space_before = Pt(5)

                pb = tf.add_paragraph()
                pb.text = body
                pb.font.name = "Segoe UI"
                pb.font.size = Pt(9.5)
                pb.font.color.rgb = TEXT_BODY
                pb.space_before = Pt(1)

            print("Updated Under The Hood Geospatial Card successfully!")

    # Save to all target presentation paths
    targets = [
        r"C:\Users\ASUS\Desktop\Universal_Construction_Monitoring_AI_and_Geo.pptx",
        r"C:\Users\ASUS\Desktop\Universal_Construction_Monitoring_Overview.pptx",
        r"C:\Users\ASUS\Desktop\construction monitoring\Universal_Construction_Monitoring_Overview.pptx"
    ]
    for target in targets:
        prs.save(target)
        print("Saved updated presentation to:", target)

if __name__ == "__main__":
    update_presentation()
