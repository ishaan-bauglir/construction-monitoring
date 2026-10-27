/* ==========================================================================
   Site Progress UI — Super Simple How It Works Guide
   Plain English vocabulary that anyone (even a 5-year-old!) can understand.
   Uses sample photos from the Chennai Metro project.
   ========================================================================== */

(function () {
  "use strict";

  let currentStep = 0;
  let tutMapInstance = null;
  let activeDemoLayer = "annotated";

  const DEMO_BASE = "/projects/omr-metro-2";
  const DEMO_ASSETS = {
    original: `${DEMO_BASE}/uploads/CMRL_Image_1_.jpg`,
    annotated: `${DEMO_BASE}/outputs/CMRL_Image_1__annotated.png`,
    masks: `${DEMO_BASE}/outputs/CMRL_Image_1__masks.png`,
    boxes: `${DEMO_BASE}/outputs/CMRL_Image_1__boxes.png`,
    image12: `${DEMO_BASE}/outputs/CMRL_Image_12__annotated.png`,
    image21: `${DEMO_BASE}/outputs/CMRL_Image_21__annotated.png`,
    image28: `${DEMO_BASE}/outputs/CMRL_Image_28__annotated.png`,
  };

  const STEPS = [
    {
      tabTitle: "1. The Big Picture",
      tag: "STEP 1 OF 10 · WELCOME",
      title: "How This App Works",
      desc: "You take pictures of your construction site. The computer spots the concrete parts and shows you what got built!",
      whatToDo: `
        <ul>
          <li><strong>1. Take Pictures:</strong> Fly a drone or walk around with a camera to take pictures of your site.</li>
          <li><strong>2. Drop Them Here:</strong> Just drag your photos into the app. You don't even have to rename them!</li>
          <li><strong>3. Computer Spots the Parts:</strong> The computer looks at the pictures and finds the pillars, beams, and slabs.</li>
          <li><strong>4. See the Score:</strong> Check the scorecard to see how much of the job is finished.</li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>Bright Colors (Center):</strong> The computer colors in the concrete parts like a coloring book so you can't miss them.</li>
          <li><strong>Green Timeline Bar (Top):</strong> Shows survey progress. Click any tick on the green bar to see pictures taken on that exact date and time.</li>
          <li><strong>Map Viewer (Right):</strong> Shows where the drone was flying in the sky for each photo.</li>
          <li><strong>Traffic Light Scores (Bottom):</strong> Green means 100% finished! Yellow means workers are building it right now.</li>
        </ul>
      `,
      render: renderStepOverview,
    },
    {
      tabTitle: "2. Start a Site",
      tag: "STEP 2 OF 10 · STARTING OUT",
      title: "Pick What You're Building",
      desc: "Tell the app what kind of project you have so it knows what to look for.",
      whatToDo: `
        <ul>
          <li><strong>1. Click New Job Site:</strong> On the home page, click the green <strong>New Job Site</strong> button.</li>
          <li><strong>2. Name Your Project:</strong> Type in a name (like <em>City Metro Line</em> or <em>Main Street Bridge</em>).</li>
          <li><strong>3. Pick What You're Building:</strong> Choose Metro, Building, Road, or Bridge.</li>
          <li><strong>4. Hit Create:</strong> Click <strong>Create Workspace</strong> and your new site is ready to go!</li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>If you pick Metro:</strong> The computer looks for concrete pillars, pillar tops, and big bridge beams.</li>
          <li><strong>If you pick Building:</strong> It looks for foundation dirt, walls, floors, and roofs.</li>
          <li><strong>Road Sections:</strong> The app splits long roads into bite-sized 100-meter chunks so it's super easy to track.</li>
        </ul>
      `,
      render: renderStepSetup,
    },
    {
      tabTitle: "3. Add Photos",
      tag: "STEP 3 OF 10 · ADDING PHOTOS",
      title: "Just Drop Your Photos In",
      desc: "No typing dates or sorting folders. The app reads the time and GPS location right from the photos.",
      whatToDo: `
        <ul>
          <li><strong>1. Drag and Drop:</strong> Grab your photos from your computer and drop them into the big box on the left.</li>
          <li><strong>2. Drop 1 or 100+:</strong> You can drop a single picture or an entire folder from your drone's memory card.</li>
          <li><strong>3. Automatic Order:</strong> The app puts them in order from morning to afternoon, day by day, automatically.</li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>Photo Cards on the Left:</strong> Each picture shows a tiny preview, what time it was taken, and what road section it belongs to.</li>
          <li><strong>Green Checkmark:</strong> Means the computer finished checking that picture.</li>
          <li><strong>Organized by Days:</strong> Photos from today and photos from last month stay neat and separated.</li>
        </ul>
      `,
      render: renderStepIngestion,
    },
    {
      tabTitle: "4. Circle the Site",
      tag: "STEP 4 OF 10 · WORK AREA",
      title: "Draw a Line Around Your Real Site",
      desc: "Draw a simple fence line so passing cars and neighboring buildings don't trick the computer.",
      whatToDo: `
        <ul>
          <li><strong>1. Look at the Popup:</strong> Before scanning, the app shows you your photo.</li>
          <li><strong>2. Click the Pencil Tool:</strong> Click and drag with your mouse to draw a line around your real work area.</li>
          <li><strong>3. Click Confirm:</strong> Tell the computer: <em>\"Only count the concrete inside this line!\"</em></li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>Cars on the street?</strong> Ignored! They won't confuse the computer.</li>
          <li><strong>Houses next door?</strong> Ignored! Only YOUR project gets counted.</li>
          <li><strong>Accurate Numbers:</strong> This makes sure your progress numbers are 100% honest and correct.</li>
        </ul>
      `,
      render: renderStepPerimeter,
    },
    {
      tabTitle: "5. See Colors",
      tag: "STEP 5 OF 10 · SPOTTING CONCRETE",
      title: "Colors Show What Got Built",
      desc: "The computer highlights the concrete pieces like coloring in a coloring book. Try clicking the buttons below!",
      whatToDo: `
        <ul>
          <li><strong>1. Click Run Detection:</strong> The computer scans the picture in a few seconds.</li>
          <li><strong>2. Try the Buttons Below:</strong> Click <em>Original Photo</em>, <em>Colored Parts</em>, <em>Solid Colors</em>, or <em>Boxes</em>.</li>
          <li><strong>3. Watch it Change:</strong> See how the computer draws lines right around every piece of concrete!</li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>Brown (Ground Base):</strong> The concrete footings in the dirt.</li>
          <li><strong>Red (Tall Pillars):</strong> The round concrete posts standing up.</li>
          <li><strong>Orange (Pillar Tops):</strong> The flat shelf resting on top of each pillar.</li>
          <li><strong>Purple (Big Beams):</strong> The long bridge beams placed between pillars.</li>
          <li><strong>Blue (Top Track Deck):</strong> The flat road on top where trains will run.</li>
        </ul>
      `,
      render: renderStepLayers,
    },
    {
      tabTitle: "6. Find Anything",
      tag: "STEP 6 OF 10 · SEARCH TOOL",
      title: "Search for Anything on Your Site",
      desc: "Want to find scaffolding, cracks, steel rebar, or trucks? Just type the word into the search box and the computer spots it immediately!",
      whatToDo: `
        <ul>
          <li><strong>1. Find the Search Box:</strong> Look for the <strong>Find Anything</strong> box on the left rail.</li>
          <li><strong>2. Type What You Need:</strong> Type any word (like <em>scaffolding</em>, <em>cracks</em>, <em>steel rebar</em>, <em>workers</em>, or <em>trucks</em>).</li>
          <li><strong>3. Pick Search Speed:</strong> Deep Scan checks tiny details (like cracks or rebar); Fast does a quick scan.</li>
          <li><strong>4. Click Search:</strong> The computer scans the image and highlights matching items with clear boxes!</li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>Not Limited to Concrete:</strong> You can search for safety gear, construction tools, vehicles, or site damage.</li>
          <li><strong>Instant Inspection:</strong> Clicking any search result zooms right in on that spot so you can inspect it up close.</li>
          <li><strong>No Training Needed:</strong> You don't have to train a new computer model. Just type any English word!</li>
        </ul>
      `,
      render: renderStepSearch,
    },
    {
      tabTitle: "7. Check Progress",
      tag: "STEP 7 OF 10 · PROGRESS SCORE",
      title: "Check What's Done and What's Left",
      desc: "Look at the scorecard below the picture. It tells you with simple colors what is finished.",
      whatToDo: `
        <ul>
          <li><strong>1. Look Below the Photo:</strong> Scroll down to see the Progress Table.</li>
          <li><strong>2. Read the Columns:</strong> Each column is a section of the road (Span 1, Span 2, Span 3...).</li>
          <li><strong>3. Read the Rows:</strong> Each row is a step (Base → Pillars → Tops → Beams → Deck).</li>
          <li><strong>4. Click Any Box:</strong> Click a box to jump right to the photos from that spot!</li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>Green (All Done):</strong> This part is 100% finished in this section!</li>
          <li><strong>Yellow (Working On It):</strong> Workers are on it right now (pillars are up, waiting on the top shelf).</li>
          <li><strong>Gray (Not Started Yet):</strong> Waiting for the earlier steps to finish first.</li>
          <li><strong>Just Like Building Blocks:</strong> You can't put a roof on before the walls are built!</li>
        </ul>
      `,
      render: renderStepMatrix,
    },
    {
      tabTitle: "8. View Map",
      tag: "STEP 8 OF 10 · DRONE MAP",
      title: "See Where the Drone Was Flying",
      desc: "A real map that shows where the flying camera took every single picture.",
      whatToDo: `
        <ul>
          <li><strong>1. Open the Map:</strong> Click the <strong>Site Map</strong> button above the picture.</li>
          <li><strong>2. Move Around:</strong> Drag and zoom in on the map, just like Google Maps.</li>
          <li><strong>3. Click a Blue Dot:</strong> See the exact photo taken from that spot in the sky.</li>
        </ul>
      `,
      howToRead: `
        <ul>
          <li><strong>Blue Dots:</strong> Exactly where the drone was flying in the sky.</li>
          <li><strong>Yellow Circles:</strong> Each 100-meter section of the road.</li>
          <li><strong>Flying Height Box:</strong> Tells you how high up the drone was (like 46 meters in the air!).</li>
        </ul>
      `,
      render: renderStepMap,
    },
        {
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
    },
  ];

  /* ==================== STEP RENDERERS ==================== */

  function renderStepOverview(container) {
    container.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:16px;">
        <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:16px 20px;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px;">
          <div>
            <div style="font-size:11px;font-weight:700;color:#0284c7;text-transform:uppercase;letter-spacing:0.5px;">Sample Practice Project</div>
            <h4 style="font-size:16px;font-weight:700;color:#0f172a;margin:2px 0 0;">Chennai Metro Viaduct (OMR Line)</h4>
          </div>
          <div style="display:flex;gap:8px;">
            <span class="tut-badge-chip" style="background:#f0fdf4;color:#16a34a;border:1px solid #bbf7d0;font-size:12px;padding:4px 10px;">5 Photos Loaded</span>
            <span class="tut-badge-chip" style="background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe;font-size:12px;padding:4px 10px;">Ready to Explore</span>
          </div>
        </div>

        <div style="display:grid;grid-template-columns:250px 1fr;gap:16px;" class="tut-big-pic-grid">
          <!-- 1. Left Rail Mockup -->
          <div class="tut-spotlight" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;padding:14px;display:flex;flex-direction:column;gap:12px;">
            <div class="tut-callout-badge">1. Left Side: Your Photos</div>
            <div style="border:1.5px dashed #0284c7;background:#f0f9ff;border-radius:6px;padding:12px;text-align:center;">
              <span style="font-size:12px;font-weight:700;color:#0284c7;">Drop photos or folder here</span>
              <div style="font-size:10px;color:#64748b;margin-top:2px;">Sorted automatically by time and day</div>
            </div>
            <div style="background:#f0f9ff;border:1px solid #bae6fd;border-radius:6px;padding:8px 10px;font-size:11px;">
              <span style="font-weight:700;color:#0284c7;">Find Anything Box:</span>
              <span style="color:#334155;display:block;margin-top:2px;">Type words like "cracks" or "scaffolding" to spot items instantly.</span>
            </div>
            <div style="font-size:11px;font-weight:700;color:#475569;text-transform:uppercase;">Photo List (5 Pictures)</div>
            <div style="display:flex;flex-direction:column;gap:6px;">
              <div style="display:flex;align-items:center;gap:8px;padding:6px;background:#f8fafc;border-radius:6px;border:1px solid #e2e8f0;">
                <img src="${DEMO_ASSETS.annotated}" style="width:36px;height:28px;object-fit:cover;border-radius:3px;">
                <div>
                  <div style="font-size:11px;font-weight:700;color:#0f172a;">Metro Photo #1</div>
                  <div style="font-size:10px;color:#64748b;">Road Section 1</div>
                </div>
              </div>
              <div style="display:flex;align-items:center;gap:8px;padding:6px;background:#ffffff;border-radius:6px;border:1px solid #f1f5f9;">
                <img src="${DEMO_ASSETS.image12}" style="width:36px;height:28px;object-fit:cover;border-radius:3px;">
                <div>
                  <div style="font-size:11px;font-weight:700;color:#0f172a;">Metro Photo #2</div>
                  <div style="font-size:10px;color:#64748b;">Road Section 2</div>
                </div>
              </div>
            </div>
          </div>

          <!-- Main Right Area: Green Bar on top, Photo Viewer + Map Viewer side-by-side -->
          <div style="display:flex;flex-direction:column;gap:14px;">
            
            <!-- 2. Green Bar Thing on Top -->
            <div class="tut-spotlight" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;padding:12px;">
              <div class="tut-callout-badge">2. Top: Green Timeline Bar (Day-by-Day Photos)</div>
              <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;">
                <span style="font-size:12px;font-weight:700;color:#0f172a;">Section Timeline: Click any tick to check photos day-by-day</span>
                <span class="tut-badge-chip" style="background:#dcfce7;color:#15803d;font-size:11px;">100% Complete</span>
              </div>
              <div style="background:#ffffff;border-radius:6px;overflow:hidden;border:1px solid #e2e8f0;box-shadow:0 1px 3px rgba(0,0,0,0.05);">
                <img src="/ui/images/green-timeline-bar.png" style="width:100%;max-height:90px;object-fit:cover;display:block;">
              </div>
            </div>

            <!-- 3 & 4. Center Photo Viewer + Right Map Viewer Side-by-Side -->
            <div style="display:grid;grid-template-columns:1fr 290px;gap:14px;" class="tut-big-pic-center-grid">
              
              <!-- 3. Center: Big Photo Viewer -->
              <div class="tut-spotlight" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;padding:14px;display:flex;flex-direction:column;gap:10px;">
                <div class="tut-callout-badge">3. Center: Big Photo Viewer</div>
                <div style="display:flex;align-items:center;justify-content:space-between;">
                  <div style="font-size:12.5px;font-weight:700;color:#0f172a;">Looking at: Metro Photo #1 (Road Section 1)</div>
                  <span class="tut-badge-chip" style="background:#dcfce7;color:#15803d;font-size:11px;">Top Deck Level</span>
                </div>
                <div style="position:relative;background:#0f172a;border-radius:6px;overflow:hidden;height:270px;display:flex;align-items:center;justify-content:center;">
                  <img src="${DEMO_ASSETS.annotated}" style="width:100%;height:100%;object-fit:contain;">
                  <div style="position:absolute;bottom:8px;left:8px;background:rgba(15,23,42,0.85);backdrop-filter:blur(4px);padding:4px 10px;border-radius:6px;color:#ffffff;font-size:10.5px;">
                    Found: 1 Ground Base · 5 Pillars · 1 Pillar Top · 6 Beams
                  </div>
                </div>
              </div>

              <!-- 4. Right: Map Viewer -->
              <div class="tut-spotlight" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;padding:14px;display:flex;flex-direction:column;gap:10px;">
                <div class="tut-callout-badge">4. Right Side: Drone Map Viewer</div>
                <div style="font-size:12.5px;font-weight:700;color:#0f172a;">Drone Flying Spot</div>
                <div style="background:#0f172a;border-radius:6px;overflow:hidden;height:270px;border:1px solid #e2e8f0;">
                  <img src="/ui/images/map-viewer-sample.png" style="width:100%;height:100%;object-fit:cover;display:block;">
                </div>
              </div>

            </div>

          </div>
        </div>

        <!-- 5. Bottom: Progress Scoreboard -->
        <div class="tut-spotlight" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;padding:14px;">
          <div class="tut-callout-badge">5. Bottom: Progress Scoreboard</div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <span style="font-size:12px;font-weight:700;color:#0f172a;">Progress Along the Metro Line</span>
            <div style="display:flex;gap:10px;font-size:11px;">
              <span><span style="display:inline-block;width:8px;height:8px;background:#16a34a;border-radius:2px;"></span> Green = All Done</span>
              <span><span style="display:inline-block;width:8px;height:8px;background:#f59e0b;border-radius:2px;"></span> Yellow = In Progress</span>
              <span><span style="display:inline-block;width:8px;height:8px;background:#cbd5e1;border-radius:2px;"></span> Gray = Up Next</span>
            </div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(4, 1fr);gap:8px;">
            <div style="background:#f8fafc;padding:8px;border-radius:6px;border:1px solid #e2e8f0;text-align:center;">
              <div style="font-size:11px;font-weight:700;">Section 1 (Kottivakkam)</div>
              <div style="margin-top:4px;"><span class="tut-stage-cell done">Finished!</span></div>
            </div>
            <div style="background:#f8fafc;padding:8px;border-radius:6px;border:1px solid #e2e8f0;text-align:center;">
              <div style="font-size:11px;font-weight:700;">Section 2 (Kottivakkam)</div>
              <div style="margin-top:4px;"><span class="tut-stage-cell active">Placing Beams</span></div>
            </div>
            <div style="background:#f8fafc;padding:8px;border-radius:6px;border:1px solid #e2e8f0;text-align:center;">
              <div style="font-size:11px;font-weight:700;">Section 3 (Sholinganallur)</div>
              <div style="margin-top:4px;"><span class="tut-stage-cell active">Pillar Tops</span></div>
            </div>
            <div style="background:#f8fafc;padding:8px;border-radius:6px;border:1px solid #e2e8f0;text-align:center;">
              <div style="font-size:11px;font-weight:700;">Section 4 (Sholinganallur)</div>
              <div style="margin-top:4px;"><span class="tut-stage-cell done">Pillars Done</span></div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function renderStepSetup(container) {
    container.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:16px;">
        <div class="tut-spotlight" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:24px;max-width:800px;margin:0 auto;width:100%;">
          <div class="tut-callout-badge">Start a New Job Site</div>
          <div style="display:flex;align-items:center;gap:10px;margin-bottom:16px;padding-bottom:12px;border-bottom:1px solid #f1f5f9;">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#0284c7" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline></svg>
            <h3 style="font-size:16px;font-weight:700;color:#0f172a;margin:0;">Start a New Job Site</h3>
          </div>

          <div style="display:flex;flex-direction:column;gap:14px;">
            <div>
              <label style="font-size:12px;font-weight:700;color:#334155;display:block;margin-bottom:4px;">1. Project Name</label>
              <input type="text" value="OMR Metro Line (Section A)" disabled style="width:100%;padding:8px 12px;border-radius:6px;border:1px solid #0284c7;background:#f0f9ff;font-weight:600;font-size:13px;color:#0f172a;">
            </div>

            <div>
              <label style="font-size:12px;font-weight:700;color:#334155;display:block;margin-bottom:4px;">2. What are you building?</label>
              <select disabled style="width:100%;padding:8px 12px;border-radius:6px;border:1px solid #0284c7;background:#f0f9ff;font-weight:600;font-size:13px;color:#0f172a;">
                <option selected>Metro Viaduct (Pillars, Tops &amp; Beams)</option>
                <option>Building (Walls, Floors &amp; Slabs)</option>
                <option>Railway Line</option>
                <option>Road &amp; Highway</option>
                <option>Bridge</option>
              </select>
              <div style="margin-top:6px;font-size:11.5px;color:#0284c7;">
                The app will look for pillars, pillar tops, bridge beams, and track slabs.
              </div>
            </div>

            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:14px;">
              <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">
                <label style="font-size:12px;font-weight:700;color:#0f172a;display:flex;align-items:center;gap:6px;">
                  <input type="checkbox" checked disabled>
                  <span>Group nearby photos into sections</span>
                </label>
                <span class="tut-badge-chip" style="background:#e0f2fe;color:#0284c7;">Every 100 Meters</span>
              </div>
              <p style="font-size:12px;color:#475569;margin:0;line-height:1.5;">
                As the drone flies down the street, photos taken close together are automatically grouped into 100-meter sections (Span 1, Span 2, Span 3).
              </p>
            </div>

            <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:8px;">
              <button disabled class="tut-nav-btn primary" style="padding:8px 18px;font-size:12px;">Create Workspace</button>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function renderStepIngestion(container) {
    container.innerHTML = `
      <div style="display:grid;grid-template-columns:320px 1fr;gap:20px;">
        <div class="tut-spotlight" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:16px;">
          <div class="tut-callout-badge">Drop Photos Here</div>
          <div style="border:2px dashed #0284c7;background:#f0f9ff;border-radius:8px;padding:24px 16px;text-align:center;margin-bottom:16px;">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#0284c7" stroke-width="1.8" style="margin-bottom:6px;">
              <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path>
            </svg>
            <div style="font-size:13px;font-weight:700;color:#0f172a;">Drop photos or folder here</div>
            <div style="font-size:11px;color:#64748b;margin:4px 0 10px;">Drag 1 picture or a whole folder of 100+</div>
            <div style="display:flex;gap:6px;justify-content:center;">
              <span class="tut-badge-chip" style="background:#ffffff;border:1px solid #cbd5e1;color:#334155;">Pick Files</span>
              <span class="tut-badge-chip" style="background:#0284c7;color:#ffffff;">Pick Folder</span>
            </div>
          </div>

          <div style="font-size:12px;font-weight:700;color:#0f172a;margin-bottom:10px;">Your Photos (5 Added)</div>
          <div style="display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;align-items:center;gap:10px;padding:8px;background:#f0f9ff;border:1.5px solid #0284c7;border-radius:6px;">
              <img src="${DEMO_ASSETS.annotated}" style="width:44px;height:34px;object-fit:cover;border-radius:4px;">
              <div style="flex:1;">
                <div style="font-size:12px;font-weight:700;color:#0f172a;">Metro Photo #1</div>
                <div style="font-size:10.5px;color:#0284c7;font-weight:600;">Kottivakkam Section 1</div>
                <div style="font-size:10px;color:#64748b;">April 1 · 12:20 PM</div>
              </div>
              <span style="font-size:11px;font-weight:700;color:#16a34a;" title="Checked by computer">Done</span>
            </div>

            <div style="display:flex;align-items:center;gap:10px;padding:8px;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;">
              <img src="${DEMO_ASSETS.image12}" style="width:44px;height:34px;object-fit:cover;border-radius:4px;">
              <div style="flex:1;">
                <div style="font-size:12px;font-weight:700;color:#0f172a;">Metro Photo #2</div>
                <div style="font-size:10.5px;color:#475569;font-weight:600;">Kottivakkam Section 2</div>
                <div style="font-size:10px;color:#64748b;">April 1 · 12:29 PM</div>
              </div>
              <span style="font-size:11px;font-weight:700;color:#16a34a;">Done</span>
            </div>

            <div style="display:flex;align-items:center;gap:10px;padding:8px;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;">
              <img src="${DEMO_ASSETS.image21}" style="width:44px;height:34px;object-fit:cover;border-radius:4px;">
              <div style="flex:1;">
                <div style="font-size:12px;font-weight:700;color:#0f172a;">Metro Photo #3</div>
                <div style="font-size:10.5px;color:#475569;font-weight:600;">Sholinganallur Section 2</div>
                <div style="font-size:10px;color:#64748b;">April 1 · 1:12 PM</div>
              </div>
              <span style="font-size:11px;font-weight:700;color:#16a34a;">Done</span>
            </div>
          </div>
        </div>

        <div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:20px;display:flex;flex-direction:column;gap:16px;">
          <h4 style="font-size:15px;font-weight:700;color:#0f172a;margin:0;">What the App Reads from Each Photo Automatically</h4>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
            <div style="background:#f8fafc;padding:12px;border-radius:6px;border:1px solid #e2e8f0;">
              <div style="font-size:11px;font-weight:700;color:#64748b;text-transform:uppercase;">Where it was taken</div>
              <div style="font-size:14px;font-weight:700;color:#0f172a;margin-top:4px;">GPS Coordinates Found</div>
              <div style="font-size:11px;color:#16a34a;margin-top:2px;">Kottivakkam road corner, Chennai</div>
            </div>
            <div style="background:#f8fafc;padding:12px;border-radius:6px;border:1px solid #e2e8f0;">
              <div style="font-size:11px;font-weight:700;color:#64748b;text-transform:uppercase;">How high in the sky</div>
              <div style="font-size:14px;font-weight:700;color:#0f172a;margin-top:4px;">46 Meters in the Air</div>
              <div style="font-size:11px;color:#475569;margin-top:2px;">Drone camera flying over the road</div>
            </div>
            <div style="background:#f8fafc;padding:12px;border-radius:6px;border:1px solid #e2e8f0;">
              <div style="font-size:11px;font-weight:700;color:#64748b;text-transform:uppercase;">Camera Angle</div>
              <div style="font-size:14px;font-weight:700;color:#0f172a;margin-top:4px;">Tilted 25° Downwards</div>
              <div style="font-size:11px;color:#475569;margin-top:2px;">Aimed right at the concrete pillars</div>
            </div>
            <div style="background:#f8fafc;padding:12px;border-radius:6px;border:1px solid #e2e8f0;">
              <div style="font-size:11px;font-weight:700;color:#64748b;text-transform:uppercase;">Road Section Name</div>
              <div style="font-size:14px;font-weight:700;color:#0284c7;margin-top:4px;">Kottivakkam Section 1</div>
              <div style="font-size:11px;color:#475569;margin-top:2px;">Grouped with neighbor photos</div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function renderStepPerimeter(container) {
    container.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:16px;">
        <div class="tut-spotlight" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:20px;">
          <div class="tut-callout-badge">Draw Your Site Boundary</div>
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;flex-wrap:wrap;gap:10px;">
            <div>
              <h3 style="font-size:16px;font-weight:700;color:#0f172a;margin:0;">Draw a line around your real work area</h3>
              <p style="font-size:12.5px;color:#475569;margin:2px 0 0;">Just use the pencil to draw a fence line around the pillars so cars and neighbor houses are ignored.</p>
            </div>
            <div style="display:flex;gap:6px;">
              <button disabled class="tut-layer-btn active" style="display:flex;align-items:center;gap:6px;">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9"></path><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"></path></svg>
                <span>Pencil Tool</span>
              </button>
              <button disabled class="tut-layer-btn">Move Corners</button>
              <button disabled class="tut-layer-btn">Clear Line</button>
            </div>
          </div>

          <div style="position:relative;background:#0f172a;border-radius:8px;overflow:hidden;height:440px;display:flex;align-items:center;justify-content:center;">
            <img src="${DEMO_ASSETS.original}" style="width:100%;height:100%;object-fit:contain;">
            
            <!-- SVG Overlay illustrating the real drawn perimeter -->
            <svg style="position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none;" viewBox="0 0 1000 600">
              <polygon points="340,60 680,60 740,540 280,540" fill="rgba(2,132,199,0.22)" stroke="#f59e0b" stroke-width="3" stroke-dasharray="6 4"></polygon>
              <text x="360" y="90" fill="#ffffff" font-size="14" font-weight="700" filter="drop-shadow(0 2px 4px rgba(0,0,0,0.8))">YOUR WORK AREA (COUNTED)</text>
              <text x="80" y="300" fill="#ef4444" font-size="12" font-weight="700" filter="drop-shadow(0 2px 4px rgba(0,0,0,0.8))">Cars on street (IGNORED)</text>
              <text x="760" y="300" fill="#ef4444" font-size="12" font-weight="700" filter="drop-shadow(0 2px 4px rgba(0,0,0,0.8))">Outside buildings (IGNORED)</text>
            </svg>
          </div>

          <div style="margin-top:14px;padding:12px 16px;background:#fef3c7;border:1px solid #fde68a;border-radius:6px;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;">
            <div style="font-size:12.5px;color:#92400e;">
              <strong>Fence Line Active:</strong> Everything inside the dashed yellow line gets counted. Everything outside gets ignored!
            </div>
            <button disabled class="tut-nav-btn primary" style="padding:6px 16px;font-size:12px;">Confirm &amp; Scan Concrete</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderStepLayers(container) {
    container.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <!-- Interactive Layer Switcher Bar -->
        <div class="tut-layer-bar">
          <span class="tut-layer-label">Click to Change View:</span>
          <button type="button" class="tut-layer-btn ${activeDemoLayer === "original" ? "active" : ""}" id="tutBtnLayerOrig">Original Photo</button>
          <button type="button" class="tut-layer-btn ${activeDemoLayer === "annotated" ? "active" : ""}" id="tutBtnLayerAnnot">Colored Parts (Default)</button>
          <button type="button" class="tut-layer-btn ${activeDemoLayer === "masks" ? "active" : ""}" id="tutBtnLayerMasks">Solid Colors</button>
          <button type="button" class="tut-layer-btn ${activeDemoLayer === "boxes" ? "active" : ""}" id="tutBtnLayerBoxes">Boxes Only</button>
          <span style="margin-left:auto;font-size:11.5px;color:#0284c7;font-weight:600;">Click these buttons to test it right now!</span>
        </div>

        <!-- Center Image Viewer with Spotlight -->
        <div class="tut-spotlight" style="background:#0f172a;border-radius:8px;overflow:hidden;height:460px;position:relative;display:flex;align-items:center;justify-content:center;">
          <img id="tutDemoImg" src="${DEMO_ASSETS[activeDemoLayer] || DEMO_ASSETS.annotated}" style="width:100%;height:100%;object-fit:contain;transition:opacity 0.2s ease;">
          <div style="position:absolute;top:12px;left:14px;background:rgba(15,23,42,0.85);backdrop-filter:blur(4px);padding:6px 12px;border-radius:6px;color:#ffffff;font-size:11.5px;">
            Metro Photo #1 · Looking at: <strong style="color:#38bdf8;text-transform:uppercase;" id="tutLayerName">${activeDemoLayer}</strong>
          </div>
        </div>

        <!-- Color Taxonomy Legend -->
        <div class="tut-taxonomy-legend">
          <span class="tut-tax-label">Color Guide:</span>
          <span class="tut-tax-chip" title="Concrete base in the dirt"><span class="tut-tax-dot" style="background:#AC8E68"></span>Brown: Ground Footing</span>
          <span class="tut-tax-chip" title="Tall round concrete pillar"><span class="tut-tax-dot" style="background:#FF3B30"></span>Red: Tall Pillar</span>
          <span class="tut-tax-chip" title="Shelf placed on top of pillar"><span class="tut-tax-dot" style="background:#FF9500"></span>Orange: Pillar Top</span>
          <span class="tut-tax-chip" title="Long horizontal bridge beam"><span class="tut-tax-dot" style="background:#BF5AF2"></span>Purple: Bridge Beam</span>
          <span class="tut-tax-chip" title="Flat top where trains will run"><span class="tut-tax-dot" style="background:#0A84FF"></span>Blue: Train Track Deck</span>
        </div>
      </div>
    `;

    // Wire live button clicks
    const btnOrig = container.querySelector("#tutBtnLayerOrig");
    const btnAnnot = container.querySelector("#tutBtnLayerAnnot");
    const btnMasks = container.querySelector("#tutBtnLayerMasks");
    const btnBoxes = container.querySelector("#tutBtnLayerBoxes");
    const demoImg = container.querySelector("#tutDemoImg");
    const layerName = container.querySelector("#tutLayerName");

    function setLayer(layer) {
      activeDemoLayer = layer;
      [btnOrig, btnAnnot, btnMasks, btnBoxes].forEach(b => b.classList.remove("active"));
      if (layer === "original") btnOrig.classList.add("active");
      if (layer === "annotated") btnAnnot.classList.add("active");
      if (layer === "masks") btnMasks.classList.add("active");
      if (layer === "boxes") btnBoxes.classList.add("active");
      if (demoImg) demoImg.src = DEMO_ASSETS[layer] || DEMO_ASSETS.annotated;
      if (layerName) layerName.textContent = layer;
    }

    btnOrig?.addEventListener("click", () => setLayer("original"));
    btnAnnot?.addEventListener("click", () => setLayer("annotated"));
    btnMasks?.addEventListener("click", () => setLayer("masks"));
    btnBoxes?.addEventListener("click", () => setLayer("boxes"));
  }

  function renderStepSearch(container) {
    let currentQuery = "scaffolding";

    const QUERY_DATA = {
      scaffolding: {
        text: "Found 2 Scaffolding staging towers around pier column (94% match)",
        boxCoords: [
          { top: "35%", left: "46%", width: "16%", height: "38%", label: "Scaffolding Tower A (94%)" },
          { top: "42%", left: "54%", width: "14%", height: "30%", label: "Scaffolding Tower B (91%)" }
        ],
        note: "Scaffolding towers detected around the pier column shaft."
      },
      cracks: {
        text: "No structural surface cracks detected (0 found · Concrete surface intact)",
        boxCoords: [],
        note: "Surface scan complete. No cracking found in this concrete span."
      },
      rebar: {
        text: "Found exposed steel rebar reinforcement at pier head (91% match)",
        boxCoords: [
          { top: "28%", left: "48%", width: "12%", height: "15%", label: "Steel Rebar Bundle (91%)" }
        ],
        note: "Vertical steel reinforcement cages detected prior to concrete casting."
      },
      workers: {
        text: "Found 2 site workers wearing safety gear (89% match)",
        boxCoords: [
          { top: "68%", left: "50%", width: "6%", height: "10%", label: "Worker A (89%)" },
          { top: "70%", left: "58%", width: "6%", height: "10%", label: "Worker B (87%)" }
        ],
        note: "Personnel detected inside active road work zone."
      },
      trucks: {
        text: "Found 1 transit mixer truck on service lane (96% match)",
        boxCoords: [
          { top: "62%", left: "38%", width: "12%", height: "14%", label: "Mixer Truck (96%)" }
        ],
        note: "Concrete mixer truck stationed near viaduct span."
      }
    };

    function updateQueryView(q) {
      currentQuery = q;
      const data = QUERY_DATA[q] || QUERY_DATA.scaffolding;
      
      const buttons = container.querySelectorAll(".tut-search-preset-btn");
      buttons.forEach(b => {
        b.classList.toggle("active", b.dataset.query === q);
      });

      const input = container.querySelector("#tutSearchInput");
      if (input) input.value = q;

      const statusEl = container.querySelector("#tutSearchResultStatus");
      if (statusEl) {
        statusEl.textContent = data.text;
      }

      const noteEl = container.querySelector("#tutSearchNote");
      if (noteEl) {
        noteEl.textContent = data.note;
      }

      const overlay = container.querySelector("#tutSearchBoxOverlay");
      if (overlay) {
        overlay.innerHTML = "";
        data.boxCoords.forEach(box => {
          const b = document.createElement("div");
          b.style.position = "absolute";
          b.style.top = box.top;
          b.style.left = box.left;
          b.style.width = box.width;
          b.style.height = box.height;
          b.style.border = "2px solid #0284c7";
          b.style.background = "rgba(2, 132, 199, 0.25)";
          b.style.borderRadius = "4px";
          b.style.boxShadow = "0 0 12px rgba(2, 132, 199, 0.5)";
          b.innerHTML = `<span style="position:absolute;top:-20px;left:0;background:#0284c7;color:#ffffff;font-size:10px;font-weight:700;padding:2px 6px;border-radius:3px;white-space:nowrap;">${box.label}</span>`;
          overlay.appendChild(b);
        });
      }
    }

    container.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <!-- Search Simulation Bar -->
        <div class="tut-spotlight" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;padding:14px;">
          <div class="tut-callout-badge">Find Anything Search Tool</div>
          <div style="font-size:12.5px;font-weight:700;color:#0f172a;margin-bottom:8px;">Search for any object or word in this photo:</div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;">
            <div style="flex:1;min-width:220px;display:flex;align-items:center;background:#f8fafc;border:1.5px solid #0284c7;border-radius:6px;padding:6px 12px;">
              <input type="text" id="tutSearchInput" value="${currentQuery}" style="border:none;background:transparent;width:100%;font-size:13px;font-weight:600;color:#0f172a;outline:none;" readonly>
            </div>
            <button type="button" class="tut-nav-btn primary" style="padding:8px 16px;font-size:12px;">Search Photo</button>
          </div>
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span style="font-size:11.5px;color:#64748b;font-weight:600;">Try sample words:</span>
            <button type="button" class="tut-layer-btn tut-search-preset-btn active" data-query="scaffolding">scaffolding</button>
            <button type="button" class="tut-layer-btn tut-search-preset-btn" data-query="cracks">cracks</button>
            <button type="button" class="tut-layer-btn tut-search-preset-btn" data-query="rebar">steel rebar</button>
            <button type="button" class="tut-layer-btn tut-search-preset-btn" data-query="workers">workers</button>
            <button type="button" class="tut-layer-btn tut-search-preset-btn" data-query="trucks">trucks</button>
          </div>
        </div>

        <!-- Photo Viewer with Search Box Overlay -->
        <div class="tut-spotlight" style="background:#0f172a;border-radius:8px;overflow:hidden;height:440px;position:relative;display:flex;align-items:center;justify-content:center;">
          <img src="${DEMO_ASSETS.annotated}" style="width:100%;height:100%;object-fit:contain;">
          <div id="tutSearchBoxOverlay" style="position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none;"></div>
          <div style="position:absolute;bottom:12px;left:14px;right:14px;background:rgba(15,23,42,0.88);backdrop-filter:blur(4px);padding:8px 14px;border-radius:6px;color:#ffffff;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">
            <div style="font-size:12px;font-weight:600;" id="tutSearchResultStatus">Found 2 Scaffolding staging towers around pier column (94% match)</div>
            <div style="font-size:11px;color:#38bdf8;" id="tutSearchNote">Scaffolding towers detected around the pier column shaft.</div>
          </div>
        </div>
      </div>
    `;

    container.querySelectorAll(".tut-search-preset-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        updateQueryView(btn.dataset.query);
      });
    });

    updateQueryView("scaffolding");
  }

  function renderStepMatrix(container) {
    container.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:16px;">
        <div class="tut-spotlight tut-matrix-wrap">
          <div class="tut-callout-badge">Progress Scorecard</div>
          <div class="tut-matrix-header">
            <div>
              <div class="tut-matrix-title">Progress Scorecard — Section by Section</div>
              <div style="font-size:12px;color:#64748b;">See what got built in each 100-meter section along the road</div>
            </div>
            <div class="tut-matrix-legend">
              <span><span class="tut-mat-swatch done"></span> Green = All Done</span>
              <span><span class="tut-mat-swatch active"></span> Yellow = Working On It</span>
              <span><span class="tut-mat-swatch pending"></span> Gray = Not Started Yet</span>
            </div>
          </div>

          <div style="overflow-x:auto;">
            <table class="tut-matrix-table">
              <thead>
                <tr>
                  <th style="width:200px;">Construction Step</th>
                  <th>Section 1<br><small style="font-weight:normal;color:#64748b;">(Start of Line)</small></th>
                  <th>Section 2<br><small style="font-weight:normal;color:#64748b;">(100m down the road)</small></th>
                  <th>Section 3<br><small style="font-weight:normal;color:#64748b;">(200m down the road)</small></th>
                  <th>Section 4<br><small style="font-weight:normal;color:#64748b;">(300m down the road)</small></th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td><strong>Step 1: Ground Footings</strong><br><small style="color:#64748b;">Bases in the dirt</small></td>
                  <td><span class="tut-stage-cell done">Finished! (3/3)</span></td>
                  <td><span class="tut-stage-cell done">Finished! (2/2)</span></td>
                  <td><span class="tut-stage-cell done">Finished! (2/2)</span></td>
                  <td><span class="tut-stage-cell done">Finished! (3/3)</span></td>
                </tr>
                <tr>
                  <td><strong>Step 2: Tall Pillars</strong><br><small style="color:#64748b;">Vertical round posts</small></td>
                  <td><span class="tut-stage-cell done">Finished! (5/5)</span></td>
                  <td><span class="tut-stage-cell done">Finished! (6/6)</span></td>
                  <td><span class="tut-stage-cell done">Finished! (4/4)</span></td>
                  <td><span class="tut-stage-cell done">Finished! (4/4)</span></td>
                </tr>
                <tr>
                  <td><strong>Step 3: Pillar Tops</strong><br><small style="color:#64748b;">Shelves resting on pillars</small></td>
                  <td><span class="tut-stage-cell done">Finished! (1/1)</span></td>
                  <td><span class="tut-stage-cell done">Finished! (1/1)</span></td>
                  <td><span class="tut-stage-cell active">Working on it (1/2)</span></td>
                  <td><span class="tut-stage-cell active">Working on it (1/2)</span></td>
                </tr>
                <tr>
                  <td><strong>Step 4: Bridge Beams</strong><br><small style="color:#64748b;">Long beams between pillars</small></td>
                  <td><span class="tut-stage-cell done">Finished! (6/6)</span></td>
                  <td><span class="tut-stage-cell active">Working on it (2/6)</span></td>
                  <td><span class="tut-stage-cell pending">Not started yet</span></td>
                  <td><span class="tut-stage-cell pending">Not started yet</span></td>
                </tr>
                <tr>
                  <td><strong>Step 5: Top Track Deck</strong><br><small style="color:#64748b;">Flat top road for trains</small></td>
                  <td><span class="tut-stage-cell active">Working on it</span></td>
                  <td><span class="tut-stage-cell pending">Not started yet</span></td>
                  <td><span class="tut-stage-cell pending">Not started yet</span></td>
                  <td><span class="tut-stage-cell pending">Not started yet</span></td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;
  }

  function renderStepMap(container) {
    container.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="tut-spotlight tut-map-box">
          <div class="tut-callout-badge">Drone Flying Map</div>
          <div id="tutMapContainer" class="tut-map-viewport"></div>

          <!-- Drone Telemetry HUD Box -->
          <div class="tut-telemetry-overlay">
            <div class="tut-telem-title">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"></path><circle cx="12" cy="10" r="3"></circle></svg>
              <span>Drone Info: Metro Photo #1</span>
            </div>
            <div class="tut-telem-grid">
              <div class="tut-telem-item">
                <span>Spot on the Ground</span>
                <span>Kottivakkam, Chennai</span>
              </div>
              <div class="tut-telem-item">
                <span>Flying Height</span>
                <span>46 Meters High in Sky</span>
              </div>
              <div class="tut-telem-item">
                <span>Camera</span>
                <span>DJI Drone Camera</span>
              </div>
              <div class="tut-telem-item">
                <span>Camera Angle</span>
                <span>Looking Down at Road (-25°)</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;

    // Initialize Leaflet map if available
    setTimeout(() => {
      const mapEl = container.querySelector("#tutMapContainer");
      if (!mapEl || typeof L === "undefined") return;

      try {
        if (tutMapInstance) {
          tutMapInstance.remove();
          tutMapInstance = null;
        }

        const center = [12.9763171, 80.251132];
        const map = L.map(mapEl, {
          center: center,
          zoom: 16,
          zoomControl: true,
          attributionControl: false,
        });
        tutMapInstance = map;

        L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
          maxZoom: 19,
        }).addTo(map);

        // Add blue drone survey marker
        const marker = L.circleMarker(center, {
          radius: 9,
          color: "#0284c7",
          weight: 3,
          fillColor: "#38bdf8",
          fillOpacity: 0.9,
        }).addTo(map);

        marker.bindPopup("<b>Drone Flying Spot</b><br>Kottivakkam Section 1<br>Flying 46m high").openPopup();

        // Add 100m sector dashed circle
        L.circle(center, {
          radius: 100,
          color: "#f59e0b",
          dashArray: "6, 6",
          fillColor: "#0284c7",
          fillOpacity: 0.12,
        }).addTo(map);

        map.invalidateSize();
      } catch (err) {
        console.warn("Tutorial Leaflet map init error:", err);
      }
    }, 100);
  }

  function renderStepDelta(container) {
    container.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:18px;">
        <div class="tut-spotlight tut-split-box">
          <div class="tut-callout-badge">Before &amp; After Comparison</div>

          <!-- Date A -->
          <div class="tut-split-pane">
            <div class="tut-split-header">
              <span>Day A (Earlier Photo)</span>
              <span class="tut-split-badge a">12:29 PM</span>
            </div>
            <img src="${DEMO_ASSETS.image12}" class="tut-split-img">
            <div class="tut-split-footer">
              Earlier snapshot: pillars are standing, but no top bridge beams yet.
            </div>
          </div>

          <!-- Date B -->
          <div class="tut-split-pane">
            <div class="tut-split-header">
              <span>Day B (Later Photo)</span>
              <span class="tut-split-badge b">12:20 PM</span>
            </div>
            <img src="${DEMO_ASSETS.annotated}" class="tut-split-img">
            <div class="tut-split-footer">
              Later snapshot: Big beams are in place! You can see the new purple beams.
            </div>
          </div>
        </div>

        <!-- Completion CTA Card -->
        <div style="background:#ffffff;border:1.5px solid #0284c7;border-radius:10px;padding:20px;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:14px;box-shadow:0 4px 16px rgba(2,132,199,0.1);">
          <div>
            <h4 style="font-size:16px;font-weight:700;color:#0f172a;margin:0 0 4px;">Tutorial Finished! Ready to try it for real?</h4>
            <p style="font-size:13px;color:#475569;margin:0;">Jump into the real project in the Inspector to click around and test everything live.</p>
          </div>
          <div style="display:flex;gap:10px;">
            <button type="button" id="tutCtaInspectBtn" class="tut-nav-btn primary" style="font-size:13px;padding:10px 20px;">
              <span>Open Real Project</span>
            </button>
            <button type="button" id="tutCtaHomeBtn" class="tut-nav-btn ghost" style="font-size:13px;padding:10px 18px;">
              <span>Back to Home</span>
            </button>
          </div>
        </div>
      </div>
    `;

    container.querySelector("#tutCtaInspectBtn")?.addEventListener("click", () => {
      if (typeof selectProject === "function") {
        selectProject({ id: "omr-metro-2", name: "omr metro 2" });
      }
      if (typeof showInspectorView === "function") {
        showInspectorView();
      }
    });

    container.querySelector("#tutCtaHomeBtn")?.addEventListener("click", () => {
      if (typeof showHomeView === "function") {
        showHomeView();
      }
    });
  }

  
  function renderStepPresentation(container) {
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

/* ==================== CORE STEPPER CONTROLLER ==================== */

  function renderStepperTabs() {
    const stepperEl = document.getElementById("tutStepper");
    if (!stepperEl) return;

    stepperEl.innerHTML = "";
    STEPS.forEach((step, idx) => {
      const tab = document.createElement("button");
      tab.type = "button";
      tab.className = `tut-step-tab ${idx === currentStep ? "active" : ""} ${idx < currentStep ? "completed" : ""}`;
      tab.innerHTML = `
        <span class="tut-tab-num">${idx < currentStep ? "Step " + (idx + 1) + " (Done)" : "Step " + (idx + 1)}</span>
        <span class="tut-tab-title">${step.tabTitle.split(". ")[1] || step.tabTitle}</span>
      `;
      tab.addEventListener("click", () => goToStep(idx));
      stepperEl.appendChild(tab);
    });
  }

  function renderDots() {
    const dotsEl = document.getElementById("tutStepDots");
    if (!dotsEl) return;

    dotsEl.innerHTML = "";
    STEPS.forEach((_, idx) => {
      const dot = document.createElement("div");
      dot.className = `tut-dot ${idx === currentStep ? "active" : ""}`;
      dot.title = `Jump to Step ${idx + 1}`;
      dot.addEventListener("click", () => goToStep(idx));
      dotsEl.appendChild(dot);
    });
  }

  function renderStep(idx) {
    if (idx < 0 || idx >= STEPS.length) return;
    currentStep = idx;

    const step = STEPS[idx];

    // Update Step Card Header
    const tagEl = document.getElementById("tutStepTag");
    const titleEl = document.getElementById("tutStepTitle");
    const descEl = document.getElementById("tutStepDesc");
    const whatEl = document.getElementById("tutColWhatToDo");
    const readEl = document.getElementById("tutColHowToRead");
    const prevBtn = document.getElementById("tutPrevBtn");
    const nextBtn = document.getElementById("tutNextBtn");
    const sandboxEl = document.getElementById("tutSandbox");

    if (tagEl) tagEl.textContent = step.tag;
    if (titleEl) titleEl.textContent = step.title;
    if (descEl) descEl.textContent = step.desc;
    if (whatEl) whatEl.innerHTML = step.whatToDo;
    if (readEl) readEl.innerHTML = step.howToRead;

    if (prevBtn) prevBtn.disabled = idx === 0;
    if (nextBtn) {
      if (idx === STEPS.length - 1) {
        nextBtn.innerHTML = "Finish Tutorial";
      } else {
        nextBtn.innerHTML = "Next Step ▶";
      }
    }

    renderStepperTabs();
    renderDots();

    if (sandboxEl && typeof step.render === "function") {
      step.render(sandboxEl);
    }
  }

  function goToStep(idx) {
    if (idx < 0) idx = 0;
    if (idx >= STEPS.length) idx = STEPS.length - 1;
    renderStep(idx);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  /* ==================== INITIALIZATION ==================== */

  let initialized = false;

  function initTutorial() {
    if (initialized) {
      renderStep(currentStep);
      return;
    }
    initialized = true;

    const prevBtn = document.getElementById("tutPrevBtn");
    const nextBtn = document.getElementById("tutNextBtn");
    const resetBtn = document.getElementById("tutResetBtn");
    const openLiveBtn = document.getElementById("tutOpenLiveBtn");

    prevBtn?.addEventListener("click", () => goToStep(currentStep - 1));
    nextBtn?.addEventListener("click", () => {
      if (currentStep === STEPS.length - 1) {
        if (typeof selectProject === "function") {
          selectProject({ id: "omr-metro-2", name: "omr metro 2" });
        }
        if (typeof showInspectorView === "function") {
          showInspectorView();
        }
      } else {
        goToStep(currentStep + 1);
      }
    });

    resetBtn?.addEventListener("click", () => goToStep(0));

    openLiveBtn?.addEventListener("click", () => {
      if (typeof selectProject === "function") {
        selectProject({ id: "omr-metro-2", name: "omr metro 2" });
      }
      if (typeof showInspectorView === "function") {
        showInspectorView();
      }
    });

    renderStep(0);
  }

  // Export globally
  window.initTutorial = initTutorial;
  window.goToTutorialStep = goToStep;
})();
