import pytest

def test_geomap_for_geospatial_site(site_page):
    # Select metro site which has GPS telemetry
    metro_card = site_page.locator("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
    assert metro_card.count() > 0
    metro_card.click()
    site_page.wait_for_selector("#captureList .cap", state="attached", timeout=8000)

    # Click capture item in rail that contains GPS telemetry (index 10)
    caps = site_page.locator("#captureList .cap")
    assert caps.count() > 10
    caps.nth(10).click()
    site_page.wait_for_selector("#geoMapContainer", state="visible", timeout=6000)

    # Geo Map panel should be open
    geo_panel = site_page.locator("#geoMapPanel")
    assert geo_panel.is_visible()

    # Verify controls
    assert site_page.is_visible("#geoTileLayerSelect")
    assert site_page.is_visible("#geoFitAllBtn")
    assert site_page.is_visible("#geoFocusActiveBtn")
    assert site_page.is_visible("#geoMapClose")

    # Toggle off via toggle button
    site_page.click("#geoMapToggleBtn")
    site_page.wait_for_timeout(400)
    assert not geo_panel.is_visible()

    # Toggle back on via toggle button
    site_page.click("#geoMapToggleBtn")
    site_page.wait_for_timeout(400)
    assert geo_panel.is_visible()

def test_split_compare_mode_state(site_page):
    # Select metro site
    metro_card = site_page.locator("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
    metro_card.click()
    site_page.wait_for_selector("#metroCompareDatesBtn", state="visible", timeout=8000)

    compare_btn = site_page.locator("#metroCompareDatesBtn")
    assert compare_btn.is_visible()

    # If disabled due to single survey in active sector, verify proper disabled state & tooltip
    if not compare_btn.is_enabled():
        assert "disabled" in (compare_btn.get_attribute("class") or "")
        assert "surveys" in (compare_btn.get_attribute("title") or "").lower()
    else:
        compare_btn.click()
        site_page.wait_for_timeout(600)
        split_container = site_page.locator("#splitCompareContainer")
        assert split_container.is_visible()
        site_page.click("#splitExitBtn")
        site_page.wait_for_timeout(400)
        assert not split_container.is_visible()
