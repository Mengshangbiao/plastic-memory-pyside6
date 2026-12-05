"""Exercise an exported game in installed Chrome/Edge (optional: pip install playwright).

Run from the project root: python tools/verify_web_export.py --project projects/七秒工坊
"""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# Verification-only dependencies can be kept out of the user's Python environment.
if (ROOT / ".temp/web-test-deps").is_dir():
    sys.path.insert(0, str(ROOT / ".temp/web-test-deps"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", default="projects/七秒工坊")
    parser.add_argument("--channel", default="chrome")
    args = parser.parse_args()
    from playwright.sync_api import sync_playwright
    from plastic_memory.services.web_export import export_web_package

    source = Path(args.project)
    if source.is_dir():
        source /= "project.json"
    data = json.loads(source.read_text("utf-8"))
    out = export_web_package(source, data, ROOT / ".temp/web-browser-check", overwrite=True)
    evidence = ROOT / ".temp/web-browser-evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    results, errors = [], []
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel=args.channel, headless=True)
        for route in range(3):
            page = browser.new_page(viewport={"width":1280,"height":720}, reduced_motion="reduce")
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
            page.add_init_script(f"Math.random=()=>{(route + .25) / 3};")
            page.goto((out / "index.html").as_uri())
            page.get_by_role("button", name="进入游戏", exact=True).click()
            page.evaluate("""() => {
                window.assetWarnings=[];
                new MutationObserver(() => {
                    const message=document.getElementById('toast').textContent;
                    if (/素材无法加载|音频无法播放|播放遇到问题/.test(message) && !assetWarnings.includes(message)) assetWarnings.push(message);
                }).observe(document.getElementById('toast'),{childList:true,subtree:true});
            }""")
            page.get_by_role("button", name="菜单", exact=True).click()
            if route == 0:
                page.screenshot(path=str(evidence / "opening.png"))
                # Opening picture actions must open a dialog without starting a story.
                load_button = page.locator(".stage-action[aria-label='读取存档']")
                if load_button.count():
                    load_button.click()
                    assert page.locator("#modal-title").inner_text() == "读取存档"
                    assert page.locator("#dialogs .line").count() == 0
                    page.locator("#modal-close").click()
            start = page.locator(".stage-action[aria-label='开始游戏']")
            if start.count():
                start.first.click()
            else:
                page.mouse.click(640, 650)
            page.wait_for_selector("#dialogs .line")
            if route == 0:
                page.wait_for_timeout(500)
                page.screenshot(path=str(evidence / "story.png"))
                page.get_by_role("button", name="存档", exact=True).click()
                page.get_by_role("button", name="存档槽 1", exact=False).click()
                page.wait_for_function("!document.getElementById('modal').open")
                saved = page.evaluate("Object.keys(localStorage).filter(k=>k.endsWith(':slot1')).map(k=>JSON.parse(localStorage[k]))[0]")
                assert saved and saved["node"]
                page.keyboard.press("Space")
                page.keyboard.press("Space")
                page.get_by_role("button", name="读档", exact=True).click()
                page.get_by_role("button", name="存档槽 1", exact=False).click()
                page.wait_for_function("!document.getElementById('modal').open")
                page.get_by_role("button", name="设置", exact=True).click()
                page.locator("input[type=range]").first.fill("0")
                page.locator("input[type=range]").first.dispatch_event("change")
                page.locator("#modal-close").click()
                page.get_by_role("button", name="历史", exact=True).click()
                assert page.locator(".history-entry").count() > 0
                page.locator("#modal-close").click()
            selected = []
            for step in range(800):
                if page.locator("#ending").is_visible():
                    break
                choices = page.locator("#choices button")
                if choices.count():
                    index = min(route, choices.count() - 1)
                    selected.append(choices.nth(index).inner_text())
                    choices.nth(index).click()
                elif page.locator("[data-tool=skip]").get_attribute("aria-pressed") != "true":
                    page.locator("[data-tool=skip]").click()
                page.wait_for_timeout(40)
            else:
                raise AssertionError("Story did not reach an ending")
            text = page.locator("#dialogs .line").last.inner_text()
            assert text
            errors.extend(page.evaluate("assetWarnings"))
            page.screenshot(path=str(evidence / f"ending-{route}.png"))
            page.locator("#ending").click()
            assert page.locator("#dialogs .line").count() == 0
            results.append({"route":route,"choices":selected,"ending_text":text})
            page.close()
        mobile = browser.new_page(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True)
        mobile.goto((out / "index.html").as_uri())
        mobile.get_by_role("button", name="进入游戏", exact=True).tap()
        mobile.screenshot(path=str(evidence / "mobile.png"))
        assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth")
        mobile.close()
        browser.close()
    report = {"channel":args.channel,"routes":results,"errors":errors}
    (evidence / f"{args.channel}-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(report, ensure_ascii=True))
    if errors:
        raise AssertionError("Browser errors: " + repr(errors))


if __name__ == "__main__":
    main()
