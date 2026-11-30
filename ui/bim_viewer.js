/**
 * BIM OpenSpace-Style Split View and 5D Ledger Controller (WebGL Three.js Edition)
 *
 * Provides side-by-side inspection of top-down drone reality captures (left)
 * and interactive 3D WebGL BIM models (right), with element status color-coding,
 * level slicing, cross-highlighting, and real-time material takeoff/cost tracking.
 *
 * Utilizes Three.js r128 and OrbitControls with true Z-up Cartesian coordinates,
 * authentic architectural perspective, and hardware-accelerated 60 FPS rendering.
 */

(function () {
  'use strict';

  let currentProject = null;
  let bimSummary = null;
  let bimElements = [];
  let bimCost = null;
  let bimActive = false;

  // Three.js Core Components
  let renderer = null;
  let scene = null;
  let camera = null;
  let controls = null;
  let buildingGroup = null;
  let gridHelper = null;
  let animId = null;

  // Geometry & Interaction State
  const elementMeshes = [];
  const guidToMesh = new Map();
  const buildingCenter = (typeof THREE !== 'undefined') ? new THREE.Vector3() : null;
  const buildingSize = (typeof THREE !== 'undefined') ? new THREE.Vector3() : null;
  let hoveredGuid = null;
  let currentHoveredMesh = null;
  let hideSlabs = false;
  let currentStorey = 'all';

  // Raycaster for Hover and Selection
  let raycaster = null;
  let mouse = null;
  let tooltipEl = null;

  // Materials Cache
  let materials = null;
  let edgeMaterials = null;

  function init() {
    setupUploadHandlers();
    setupViewerHandlers();
    initThreeViewer();
    const pid = getActiveProjectId();
    if (pid) checkProjectBim(pid);
  }

  function setupUploadHandlers() {
    const dropZone = document.getElementById('bimDropZone');
    const filePick = document.getElementById('bimFilePick');
    const btnBrowse = document.getElementById('btnBrowseBIM');

    if (!dropZone || !filePick) return;

    btnBrowse?.addEventListener('click', (e) => {
      e.stopPropagation();
      filePick.click();
    });

    dropZone.addEventListener('click', () => filePick.click());

    filePick.addEventListener('change', (e) => {
      const file = e.target.files?.[0];
      if (file) handleBimUpload(file);
    });

    dropZone.addEventListener('dragover', (e) => {
      e.preventDefault();
      dropZone.style.borderColor = '#2563eb';
      dropZone.style.background = 'rgba(37,99,235,0.08)';
    });

    dropZone.addEventListener('dragleave', () => {
      dropZone.style.borderColor = '#3b82f6';
      dropZone.style.background = 'rgba(59,130,246,0.04)';
    });

    dropZone.addEventListener('drop', (e) => {
      e.preventDefault();
      dropZone.style.borderColor = '#3b82f6';
      dropZone.style.background = 'rgba(59,130,246,0.04)';
      const file = e.dataTransfer?.files?.[0];
      if (file) handleBimUpload(file);
    });
  }

  function handleBimUpload(file) {
    const ext = file.name.split('.').pop()?.toLowerCase();
    if (ext !== 'ifc') {
      alert(
        `[BIM Model Guard]\n\nOnly Industry Foundation Classes (.ifc) models are accepted.\nReceived: "${file.name}".\n\nPlease export your 3D design as an .ifc model from Revit, Tekla, or ArchiCAD.`
      );
      return;
    }

    const progressEl = document.getElementById('bimUploadProgress');
    const statusText = document.getElementById('bimStatusText');
    if (progressEl) {
      progressEl.classList.remove('hidden');
      progressEl.textContent = `Uploading ${file.name} (${(file.size / (1024 * 1024)).toFixed(1)} MB)...`;
    }

    const projId = getActiveProjectId();
    const url = (!projId || projId === 'root')
      ? `/api/bim/upload?name=${encodeURIComponent(file.name)}`
      : `/api/projects/${encodeURIComponent(projId)}/bim/upload?name=${encodeURIComponent(file.name)}`;

    const xhr = new XMLHttpRequest();
    xhr.open('POST', url, true);

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && progressEl) {
        const pct = Math.round((e.loaded / e.total) * 100);
        progressEl.textContent = `Uploading ${file.name}: ${pct}%`;
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        const res = JSON.parse(xhr.responseText || '{}');
        if (progressEl) {
          progressEl.textContent = `✓ Uploaded and parsed (${res.summary?.element_count || 0} elements)`;
          progressEl.style.color = '#16a34a';
        }
        if (statusText) {
          statusText.textContent = `BIM Active: ${res.summary?.source_ifc || file.name}`;
          statusText.style.color = '#2563eb';
        }
        checkProjectBim(projId);
      } else {
        let err = 'Upload failed';
        try {
          err = JSON.parse(xhr.responseText).error || err;
        } catch (_) {}
        if (progressEl) {
          progressEl.textContent = `Error: ${err}`;
          progressEl.style.color = '#dc2626';
        }
        alert(`BIM Upload Rejected:\n\n${err}`);
      }
    };

    xhr.onerror = () => {
      if (progressEl) {
        progressEl.textContent = 'Upload network error';
        progressEl.style.color = '#dc2626';
      }
    };

    xhr.send(file);
  }

  function getActiveProjectId() {
    if (window.ACTIVE_PROJECT_ID) return window.ACTIVE_PROJECT_ID;
    if (typeof ACTIVE_PROJECT_ID !== 'undefined' && ACTIVE_PROJECT_ID) return ACTIVE_PROJECT_ID;
    if (window.PROJECT_ID) return window.PROJECT_ID;
    const match = window.location.pathname.match(/\/projects\/([a-z0-9-]+)/);
    if (match) return match[1];
    const q = new URLSearchParams(window.location.search).get('project');
    if (q) return q;
    try {
      const saved = localStorage.getItem('cm_project');
      if (saved && saved !== 'root') return saved;
    } catch (e) {}
    return 'root';
  }

  function checkProjectBim(projectId) {
    currentProject = projectId;
    const bimBtn = document.getElementById('viewerBimBtn');
    const summaryUrl = (!projectId || projectId === 'root')
      ? `/api/bim/summary`
      : `/api/projects/${encodeURIComponent(projectId)}/bim/summary`;
    fetch(summaryUrl)
      .then((r) => r.json())
      .then((data) => {
        if (data.has_bim && data.summary) {
          bimSummary = data.summary;
          if (bimBtn) {
            bimBtn.classList.remove('hidden');
            bimBtn.style.display = 'inline-flex';
          }
          const statusText = document.getElementById('bimStatusText');
          if (statusText) {
            statusText.textContent = `✓ BIM Loaded: ${data.summary.source_ifc} (${data.summary.element_count} elements)`;
            statusText.style.color = '#2563eb';
          }
          populateStoreyDropdown(data.summary.storeys || []);
          loadBimElements(projectId);
          loadBimCost(projectId);
        } else {
          bimSummary = null;
          if (bimBtn) {
            bimBtn.classList.add('hidden');
            bimBtn.style.display = 'none';
          }
        }
      })
      .catch(() => {
        if (bimBtn) bimBtn.classList.add('hidden');
      });
  }

  function loadBimElements(projectId) {
    const url = (!projectId || projectId === 'root')
      ? `/api/bim/elements`
      : `/api/projects/${encodeURIComponent(projectId)}/bim/elements`;
    fetch(url)
      .then((r) => r.json())
      .then((data) => {
        if (data.has_bim) {
          bimElements = data.elements || [];
          buildBimScene();
        }
      });
  }

  function loadBimCost(projectId) {
    const costUrl = (!projectId || projectId === 'root')
      ? `/api/bim/cost`
      : `/api/projects/${encodeURIComponent(projectId)}/bim/cost`;
    fetch(costUrl)
      .then((r) => r.json())
      .then((data) => {
        if (data.has_bim && data.cost) {
          bimCost = data.cost;
          updateCostLedgerUI(data.cost);
        }
      });
  }

  function populateStoreyDropdown(storeys) {
    const sel = document.getElementById('bimStoreyFilter');
    if (!sel) return;
    sel.innerHTML = '<option value="all">All Storeys</option>';
    storeys.forEach((s) => {
      const opt = document.createElement('option');
      opt.value = s.name;
      opt.textContent = `${s.name} (${s.elevation_m}m)`;
      sel.appendChild(opt);
    });
  }

  function updateCostLedgerUI(cost) {
    const concreteEl = document.getElementById('bimConcreteText');
    const rebarEl = document.getElementById('bimRebarText');
    const evEl = document.getElementById('bimEarnedValueText');
    const milestoneEl = document.getElementById('bimActiveMilestoneText');

    const m = cost.materials || {};
    const f = cost.financials || {};
    const sym = cost.symbol || '$';

    if (concreteEl && m.concrete) {
      const cConsumed = Number(m.concrete.consumed || 0).toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 2 });
      const cPlanned = Number(m.concrete.planned || 0).toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 2 });
      concreteEl.textContent = `${cConsumed} / ${cPlanned} m³ (${m.concrete.consumed_pct}%)`;
    }
    if (rebarEl && m.rebar) {
      const rPlaced = Number(m.rebar.placed || 0).toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 2 });
      const rPlanned = Number(m.rebar.planned || 0).toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 2 });
      rebarEl.textContent = `${rPlaced} / ${rPlanned} tonnes (${m.rebar.placed_pct}%)`;
    }
    if (evEl) {
      evEl.textContent = `${sym}${Number(f.earned_value || 0).toLocaleString()} / ${sym}${Number(f.budget_at_completion || 0).toLocaleString()} (${f.financial_progress_pct || 0}%)`;
    }
    if (milestoneEl && bimSummary?.latest_analysis?.active_milestone) {
      const am = bimSummary.latest_analysis.active_milestone;
      milestoneEl.textContent = `${am.name} (${am.progress_pct}%)`;
    }
  }

  function setupViewerHandlers() {
    const bimBtn = document.getElementById('viewerBimBtn');
    const exitBtn = document.getElementById('bimSplitExitBtn');
    const alignBtn = document.getElementById('btnBimAlignToDrone');
    const perspBtn = document.getElementById('btnBimPerspective');
    const storeyFilter = document.getElementById('bimStoreyFilter');
    const hideSlabsCheck = document.getElementById('bimHideSlabs');

    bimBtn?.addEventListener('click', openBimSplitView);
    exitBtn?.addEventListener('click', closeBimSplitView);

    alignBtn?.addEventListener('click', alignToDrone);
    perspBtn?.addEventListener('click', resetToPerspective);

    storeyFilter?.addEventListener('change', (e) => {
      currentStorey = e.target.value;
      applyFilters();
    });

    hideSlabsCheck?.addEventListener('change', (e) => {
      hideSlabs = e.target.checked;
      applyFilters();
    });
  }

  function openBimSplitView() {
    bimActive = true;
    const splitContainer = document.getElementById('bimSplitCompareContainer');
    const standardViewer = document.getElementById('viewer');

    if (splitContainer) splitContainer.classList.remove('hidden');
    if (standardViewer) standardViewer.classList.add('hidden');

    // Sync left pane image with currently active capture
    const mainImg = document.getElementById('mainImg') || document.querySelector('#viewer img');
    const bimDroneImg = document.getElementById('bimDroneImg');
    const bimDateBadge = document.getElementById('bimDroneDateBadge');

    if (bimDroneImg && mainImg) {
      bimDroneImg.src = mainImg.src;
    }
    if (bimDateBadge) {
      const curDate = document.getElementById('capDateBadge')?.textContent || 'Current Survey';
      bimDateBadge.textContent = curDate;
    }

    // Refresh Three.js renderer size and restart animation loop
    setTimeout(() => {
      resizeRenderer();
      if (!animId) animate();
    }, 80);
  }

  function closeBimSplitView() {
    bimActive = false;
    const splitContainer = document.getElementById('bimSplitCompareContainer');
    const standardViewer = document.getElementById('viewer');

    if (splitContainer) splitContainer.classList.add('hidden');
    if (standardViewer) standardViewer.classList.remove('hidden');

    if (animId) {
      cancelAnimationFrame(animId);
      animId = null;
    }
    if (tooltipEl) tooltipEl.style.display = 'none';
  }

  // ==========================================
  // Three.js WebGL Engine Initialization
  // ==========================================

  function initThreeViewer() {
    if (typeof THREE === 'undefined') {
      console.warn('[BIMViewer] Three.js library not yet loaded, deferring init.');
      return;
    }

    const canvas = document.getElementById('bim3dCanvas');
    const viewport = document.getElementById('bim3dViewport');
    if (!canvas || !viewport) return;

    // 1. Renderer Setup
    renderer = new THREE.WebGLRenderer({
      canvas: canvas,
      antialias: true,
      alpha: false,
      powerPreference: 'high-performance'
    });
    renderer.setClearColor(0x0f172a, 1.0);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));

    // 2. Scene Setup
    scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0f172a);

    // 3. Camera Setup (Z is UP in BIM / Architecture)
    const aspect = (viewport.clientWidth || 800) / (viewport.clientHeight || 500);
    camera = new THREE.PerspectiveCamera(45, aspect, 0.1, 2000);
    camera.up.set(0, 0, 1);

    // 4. Controls Setup (Silky Smooth OrbitControls with Damping)
    if (typeof THREE.OrbitControls !== 'undefined') {
      controls = new THREE.OrbitControls(camera, renderer.domElement);
      controls.enableDamping = true;
      controls.dampingFactor = 0.05;
      controls.rotateSpeed = 0.8;
      controls.zoomSpeed = 1.1;
      controls.panSpeed = 0.8;
      controls.screenSpacePanning = true; // Intuitive 2D view-plane panning
      controls.maxPolarAngle = Math.PI - 0.02;
      controls.minDistance = 2;
      controls.maxDistance = 500;
    }

    // 5. Lighting Setup (Architectural Sun, Fill, and Ambient)
    const sunLight = new THREE.DirectionalLight(0xffffff, 0.95);
    sunLight.position.set(40, -50, 65);
    scene.add(sunLight);

    const fillLight = new THREE.DirectionalLight(0x93c5fd, 0.45);
    fillLight.position.set(-40, 50, 35);
    scene.add(fillLight);

    const ambientLight = new THREE.AmbientLight(0xffffff, 0.55);
    scene.add(ambientLight);

    const hemiLight = new THREE.HemisphereLight(0xf1f5f9, 0x1e293b, 0.40);
    scene.add(hemiLight);

    // 6. Group for Building Elements
    buildingGroup = new THREE.Group();
    scene.add(buildingGroup);

    // 7. Raycaster and Interaction
    raycaster = new THREE.Raycaster();
    mouse = new THREE.Vector2();

    // Setup Floating Hover Tooltip
    tooltipEl = document.getElementById('bim3dTooltip');
    if (!tooltipEl) {
      tooltipEl = document.createElement('div');
      tooltipEl.id = 'bim3dTooltip';
      tooltipEl.style.cssText = 'position:absolute; pointer-events:none; background:rgba(15,23,42,0.92); backdrop-filter:blur(8px); border:1px solid #3b82f6; border-radius:6px; padding:8px 12px; font-size:12px; color:#f8fafc; display:none; z-index:25; max-width:280px; box-shadow:0 8px 24px rgba(0,0,0,0.5); font-family:inherit;';
      viewport.appendChild(tooltipEl);
    }

    viewport.addEventListener('mousemove', onViewportMouseMove);
    viewport.addEventListener('mouseleave', onViewportMouseLeave);
    window.addEventListener('resize', () => {
      if (bimActive) resizeRenderer();
    });

    // 8. Materials Library (OpenSpace Standard)
    createMaterialsLibrary();

    // Start Animation Loop
    animate();
  }

  function createMaterialsLibrary() {
    materials = {
      verifiedBuilt: new THREE.MeshStandardMaterial({
        color: 0x22c55e,
        roughness: 0.40,
        metalness: 0.10,
        side: THREE.DoubleSide,
        depthWrite: true,
      }),
      inProgress: new THREE.MeshStandardMaterial({
        color: 0xeab308,
        roughness: 0.40,
        metalness: 0.10,
        side: THREE.DoubleSide,
        depthWrite: true,
      }),
      inferredComplete: new THREE.MeshStandardMaterial({
        color: 0x14b8a6,
        roughness: 0.40,
        metalness: 0.10,
        side: THREE.DoubleSide,
        depthWrite: true,
      }),
      ghost: new THREE.MeshStandardMaterial({
        color: 0x94a3b8,
        roughness: 0.20,
        metalness: 0.05,
        transparent: true,
        opacity: 0.24,
        depthWrite: false, // Prevents ghost glass from occluding solid internal elements
        side: THREE.DoubleSide,
      }),
    };

    edgeMaterials = {
      verifiedBuilt: new THREE.LineBasicMaterial({ color: 0x15803d, linewidth: 1 }),
      inProgress: new THREE.LineBasicMaterial({ color: 0xa16207, linewidth: 1 }),
      inferredComplete: new THREE.LineBasicMaterial({ color: 0x0f766e, linewidth: 1 }),
      ghost: new THREE.LineBasicMaterial({ color: 0x64748b, transparent: true, opacity: 0.40, linewidth: 1 }),
    };
  }

  function getMaterialForStatus(status) {
    if (status === 'VERIFIED_BUILT') return materials.verifiedBuilt;
    if (status === 'IN_PROGRESS') return materials.inProgress;
    if (status === 'INFERRED_COMPLETE') return materials.inferredComplete;
    return materials.ghost;
  }

  function getEdgeMaterialForStatus(status) {
    if (status === 'VERIFIED_BUILT') return edgeMaterials.verifiedBuilt;
    if (status === 'IN_PROGRESS') return edgeMaterials.inProgress;
    if (status === 'INFERRED_COMPLETE') return edgeMaterials.inferredComplete;
    return edgeMaterials.ghost;
  }

  // ==========================================
  // Building Mesh Construction
  // ==========================================

  function buildBimScene() {
    if (!scene || !buildingGroup) {
      if (typeof THREE !== 'undefined') initThreeViewer();
      if (!scene || !buildingGroup) return;
    }

    // Clear existing meshes
    while (buildingGroup.children.length > 0) {
      const child = buildingGroup.children[0];
      buildingGroup.remove(child);
      if (child.geometry) child.geometry.dispose();
      if (child.material) {
        if (Array.isArray(child.material)) child.material.forEach(m => m.dispose());
        else child.material.dispose();
      }
    }
    elementMeshes.length = 0;
    guidToMesh.clear();

    if (!bimElements || bimElements.length === 0) return;

    bimElements.forEach((el) => {
      let geom = null;

      // 1. Primary: Use high-fidelity genuine 3D IFC triangular mesh representation
      if (el.mesh_3d && el.mesh_3d.vertices && el.mesh_3d.vertices.length >= 9 && el.mesh_3d.faces && el.mesh_3d.faces.length >= 3) {
        try {
          geom = new THREE.BufferGeometry();
          geom.setAttribute('position', new THREE.BufferAttribute(new Float32Array(el.mesh_3d.vertices), 3));
          geom.setIndex(el.mesh_3d.faces);
          geom.computeVertexNormals();
        } catch (e) {
          geom = null;
        }
      }

      // 2. Secondary: Fallback to physical 3D bounding box geometry
      if (!geom && el.bbox_3d && el.bbox_3d.length === 6) {
        const [x0, y0, z0, x1, y1, z1] = el.bbox_3d;
        const dx = Math.max(0.15, x1 - x0);
        const dy = Math.max(0.15, y1 - y0);
        const dz = Math.max(0.15, z1 - z0);
        geom = new THREE.BoxGeometry(dx, dy, dz);
        geom.translate(x0 + dx / 2, y0 + dy / 2, z0 + dz / 2);
        geom.computeVertexNormals();
      }

      // 3. Tertiary: Fallback to 2D footprint extrusion
      if (!geom && el.footprint_polygon_2d && el.footprint_polygon_2d.length >= 3) {
        try {
          const shape = new THREE.Shape();
          const pts = el.footprint_polygon_2d;
          shape.moveTo(pts[0][0], pts[0][1]);
          for (let i = 1; i < pts.length; i++) {
            shape.lineTo(pts[i][0], pts[i][1]);
          }
          shape.closePath();

          let z0 = el.elevation_m || 0;
          let height = el.group === 'slabs' ? 0.35 : 2.8;
          geom = new THREE.ExtrudeGeometry(shape, { depth: height, bevelEnabled: false });
          geom.translate(0, 0, z0);
          geom.computeVertexNormals();
        } catch (e) {
          geom = null;
        }
      }

      if (!geom) return;

      const baseMat = getMaterialForStatus(el.status);
      const mat = baseMat.clone();
      const mesh = new THREE.Mesh(geom, mat);

      mesh.userData = {
        guid: el.guid,
        name: el.name || 'Structural Element',
        ifc_class: el.ifc_class || 'IfcProduct',
        group: el.group || 'general',
        label: el.label || el.ifc_class || 'Element',
        storey: el.storey || 'Unknown',
        elevation_m: el.elevation_m,
        status: el.status || 'NOT_STARTED',
        quantities: el.quantities || {},
        material: el.material,
        originalColor: mat.color.getHex(),
        originalOpacity: mat.opacity,
      };

      // Architectural Clean Edge Contours (crisp outlines)
      try {
        const edgesGeom = new THREE.EdgesGeometry(geom, 26);
        const edgeLine = new THREE.LineSegments(edgesGeom, getEdgeMaterialForStatus(el.status));
        mesh.add(edgeLine);
      } catch (_) {}

      buildingGroup.add(mesh);
      elementMeshes.push(mesh);
      guidToMesh.set(el.guid, mesh);
    });

    // Apply True North site orientation if georeferenced
    const trueNorthDeg = bimSummary?.georeference?.true_north_deg || 0.0;
    buildingGroup.rotation.z = (trueNorthDeg * Math.PI) / 180;

    // Compute bounding box and center of the building
    const bbox = new THREE.Box3().setFromObject(buildingGroup);
    if (!bbox.isEmpty()) {
      bbox.getCenter(buildingCenter);
      bbox.getSize(buildingSize);

      // Create Architectural Ground Grid under building
      if (gridHelper) scene.remove(gridHelper);
      const gridExtent = Math.max(buildingSize.x, buildingSize.y, 25) * 2.2;
      gridHelper = new THREE.GridHelper(gridExtent, 24, 0x3b82f6, 0x1e293b);
      gridHelper.rotation.x = Math.PI / 2; // Lie flat in XY ground plane
      gridHelper.position.set(buildingCenter.x, buildingCenter.y, bbox.min.z - 0.05);
      scene.add(gridHelper);

      // Frame Camera at true architectural perspective
      resetToPerspective();
    }

    applyFilters();
  }

  // ==========================================
  // Camera Presets & Alignment
  // ==========================================

  function resetToPerspective() {
    if (!buildingCenter || !buildingSize || !camera || !controls) return;
    const maxDim = Math.max(buildingSize.x, buildingSize.y, buildingSize.z, 20);

    // Natural 3/4 architectural isometric perspective from South-West
    camera.up.set(0, 0, 1);
    camera.position.set(
      buildingCenter.x - maxDim * 1.15,
      buildingCenter.y - maxDim * 1.15,
      buildingCenter.z + maxDim * 0.85
    );
    controls.target.copy(buildingCenter);
    controls.update();
  }

  function alignToDrone() {
    if (!buildingCenter || !buildingSize || !camera || !controls) return;
    const maxDim = Math.max(buildingSize.x, buildingSize.y, buildingSize.z, 20);

    // Overhead nadir view matching drone aerial survey orientation:
    // Slightly south of center looking north and down so North (+Y) points UP and East (+X) points RIGHT,
    // keeping true architectural Z-up coordinates without any camera orientation flips.
    camera.up.set(0, 0, 1);
    camera.position.set(
      buildingCenter.x,
      buildingCenter.y - 0.05,
      buildingCenter.z + maxDim * 2.2
    );
    controls.target.copy(buildingCenter);
    controls.update();
  }

  function resizeRenderer() {
    if (!renderer || !camera) return;
    const viewport = document.getElementById('bim3dViewport');
    if (!viewport) return;
    const width = viewport.clientWidth;
    const height = viewport.clientHeight;
    if (width === 0 || height === 0) return;

    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
  }

  function animate() {
    if (!bimActive) return;
    animId = requestAnimationFrame(animate);
    if (controls) controls.update();
    if (renderer && scene && camera) {
      renderer.render(scene, camera);
    }
  }

  function applyFilters() {
    elementMeshes.forEach((mesh) => {
      const isSlab = mesh.userData.group === 'slabs';
      const hideThisSlab = hideSlabs && isSlab;
      const matchStorey = currentStorey === 'all' || mesh.userData.storey === currentStorey;
      mesh.visible = !hideThisSlab && matchStorey;
    });
  }

  // ==========================================
  // Raycaster & Cross-Highlighting
  // ==========================================

  function onViewportMouseMove(e) {
    if (!renderer || !camera || !raycaster || !mouse) return;
    const rect = renderer.domElement.getBoundingClientRect();
    mouse.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    mouse.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;

    raycaster.setFromCamera(mouse, camera);
    const visibleMeshes = elementMeshes.filter((m) => m.visible);
    const intersects = raycaster.intersectObjects(visibleMeshes, false);

    if (intersects.length > 0) {
      const hitMesh = intersects[0].object;
      setHoveredMesh(hitMesh, e.clientX, e.clientY);
    } else {
      setHoveredMesh(null);
    }
  }

  function onViewportMouseLeave() {
    setHoveredMesh(null);
  }

  function setHoveredMesh(mesh, clientX, clientY) {
    if (currentHoveredMesh && currentHoveredMesh !== mesh) {
      // Restore previous mesh appearance
      if (currentHoveredMesh.material.emissive) {
        currentHoveredMesh.material.emissive.setHex(0x000000);
        currentHoveredMesh.material.emissiveIntensity = 0.0;
      }
      currentHoveredMesh = null;
    }

    if (!mesh) {
      hoveredGuid = null;
      if (tooltipEl) tooltipEl.style.display = 'none';
      crossHighlightDronePhoto(null);
      return;
    }

    currentHoveredMesh = mesh;
    const data = mesh.userData;
    hoveredGuid = data.guid;

    // Emissive highlight glow on 3D mesh
    if (mesh.material.emissive) {
      mesh.material.emissive.setHex(0x38bdf8);
      mesh.material.emissiveIntensity = 0.45;
    }

    // Position and update floating tooltip
    if (tooltipEl && clientX !== undefined && clientY !== undefined) {
      const viewport = document.getElementById('bim3dViewport');
      const vRect = viewport.getBoundingClientRect();
      const x = clientX - vRect.left + 14;
      const y = clientY - vRect.top + 14;

      const statusMap = {
        VERIFIED_BUILT: { label: '🟢 Verified Built (100%)', color: '#22c55e' },
        IN_PROGRESS: { label: '🟡 In Progress (Rebar/Formwork)', color: '#eab308' },
        INFERRED_COMPLETE: { label: '🔵 Inferred (Under Slab)', color: '#14b8a6' },
        NOT_STARTED: { label: '⚪ Planned / Unbuilt', color: '#94a3b8' },
      };
      const st = statusMap[data.status] || statusMap.NOT_STARTED;
      const vol = data.quantities?.volume_m3 ? `${data.quantities.volume_m3} m³` : null;

      tooltipEl.innerHTML = `
        <div style="font-weight:700; color:#38bdf8; font-size:12px; margin-bottom:4px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
          ${data.name}
        </div>
        <div style="color:#94a3b8; font-size:11px; margin-bottom:4px;">
          Storey: <strong style="color:#f1f5f9;">${data.storey}</strong> | Type: <span style="color:#f1f5f9;">${data.label}</span>
        </div>
        <div style="font-size:11px; font-weight:600; color:${st.color}; margin-top:2px;">
          ${st.label}
        </div>
        ${vol ? `<div style="font-size:11px; color:#cbd5e1; margin-top:3px;">Concrete Volume: ${vol}</div>` : ''}
      `;
      tooltipEl.style.left = `${Math.min(vRect.width - 240, Math.max(10, x))}px`;
      tooltipEl.style.top = `${Math.min(vRect.height - 110, Math.max(10, y))}px`;
      tooltipEl.style.display = 'block';
    }

    // Cross-highlight corresponding polygon in drone reality photo
    crossHighlightDronePhoto(data.guid);
  }

  function crossHighlightDronePhoto(guid) {
    const svg = document.getElementById('bimOverlaySvg');
    if (!svg) return;
    svg.innerHTML = '';
    if (!guid) return;

    const el = bimElements.find((e) => e.guid === guid);
    if (!el || !bimSummary?.latest_analysis?.element_states?.[guid]) return;

    const det = bimSummary.latest_analysis.element_states[guid];
    const polyPx = det.polygon_pixels;
    if (!polyPx || polyPx.length < 3) return;

    const ptsStr = polyPx.map((p) => `${p[0]},${p[1]}`).join(' ');
    const polyEl = document.createElementNS('http://www.w3.org/2000/svg', 'polygon');
    polyEl.setAttribute('points', ptsStr);
    polyEl.setAttribute('fill', 'rgba(34, 197, 94, 0.45)');
    polyEl.setAttribute('stroke', '#22c55e');
    polyEl.setAttribute('stroke-width', '3');
    svg.appendChild(polyEl);
  }

  // Auto-init on script load
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  // Export to window for app.js interoperability
  window.BIMViewer = {
    checkProjectBim,
    openBimSplitView,
    closeBimSplitView,
    alignToDrone,
    resetToPerspective,
  };
})();
