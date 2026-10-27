from pathlib import Path

# 1. Update index.html
p_html = Path(r"C:\Users\ASUS\Desktop\construction monitoring\ui\index.html")
html_text = p_html.read_text(encoding="utf-8")
html_text = html_text.replace("STEP 1 OF 9 · WELCOME", "STEP 1 OF 10 · WELCOME")
html_text = html_text.replace("9-Step Interactive Stepper Bar", "10-Step Interactive Stepper Bar")
p_html.write_text(html_text, encoding="utf-8")
print("Updated index.html to 10 steps!")

# 2. Update tutorial.js
p_js = Path(r"C:\Users\ASUS\Desktop\construction monitoring\ui\tutorial.js")
js_text = p_js.read_text(encoding="utf-8")
has_crlf = "\r\n" in js_text
def norm(t):
    return t.replace("\n", "\r\n") if has_crlf else t.replace("\r\n", "\n")

# Update tags OF 9 -> OF 10
js_text = js_text.replace("STEP 1 OF 9 · WELCOME", "STEP 1 OF 10 · WELCOME")
js_text = js_text.replace("STEP 2 OF 9 · STARTING OUT", "STEP 2 OF 10 · STARTING OUT")
js_text = js_text.replace("STEP 3 OF 9 · ADDING PHOTOS", "STEP 3 OF 10 · ADDING PHOTOS")
js_text = js_text.replace("STEP 4 OF 9 · WORK AREA", "STEP 4 OF 10 · WORK AREA")
js_text = js_text.replace("STEP 5 OF 9 · SPOTTING CONCRETE", "STEP 5 OF 10 · SPOTTING CONCRETE")
js_text = js_text.replace("STEP 6 OF 9 · SEARCH TOOL", "STEP 6 OF 10 · SEARCH TOOL")
js_text = js_text.replace("STEP 7 OF 9 · PROGRESS SCORE", "STEP 7 OF 10 · PROGRESS SCORE")
js_text = js_text.replace("STEP 8 OF 9 · DRONE MAP", "STEP 8 OF 10 · DRONE MAP")

# Update Step 9 and add Step 10
old_step_9 = norm("""    {
      tabTitle: "9. Compare Dates",
      tag: "STEP 9 OF 9 · BEFORE & AFTER",
      title: "Compare Two Days & Make a Report",
      desc: "Put two dates side-by-side to see what got built, and create a report for your boss.",
      whatToDo: `
        <ul>
          <li><strong>1. Click Compare Dates:</strong> Puts two photos side by side.</li>
          <li><strong>2. Pick Old Day &amp; New Day:</strong> Select Day A (earlier) and Day B (today).</li>
          <li><strong>3. Click Show New Parts:</strong> Anything built between those days lights up in bright green!</li>
          <li><strong>4. Click Make Presentation:</strong> Creates simple slides or a PDF report in one click.</li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>Simple Scorecard:</strong> Shows exactly what was added (like <em>\"+1 New Pillar, +2 New Beams\"</em>).</li>
          <li><strong>Clear Proof:</strong> Photographic proof of what the workers built this week.</li>
          <li><strong>Ready for Bosses:</strong> Clean slides ready to show the client or manager.</li>
        </ul>
      `,
      render: renderStepDelta,
    },""")

