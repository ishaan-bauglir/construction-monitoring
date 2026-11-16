import pytest

def test_inspector_layout_and_rail(site_page):
    # Select metro site
    site_page.click("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
    site_page.wait_for_timeout(1500)

    # Left rail
    assert site_page.is_visible(".rail")
    # File picker buttons
    assert site_page.is_visible("#btnBrowseFiles")
    assert site_page.is_visible("#btnBrowseFolder")
    # Staged & completed capture sections
    assert site_page.is_visible("#stagedSection")
    assert site_page.is_visible("#completedSection")
    # Central viewer canvas
    assert site_page.is_visible("#viewer")
    # Inspector sidebar element exists in DOM
    assert site_page.locator("#inspectorSidebar").count() > 0

def test_metro_timeline_and_green_bar(site_page):
    # Select metro site which activates corridor green bar
    site_page.click("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
    site_page.wait_for_selector(".metro-green-bar-track", state="visible", timeout=7000)

    # Metro progress green bar track & components
    assert site_page.is_visible(".metro-green-bar-track")
    assert site_page.locator("#metroGreenBarFill").count() > 0
    assert site_page.is_visible("#metroGreenBarTicks")
    assert site_page.is_visible("#metroGreenBarMilestones")
    assert site_page.is_visible("#metroCompareDatesBtn")
    assert site_page.is_visible("#metroSectorMilestoneBtn")

def test_building_slicer_controls(site_page):
    # Select building site which activates PBI slicer bar
    home_card = site_page.locator("#homeProjectsGrid .project-card[data-site-id='home-test-1']")
    assert home_card.count() > 0
    home_card.click()
    site_page.wait_for_timeout(1500)

    # Check slicer controls
    assert site_page.is_visible("#pbiSlicerBar")
    assert site_page.is_visible("#slicerOverallBtn")
    assert site_page.is_visible("#slicerDailyBtn")
    assert site_page.is_visible("#slicerSingleBtn")
    assert site_page.is_visible("#slicerRangeBtn")

    # Click Daily view
    site_page.click("#slicerDailyBtn")
    site_page.wait_for_timeout(300)
    assert site_page.is_visible("#slicerDateSelect")

    # Click back to Overall view
    site_page.click("#slicerOverallBtn")
    site_page.wait_for_timeout(300)

def test_nl_search_inputs(site_page):
    site_page.click("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
    site_page.wait_for_timeout(1500)

    query_input = site_page.locator("#nlQuery")
    search_btn = site_page.locator("#nlSearchBtn")

    assert query_input.is_visible()
    assert search_btn.is_visible()

    # Fill and test input
    query_input.fill("pier cap")
    site_page.wait_for_timeout(200)
    assert query_input.input_value() == "pier cap"
    query_input.fill("")

def test_viewer_alpha_slider(site_page):
    site_page.click("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
    site_page.wait_for_timeout(1500)

    slider = site_page.locator("#alpha")
    assert slider.is_visible()
    slider.fill("70")
    site_page.wait_for_timeout(200)
    assert slider.input_value() == "70"
    badge = site_page.locator("#alphaVal")
    assert "0.7" in badge.text_content()

def test_element_inspector_sidebar(site_page):
    # Select metro site with detections
    site_page.click("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
    site_page.wait_for_selector(".elem-hit", state="attached", timeout=7000)

    # Verify element hitboxes exist
    hits = site_page.locator(".elem-hit")
    assert hits.count() > 0

    elem_panel = site_page.locator("#elemPanel")
    sidebar = site_page.locator("#inspectorSidebar")

    # Click first element hitbox
    hits.first.click(force=True)
    site_page.wait_for_timeout(500)

    # Element panel must be open and visible on the right sidebar
    assert elem_panel.is_visible()
    assert sidebar.is_visible()
    assert "hidden" not in (elem_panel.get_attribute("class") or "")

    # Check title and content
    title = site_page.locator("#elemTitle").text_content()
    assert "#0" in title or "column" in title or len(title) > 0
    assert site_page.is_visible("#elemBody .elem-meta")

    # Close panel
    site_page.click("#elemClose")
    site_page.wait_for_timeout(300)
    assert not elem_panel.is_visible()
