#!/usr/bin/env python3
"""Site Progress - Live Interactive Visual Tour.

Launches a visible Chrome browser window and drives the UI through all
features in slow motion so you can watch everything interact live.

Usage:
    python tests/watch_live_demo.py
"""

from __future__ import annotations

import sys
import time
from playwright.sync_api import sync_playwright

BASE_URL = "https://localhost:8000/ui/"


def banner(text: str):
    print("\n" + "=" * 60)
    print(f"  🎬 {text}")
    print("=" * 60)


def run_demo():
    print("\nLaunching visible browser window... Watch your screen!\n")

    with sync_playwright() as p:
        # Launch real browser on screen with slow motion
        browser = None
        for channel in ["chrome", "msedge", None]:
            try:
                kwargs = {"headless": False, "slow_mo": 700}
                if channel:
                    kwargs["channel"] = channel
                browser = p.chromium.launch(**kwargs)
                break
            except Exception:
                continue

        if not browser:
            browser = p.chromium.launch(headless=False, slow_mo=700)

        context = browser.new_context(
            ignore_https_errors=True,
            viewport={"width": 1400, "height": 900}
        )
        page = context.new_page()

        # 1. Open Site
        banner("1. Loading Construction Monitoring Intelligence...")
        page.goto(BASE_URL)
        page.wait_for_timeout(1500)

        # 2. Explore New Job Site Drawer
        banner("2. Testing 'New Job Site' Drawer & Archetype Presets...")
        page.click("#homeNewProjectBtn")
        page.wait_for_timeout(800)

        page.fill("#homeProjName", "Skyline Tower A")
        page.select_option("#homeProjType", "building")
        page.fill("#homeProjDesc", "High-rise commercial construction survey")
        page.check("#homeGeoEnable")
        page.wait_for_timeout(1200)

        # Close drawer
        page.click("#homeCancelNewProject")
        page.wait_for_timeout(800)

        # 3. Select Metro Project Workspace
        banner("3. Opening 'metro-test-on-server-1' Project Workspace...")
        metro_card = page.locator("#homeProjectsGrid .project-card[data-site-id='metro-test-on-server-1']")
        if metro_card.count() > 0:
            metro_card.click()
        else:
            page.locator("#homeProjectsGrid .project-card").first.click()
        page.wait_for_timeout(2000)

        # 4. Interact with Linear Corridor Green Progress Bar
        banner("4. Interacting with Linear Metro Progress Green Bar...")
        page.hover(".metro-green-bar-track")
        page.wait_for_timeout(1000)

        # 5. Play with Image Layer Transparency Slider
        banner("5. Adjusting AI Detection Layer Opacity Slider...")
        slider = page.locator("#alpha")
        if slider.is_visible():
            slider.fill("20")
            page.wait_for_timeout(700)
            slider.fill("90")
            page.wait_for_timeout(700)
            slider.fill("45")
            page.wait_for_timeout(800)

        # 5b. Click Element to inspect in Sidebar on the right
        banner("5b. Clicking Element to inspect in Sidebar on the right...")
        hits = page.locator(".elem-hit")
        if hits.count() > 0:
            hits.first.click(force=True)
            page.wait_for_timeout(1500)
            if hits.count() > 1:
                hits.nth(1).click(force=True)
                page.wait_for_timeout(1500)

        # 6. Natural Language Query
        banner("6. Typing in Natural Language Search Engine...")
        page.fill("#nlQuery", "pier cap rebar")
        page.wait_for_timeout(1000)
        page.fill("#nlQuery", "")
        page.wait_for_timeout(600)

        # 7. Select a capture with GPS & Open Drone GPS Satellite Map
        banner("7. Opening Interactive Drone GPS Geolocation Satellite Map...")
        caps = page.locator("#captureList .cap")
        if caps.count() > 10:
            caps.nth(10).click()
            page.wait_for_timeout(1200)

            # Change map tile provider
            tile_select = page.locator("#geoTileLayerSelect")
            if tile_select.is_visible():
                tile_select.select_option("osm")
                page.wait_for_timeout(1000)
                tile_select.select_option("esri")
                page.wait_for_timeout(1000)

            # Zoom / Focus active
            focus_btn = page.locator("#geoFocusActiveBtn")
            if focus_btn.is_visible():
                focus_btn.click()
                page.wait_for_timeout(800)

            # Toggle map off and back on
            page.click("#geoMapClose")
            page.wait_for_timeout(800)
            page.click("#geoMapToggleBtn")
            page.wait_for_timeout(1000)

        # 8. Presentation / Slide Deck Builder Modal
        banner("8. Launching Presentation Report Deck Generator...")
        pres_btn = page.locator("#viewerPresentationBtn")
        if pres_btn.is_visible():
            pres_btn.click()
            page.wait_for_timeout(1200)

            # Switch to custom preset
            custom_pill = page.locator(".pbi-preset-pill[data-preset='custom']")
            if custom_pill.is_visible():
                custom_pill.click()
                page.wait_for_timeout(600)

            # Toggle executive and charts blocks
            page.uncheck("#blockCharts")
            page.wait_for_timeout(600)
            page.check("#blockCharts")
            page.wait_for_timeout(800)

            # Close presentation modal
            page.click("#closePresentationModal")
            page.wait_for_timeout(800)

        # 9. Milestone Configuration Modal
        banner("9. Opening Milestone Configuration Editor...")
        milestone_btn = page.locator("#metroSectorMilestoneBtn")
        if milestone_btn.is_visible():
            milestone_btn.click()
            page.wait_for_timeout(1200)
            page.click("#closeMilestoneModal")
            page.wait_for_timeout(800)

        # 10. Interactive Walkthrough / Tutorial
        banner("10. Exploring Interactive Onboarding Tutorial...")
        page.click("#navTutorialBtn")
        page.wait_for_timeout(1200)

        # Step through tutorial
        for step in range(3):
            page.click("#tutNextBtn")
            page.wait_for_timeout(1000)

        page.click("#tutResetBtn")
        page.wait_for_timeout(1000)

        # Return to workspace
        page.click("#tutOpenLiveBtn")
        page.wait_for_timeout(1500)

        banner("Demo tour completed successfully! Closing browser window.")
        page.wait_for_timeout(1500)
        browser.close()


if __name__ == "__main__":
    try:
        run_demo()
    except KeyboardInterrupt:
        print("\nDemo interrupted by user.")
        sys.exit(0)
