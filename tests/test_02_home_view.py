import pytest

def test_home_hero_and_controls(site_page):
    assert site_page.is_visible("#homeView")
    hero_h1 = site_page.locator(".home-hero h1").text_content()
    assert "Your Job Sites" in hero_h1
    assert site_page.is_visible("#homeTutorialBtn")
    assert site_page.is_visible("#homeNewProjectBtn")

def test_home_projects_grid(site_page):
    grid = site_page.locator("#homeProjectsGrid")
    assert grid.is_visible()
    cards = site_page.locator("#homeProjectsGrid .project-card")
    assert cards.count() > 0

    count_badge = site_page.locator("#homeProjectCount")
    if count_badge.is_visible():
        count_val = int(count_badge.text_content().strip())
        assert count_val == cards.count()

def test_new_job_site_panel_toggle(site_page):
    panel = site_page.locator("#homeNewProjectPanel")
    assert not panel.is_visible()

    # Open panel
    site_page.click("#homeNewProjectBtn")
    site_page.wait_for_timeout(300)
    assert panel.is_visible()

    # Check key inputs
    assert site_page.is_visible("#homeProjName")
    assert site_page.is_visible("#homeProjType")
    assert site_page.is_visible("#homeProjDesc")

    # Cancel button closes panel
    site_page.click("#homeCancelNewProject")
    site_page.wait_for_timeout(300)
    assert not panel.is_visible()

def test_open_project_to_inspector(site_page):
    # Find a project card and click it
    first_card = site_page.locator("#homeProjectsGrid .project-card").first
    assert first_card.is_visible()
    first_card.click()
    site_page.wait_for_timeout(800)

    # Should switch to Inspector view
    assert site_page.is_visible("#inspectorView")
    assert not site_page.is_visible("#homeView")
