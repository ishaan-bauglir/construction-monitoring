import pytest

def test_presentation_modal_workflow(site_page):
    # Select a project that has analyzed captures
    site_page.click("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
    site_page.wait_for_selector("#viewerPresentationBtn", state="visible", timeout=8000)

    # Open presentation modal
    site_page.click("#viewerPresentationBtn")
    site_page.wait_for_selector("#presentationModal", state="visible", timeout=6000)
    pres_modal = site_page.locator("#presentationModal")
    assert pres_modal.is_visible()

    # In default 'overall' preset, blocks are locked
    assert site_page.locator("#blockCover").is_disabled()
    assert site_page.locator("#blockExecutive").is_disabled()

    # Switch to 'Custom' preset pill to unlock block toggles
    custom_pill = site_page.locator(".pbi-preset-pill[data-preset='custom']")
    assert custom_pill.is_visible()
    custom_pill.click()
    site_page.wait_for_timeout(200)

    # Now executive block is unlocked and toggleable
    assert not site_page.locator("#blockExecutive").is_disabled()
    site_page.uncheck("#blockExecutive")
    assert not site_page.is_checked("#blockExecutive")
    site_page.check("#blockExecutive")
    assert site_page.is_checked("#blockExecutive")

    # Close modal
    site_page.click("#closePresentationModal")
    site_page.wait_for_timeout(400)
    assert not pres_modal.is_visible()

def test_milestone_config_modal(site_page):
    # Select metro project
    site_page.click("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
    site_page.wait_for_timeout(1500)

    # Open Milestone Config via metro sector milestone button
    open_btn = site_page.locator("#metroSectorMilestoneBtn")
    assert open_btn.is_visible()
    open_btn.click()
    site_page.wait_for_timeout(500)

    modal = site_page.locator("#milestoneConfigModal")
    assert modal.is_visible()

    # Check preset selector & stages list
    assert site_page.is_visible("#modalPresetSelect")
    assert site_page.is_visible("#modalStagesList")
    assert site_page.is_visible("#modalAddStageBtn")

    # Close modal
    site_page.click("#closeMilestoneModal")
    site_page.wait_for_timeout(400)
    assert not modal.is_visible()

def test_automation_settings_modal(site_page):
    site_page.click("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
    site_page.wait_for_timeout(1500)

    # Open Automation modal via quick setup pill
    quick_btn = site_page.locator("#btnQuickSetupAuto")
    if not quick_btn.is_visible():
        quick_btn = site_page.locator("#btnAutoConfigModal")
    assert quick_btn.is_visible()
    quick_btn.click()
    site_page.wait_for_timeout(500)

    auto_modal = site_page.locator("#automationModal")
    assert auto_modal.is_visible()

    # Enable automation checkbox to disclose subpanels
    auto_cb = site_page.locator("#modalAutoEnable")
    assert auto_cb.is_visible()
    site_page.check("#modalAutoEnable")
    site_page.wait_for_timeout(300)

    # Now settings body & test connection button are visible
    assert site_page.is_visible("#btnModalTestConn")

    # Switch source to DJI Drone and verify DJI controls appear
    site_page.check("input[name='modalAutoSource'][value='dji_drone']")
    site_page.wait_for_timeout(200)
    assert site_page.is_visible("#btnModalDetectDji")

    # Switch back to Google Drive
    site_page.check("input[name='modalAutoSource'][value='google_drive']")
    site_page.wait_for_timeout(200)
    assert site_page.is_visible("#modalGdriveBox")

    # Close modal
    site_page.click("#closeAutoModal")
    site_page.wait_for_timeout(400)
    assert not auto_modal.is_visible()

def test_new_project_type_modal(site_page):
    # Navigate to Home
    site_page.click("#navHomeBtn")
    site_page.wait_for_timeout(500)

    # Open New Project panel
    site_page.click("#homeNewProjectBtn")
    site_page.wait_for_timeout(400)

    # Click "+ Create New Type" button
    site_page.click("#homeCreateNewTypeBtn")
    site_page.wait_for_timeout(400)

    type_modal = site_page.locator("#newProjectTypeModal")
    assert type_modal.is_visible()

    # Verify fields
    assert site_page.is_visible("#newTypeName")
    assert site_page.is_visible("#newTypeDesc")
    assert site_page.is_visible("#newTypeBasePreset")

    # Close modal
    site_page.click("#closeNewTypeModal")
    site_page.wait_for_timeout(400)
    assert not type_modal.is_visible()