new_step_9_and_10 = norm("""    {
      tabTitle: "9. Compare Dates",
      tag: "STEP 9 OF 10 · BEFORE & AFTER",
      title: "Compare Two Days (Before & After)",
      desc: "Put two inspection dates side-by-side to see what was built, and watch newly added concrete light up in green!",
      whatToDo: `
        <ul>
          <li><strong>1. Click Compare Dates:</strong> Puts two photos side by side on your screen.</li>
          <li><strong>2. Pick Earlier Day &amp; Later Day:</strong> Select Day A (baseline survey) and Day B (new survey).</li>
          <li><strong>3. Click Show New Parts:</strong> Any newly built pillar or beam lights up in bright glowing green!</li>
          <li><strong>4. Check the Delta Numbers:</strong> See exact counts of what was added (like +1 New Pillar, +2 New Beams).</li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>Side-by-Side View:</strong> The earlier photo sits on the left, and the newer photo sits on the right.</li>
          <li><strong>Green Highlights:</strong> New concrete elements are highlighted so you can spot them in a fraction of a second.</li>
          <li><strong>Honest Proof:</strong> Gives you photographic proof of what the construction crew finished between dates.</li>
        </ul>
      `,
      render: renderStepDelta,
    },
    {
      tabTitle: "10. Presentations",
      tag: "STEP 10 OF 10 · SLIDES & PDF",
      title: "1-Click Presentations & PDF Reports",
      desc: "Turn your site photos and progress numbers into beautiful slide decks or printable PDF reports in one click.",
      whatToDo: `
        <ul>
          <li><strong>1. Click Make Presentation:</strong> Find the <strong>Make Presentation</strong> button in the top bar.</li>
          <li><strong>2. Pick Your Slide Blocks:</strong> Choose what to include: Cover Page, Executive Summary, Photo Gallery, Progress Charts, Drone Map, or Audit Table.</li>
          <li><strong>3. Choose a Look:</strong> Pick a clean theme (Modern Executive, Blueprint, or Clean Report) and pick which photos to include.</li>
          <li><strong>4. Click Generate:</strong> Play your fullscreen presentation or click <strong>Export PDF</strong> to print!</li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>No Manual PowerPoint Work:</strong> The app writes the summary, inserts the photos, and builds the charts automatically.</li>
          <li><strong>Fullscreen Slide Deck:</strong> Use your arrow keys to step through slides during client or manager meetings.</li>
          <li><strong>Printable Document View:</strong> Switch to document mode to print a neat multi-page report ready for sign-offs.</li>
        </ul>
      `,
      render: renderStepPresentation,
    },""")

assert old_step_9 in js_text, "old_step_9 not found in tutorial.js"
js_text = js_text.replace(old_step_9, new_step_9_and_10, 1)

