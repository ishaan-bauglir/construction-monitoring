import pytest

def test_page_title_and_branding(site_page):
    assert "Site Progress" in site_page.title()
    brand_name = site_page.locator(".brand-name").text_content()
    assert "Site Progress" in brand_name
    edition = site_page.locator(".brand-edition").text_content()
    assert "Construction Intelligence" in edition

def test_engine_badge_health(site_page):
    badge = site_page.locator("#engineBadge")
    assert badge.is_visible()
    site_page.wait_for_timeout(1000)
    badge_text = badge.text_content().lower()
    assert any(term in badge_text for term in ["engine", "ready", "cpu", "cuda", "mps", "sac"])

def test_topbar_tab_navigation(site_page):
    # Initial state should show homeView
    assert site_page.is_visible("#homeView")
    assert not site_page.is_visible("#inspectorView")
    assert not site_page.is_visible("#tutorialView")

    # Navigate to Inspector
    site_page.click("#navInspectorBtn")
    site_page.wait_for_timeout(500)
    assert site_page.is_visible("#inspectorView")
    assert not site_page.is_visible("#homeView")
    assert not site_page.is_visible("#tutorialView")

    # Navigate to Tutorial
    site_page.click("#navTutorialBtn")
    site_page.wait_for_timeout(500)
    assert site_page.is_visible("#tutorialView")
    assert not site_page.is_visible("#homeView")
    assert not site_page.is_visible("#inspectorView")

    # Return to Home (Sites)
    site_page.click("#navHomeBtn")
    site_page.wait_for_timeout(500)
    assert site_page.is_visible("#homeView")
    assert not site_page.is_visible("#inspectorView")

def test_project_selector_modal(site_page):
    # Click project tag button
    site_page.click("#projectSelectorBtn")
    site_page.wait_for_selector("#projectsModal", state="visible", timeout=7000)
    modal = site_page.locator("#projectsModal")
    assert modal.is_visible()

    # Verify project list in modal
    cards = site_page.locator("#projectsGrid .project-card")
    assert cards.count() > 0

    # Close modal via close button
    site_page.click("#closeProjectsModal")
    site_page.wait_for_timeout(400)
    assert not modal.is_visible()
