import pytest

def test_tutorial_walkthrough_navigation(site_page):
    # Navigate to Tutorial via topbar
    site_page.click("#navTutorialBtn")
    site_page.wait_for_timeout(500)
    assert site_page.is_visible("#tutorialView")

    # Verify initial step card elements
    assert site_page.is_visible("#tutCard")
    assert site_page.is_visible("#tutStepTitle")
    initial_title = site_page.locator("#tutStepTitle").text_content()
    assert len(initial_title.strip()) > 0

    # Advance to next step
    next_btn = site_page.locator("#tutNextBtn")
    assert next_btn.is_visible()
    next_btn.click()
    site_page.wait_for_timeout(300)

    step2_title = site_page.locator("#tutStepTitle").text_content()
    assert step2_title != initial_title

    # Go back to previous step
    prev_btn = site_page.locator("#tutPrevBtn")
    assert prev_btn.is_visible()
    prev_btn.click()
    site_page.wait_for_timeout(300)

    back_title = site_page.locator("#tutStepTitle").text_content()
    assert back_title == initial_title

    # Test Reset button
    site_page.click("#tutNextBtn")
    site_page.wait_for_timeout(200)
    site_page.click("#tutResetBtn")
    site_page.wait_for_timeout(200)
    reset_title = site_page.locator("#tutStepTitle").text_content()
    assert reset_title == initial_title

def test_tutorial_open_live_inspector(site_page):
    site_page.click("#navTutorialBtn")
    site_page.wait_for_timeout(500)
    assert site_page.is_visible("#tutorialView")

    # Click 'Open Live Inspector'
    open_live_btn = site_page.locator("#tutOpenLiveBtn")
    assert open_live_btn.is_visible()
    open_live_btn.click()
    site_page.wait_for_timeout(600)

    # Should take user directly to Inspector workspace
    assert site_page.is_visible("#inspectorView")
    assert not site_page.is_visible("#tutorialView")
