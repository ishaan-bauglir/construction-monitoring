import os
import pytest
from playwright.sync_api import sync_playwright

BASE_URL = "https://localhost:8000/ui/"


def pytest_addoption(parser):
    try:
        parser.addoption("--headed", action="store_true", default=False, help="Run visible browser window")
    except Exception:
        pass
    try:
        parser.addoption("--slowmo", type=int, default=0, help="Delay each action in ms for visible watching")
    except Exception:
        pass


@pytest.fixture(scope="session")
def browser_instance(request):
    # Check command-line option or environment variable
    headed_flag = False
    try:
        headed_flag = bool(request.config.getoption("--headed"))
    except Exception:
        pass
    is_headed = headed_flag or os.environ.get("HEADED") == "1"

    slow_mo_val = 0
    try:
        slow_mo_val = int(request.config.getoption("--slowmo") or 0)
    except Exception:
        pass
    if slow_mo_val == 0 and os.environ.get("SLOWMO"):
        slow_mo_val = int(os.environ.get("SLOWMO"))
    
    # When headed, default to 600ms delay so user can comfortably watch every UI change
    if is_headed and slow_mo_val == 0:
        slow_mo_val = 600

    with sync_playwright() as p:
        browser = None
        for channel in ["chrome", "msedge", None]:
            try:
                kwargs = {
                    "headless": not is_headed,
                    "slow_mo": slow_mo_val if is_headed else 0
                }
                if channel:
                    kwargs["channel"] = channel
                browser = p.chromium.launch(**kwargs)
                break
            except Exception:
                continue
        if not browser:
            browser = p.chromium.launch(
                headless=not is_headed,
                slow_mo=slow_mo_val if is_headed else 0
            )
        yield browser
        browser.close()


@pytest.fixture(scope="function")
def page(browser_instance):
    context = browser_instance.new_context(
        ignore_https_errors=True,
        viewport={"width": 1440, "height": 900}
    )
    pg = context.new_page()
    yield pg
    context.close()


@pytest.fixture(scope="function")
def site_page(page):
    page.goto(BASE_URL)
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(800)
    return page