# Add renderStepPresentation function right after renderStepDelta
presentation_renderer = norm("""  function renderStepPresentation(container) {
    let currentSlide = "cover";
    let currentTheme = "executive";

    const SLIDE_DATA = {
      cover: `
        <div style="height:100%;display:flex;flex-direction:column;justify-content:center;padding:32px 40px;background:#0f172a;color:#ffffff;border-radius:6px;text-align:left;">
          <div style="font-size:11px;font-weight:700;color:#38bdf8;text-transform:uppercase;letter-spacing:1px;margin-bottom:8px;">Executive Progress Deck</div>
          <h2 style="font-size:26px;font-weight:800;color:#ffffff;margin:0 0 8px;line-height:1.2;">Chennai Metro Viaduct — Corridor 3</h2>
          <div style="font-size:14px;color:#94a3b8;margin-bottom:24px;">OMR Line Phase II Construction Progress Review</div>
          <div style="display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:#cbd5e1;border-top:1px solid #334155;padding-top:16px;">
            <span>Inspection Date: <strong>April 1, 2026</strong></span>
            <span>·</span>
            <span>Surveyor: <strong>Site Operations</strong></span>
            <span>·</span>
            <span>Status: <strong style="color:#4ade80;">Stage 5 In-Progress</strong></span>
          </div>
        </div>
      `,
      summary: `
        <div style="height:100%;display:flex;flex-direction:column;padding:24px 28px;background:#ffffff;border-radius:6px;text-align:left;">
          <div style="font-size:11px;font-weight:700;color:#0284c7;text-transform:uppercase;letter-spacing:0.5px;margin-bottom:4px;">Slide 2: Executive Overview</div>
          <h3 style="font-size:18px;font-weight:700;color:#0f172a;margin:0 0 14px;">Key Infrastructure Highlights</h3>
          <div style="display:grid;grid-template-columns:repeat(3, 1fr);gap:12px;margin-bottom:16px;">
            <div style="background:#f0fdf4;border:1px solid #bbf7d0;padding:12px;border-radius:6px;">
              <div style="font-size:11px;color:#16a34a;font-weight:700;">Foundation</div>
              <div style="font-size:20px;font-weight:800;color:#15803d;margin-top:2px;">100% Complete</div>
              <div style="font-size:10.5px;color:#64748b;margin-top:2px;">All pile caps cast</div>
            </div>
            <div style="background:#f0fdf4;border:1px solid #bbf7d0;padding:12px;border-radius:6px;">
              <div style="font-size:11px;color:#16a34a;font-weight:700;">Pier Columns</div>
              <div style="font-size:20px;font-weight:800;color:#15803d;margin-top:2px;">100% Complete</div>
              <div style="font-size:10.5px;color:#64748b;margin-top:2px;">19 vertical piers erected</div>
            </div>
            <div style="background:#fef3c7;border:1px solid #fde68a;padding:12px;border-radius:6px;">
              <div style="font-size:11px;color:#b45309;font-weight:700;">Active Stage</div>
              <div style="font-size:20px;font-weight:800;color:#b45309;margin-top:2px;">Stage 5 Plinth</div>
              <div style="font-size:10.5px;color:#64748b;margin-top:2px;">Track slab casting ongoing</div>
            </div>
          </div>
          <div style="background:#f8fafc;border:1px solid #e2e8f0;padding:12px 14px;border-radius:6px;font-size:12px;color:#334155;line-height:1.5;">
            <strong>Narrative Summary:</strong> Active works ongoing at Stage 5: Viaduct Deck &amp; Plinth. Substructure and girder spans verified complete in Kottivakkam sector. Total site infrastructure count stands at 24 elements with zero safety incidents reported.
          </div>
        </div>
      `,
      gallery: `
        <div style="height:100%;display:flex;flex-direction:column;padding:20px 24px;background:#ffffff;border-radius:6px;text-align:left;">
          <div style="font-size:11px;font-weight:700;color:#0284c7;text-transform:uppercase;letter-spacing:0.5px;margin-bottom:4px;">Slide 3: Picture Gallery</div>
          <h3 style="font-size:18px;font-weight:700;color:#0f172a;margin:0 0 12px;">Verified Inspection Photographs</h3>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;flex:1;">
            <div style="background:#0f172a;border-radius:6px;overflow:hidden;position:relative;">
              <img src="${DEMO_ASSETS.annotated}" style="width:100%;height:100%;object-fit:cover;">
              <div style="position:absolute;bottom:6px;left:6px;background:rgba(15,23,42,0.85);padding:3px 8px;border-radius:4px;color:#ffffff;font-size:10px;">
                CMRL Image (1) · Kottivakkam Sec 1
              </div>
            </div>
            <div style="background:#0f172a;border-radius:6px;overflow:hidden;position:relative;">
              <img src="${DEMO_ASSETS.image28}" style="width:100%;height:100%;object-fit:cover;">
              <div style="position:absolute;bottom:6px;left:6px;background:rgba(15,23,42,0.85);padding:3px 8px;border-radius:4px;color:#ffffff;font-size:10px;">
                CMRL Image (28) · Sholinganallur Sec 1
              </div>
            </div>
          </div>
        </div>
      `,
      charts: `
        <div style="height:100%;display:flex;flex-direction:column;padding:20px 24px;background:#ffffff;border-radius:6px;text-align:left;">
          <div style="font-size:11px;font-weight:700;color:#0284c7;text-transform:uppercase;letter-spacing:0.5px;margin-bottom:4px;">Slide 4: Progress Trajectory</div>
          <h3 style="font-size:18px;font-weight:700;color:#0f172a;margin:0 0 14px;">Element Quantities &amp; Milestone Completion</h3>
          <div style="display:flex;flex-direction:column;gap:10px;">
            <div>
              <div style="display:flex;justify-content:space-between;font-size:11.5px;font-weight:600;margin-bottom:3px;">
                <span>Stage 1: Piling &amp; Foundation</span>
                <span style="color:#16a34a;">100% Completed</span>
              </div>
              <div style="height:8px;background:#e2e8f0;border-radius:4px;overflow:hidden;"><div style="width:100%;height:100%;background:#16a34a;"></div></div>
            </div>
            <div>
              <div style="display:flex;justify-content:space-between;font-size:11.5px;font-weight:600;margin-bottom:3px;">
                <span>Stage 2: Pier Substructure</span>
                <span style="color:#16a34a;">100% Completed</span>
              </div>
              <div style="height:8px;background:#e2e8f0;border-radius:4px;overflow:hidden;"><div style="width:100%;height:100%;background:#16a34a;"></div></div>
            </div>
            <div>
              <div style="display:flex;justify-content:space-between;font-size:11.5px;font-weight:600;margin-bottom:3px;">
                <span>Stage 3: Pier Cap Crosshead</span>
                <span style="color:#16a34a;">100% Completed</span>
              </div>
              <div style="height:8px;background:#e2e8f0;border-radius:4px;overflow:hidden;"><div style="width:100%;height:100%;background:#16a34a;"></div></div>
            </div>
            <div>
              <div style="display:flex;justify-content:space-between;font-size:11.5px;font-weight:600;margin-bottom:3px;">
                <span>Stage 4: Girder Superstructure</span>
                <span style="color:#16a34a;">100% Completed</span>
              </div>
              <div style="height:8px;background:#e2e8f0;border-radius:4px;overflow:hidden;"><div style="width:100%;height:100%;background:#16a34a;"></div></div>
            </div>
            <div>
              <div style="display:flex;justify-content:space-between;font-size:11.5px;font-weight:600;margin-bottom:3px;">
                <span>Stage 5: Viaduct Deck &amp; Plinth</span>
                <span style="color:#f59e0b;">60% In-Progress</span>
              </div>
              <div style="height:8px;background:#e2e8f0;border-radius:4px;overflow:hidden;"><div style="width:60%;height:100%;background:#f59e0b;"></div></div>
            </div>
          </div>
        </div>
      `
    };

    function updatePresentationView() {
      const stage = container.querySelector("#tutSlideStage");
      if (stage) {
        stage.innerHTML = SLIDE_DATA[currentSlide] || SLIDE_DATA.cover;
      }
      container.querySelectorAll(".tut-slide-select-btn").forEach(btn => {
        btn.classList.toggle("active", btn.dataset.slide === currentSlide);
      });
      container.querySelectorAll(".tut-theme-btn").forEach(btn => {
        btn.classList.toggle("active", btn.dataset.theme === currentTheme);
      });
    }

    container.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:16px;">
        
        <!-- Top Toolbar: Theme & Slide Block Chooser -->
        <div class="tut-spotlight" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;padding:14px;">
          <div class="tut-callout-badge">Presentation Builder Controls</div>
          <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;margin-bottom:12px;">
            <div style="font-size:13px;font-weight:700;color:#0f172a;">Click slide buttons to test preview:</div>
            <div style="display:flex;gap:6px;align-items:center;">
              <span style="font-size:11.5px;color:#64748b;font-weight:600;margin-right:4px;">Theme:</span>
              <button type="button" class="tut-layer-btn tut-theme-btn active" data-theme="executive">Executive</button>
              <button type="button" class="tut-layer-btn tut-theme-btn" data-theme="blueprint">Blueprint</button>
              <button type="button" class="tut-layer-btn tut-theme-btn" data-theme="report">Report</button>
            </div>
          </div>

          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="tut-layer-btn tut-slide-select-btn active" data-slide="cover">Slide 1: Cover Page</button>
            <button type="button" class="tut-layer-btn tut-slide-select-btn" data-slide="summary">Slide 2: Executive Summary</button>
            <button type="button" class="tut-layer-btn tut-slide-select-btn" data-slide="gallery">Slide 3: Picture Gallery</button>
            <button type="button" class="tut-layer-btn tut-slide-select-btn" data-slide="charts">Slide 4: Progress Charts</button>
          </div>
        </div>

        <!-- Live Slide Preview Window -->
        <div class="tut-spotlight" style="background:#f1f5f9;border:1.5px solid #cbd5e1;border-radius:8px;padding:16px;box-shadow:0 4px 12px rgba(0,0,0,0.06);">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;font-size:12px;">
            <span style="font-weight:700;color:#334155;">Slide Preview (16:9 Screen Format)</span>
            <div style="display:flex;gap:8px;">
              <span class="tut-badge-chip" style="background:#ffffff;border:1px solid #cbd5e1;color:#0f172a;">Document View</span>
              <span class="tut-badge-chip" style="background:#0284c7;color:#ffffff;">Export PDF Ready</span>
            </div>
          </div>
          <div id="tutSlideStage" style="width:100%;height:320px;border-radius:6px;overflow:hidden;box-shadow:0 4px 16px rgba(0,0,0,0.12);">
            ${SLIDE_DATA.cover}
          </div>
        </div>

        <!-- Final Finish Action Card -->
        <div style="background:#ffffff;border:1.5px solid #0284c7;border-radius:10px;padding:20px;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:14px;box-shadow:0 4px 16px rgba(2,132,199,0.1);">
          <div>
            <h4 style="font-size:16px;font-weight:700;color:#0f172a;margin:0 0 4px;">Walkthrough Complete! Ready to use it on your project?</h4>
            <p style="font-size:13px;color:#475569;margin:0;">Open the real project in the Inspector to try out all tools, click Make Presentation, or create your own job site.</p>
          </div>
          <div style="display:flex;gap:10px;">
            <button type="button" id="tutCtaInspectBtn2" class="tut-nav-btn primary" style="font-size:13px;padding:10px 20px;">
              <span>Open Real Project</span>
            </button>
            <button type="button" id="tutCtaHomeBtn2" class="tut-nav-btn ghost" style="font-size:13px;padding:10px 18px;">
              <span>Back to Home</span>
            </button>
          </div>
        </div>

      </div>
    `;

    container.querySelectorAll(".tut-slide-select-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        currentSlide = btn.dataset.slide;
        updatePresentationView();
      });
    });

    container.querySelectorAll(".tut-theme-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        currentTheme = btn.dataset.theme;
        updatePresentationView();
      });
    });

    container.querySelector("#tutCtaInspectBtn2")?.addEventListener("click", () => {
      if (typeof selectProject === "function") {
        selectProject({ id: "omr-metro-2", name: "omr metro 2" });
      }
      if (typeof showInspectorView === "function") {
        showInspectorView();
      }
    });

    container.querySelector("#tutCtaHomeBtn2")?.addEventListener("click", () => {
      if (typeof showHomeView === "function") {
        showHomeView();
      }
    });
  }
""")

delta_renderer_end = norm("    container.querySelector(\"#tutCtaHomeBtn\")?.addEventListener(\"click\", () => {\n      if (typeof showHomeView === \"function\") {\n        showHomeView();\n      }\n    });\n  }\n")
assert delta_renderer_end in js_text, "delta_renderer_end not found"
js_text = js_text.replace(delta_renderer_end, delta_renderer_end + "\n" + presentation_renderer, 1)

p_js.write_text(js_text, encoding="utf-8")
print("SUCCESS: Added Step 10 Make Presentation to tutorial.js!")
