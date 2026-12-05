"""Browser integration checks for animation continuity, audio, saves and static hosting."""

import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import struct
import sys
import threading
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / ".temp/web-test-deps"))


def fixture():
    from plastic_memory.core.graph import GraphModel
    from plastic_memory.core.stage import _stage_image
    from plastic_memory.qt import QColor, QImage
    from plastic_memory.services.web_export import export_web_package

    root = ROOT / ".temp/web-runtime-fixture/测试 # 剧情"
    for cat in ("char", "voice", "bgm", "sfx"):
        (root / "assets" / cat).mkdir(parents=True, exist_ok=True)
    for name, color in (("红 #.png", "red"), ("绿.png", "lime"), ("蓝.png", "blue")):
        img = QImage(100, 100, QImage.Format.Format_RGB32)
        img.fill(QColor(color))
        assert img.save(str(root / "assets/char" / name))
    for cat in ("bgm", "voice", "sfx"):
        with wave.open(str(root / "assets" / cat / "声音 #.wav"), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(8000)
            out.writeframes(struct.pack("<h", 0) * 8000)
    model = GraphModel()
    for nid, kind in (("start", "开幕"), ("scene", "事件"), ("chosen", "选项"),
                      ("second", "事件"), ("empty", "事件"), ("locked", "选项"), ("free", "选项"),
                      ("random", "乱数选择"), ("end", "结局"), ("other", "结局")):
        model.add_node(kind, 0, 0, node_id=nid)
    for a, b in (("start", "scene"), ("scene", "chosen"), ("chosen", "second"),
                 ("second", "empty"), ("empty", "locked"), ("empty", "free"), ("locked", "random"),
                 ("free", "other"), ("random", "end"), ("random", "other")):
        model.connect(a, b)
    actor = _stage_image("char", "红 #.png", 300, 300, 100, 100)
    opening = dict(actor, x=800, y=450, action="start")
    model.nodes["start"]["open_stage"] = {"images": [opening, dict(actor, x=400, y=450, action="load"), dict(actor, x=1200, y=450, action="settings")]}
    first = dict(actor, appear="fade", motions=[
        {"kind": "变化", "dur": 120, "to": {"x": 400}},
        {"kind": "差分", "dur": 120, "replace": "绿.png"},
        {"kind": "隐藏", "dur": 120, "to_op": .7, "sfx": "声音 #.wav"}])
    model.nodes["scene"]["event_props"]["bgm"] = "声音 #.wav"
    model.nodes["scene"]["segments"] = [
        {"char": "旁白", "text": "第一段 <script>测试</script>", "voice": "声音 #.wav", "text_speed": 100,
         "dlg": {"use": True, "x": 70, "y": 70, "w": 900, "h": 180, "disappear": "keep", "appear": "fade"}, "stage": {"images": [first]}},
        {"char": "旁白", "text": "第二段继承绿色", "text_speed": 100, "stage": {"images": [dict(actor, x=400, motions=[{"kind": "差分", "dur": 600, "replace": "绿.png"}])]}},
        {"char": "旁白", "text": "第三段变成蓝色", "text_speed": 100, "stage": {"images": [dict(actor, x=400, motions=[{"kind": "差分", "dur": 180, "replace": "蓝.png"}])]}},
    ]
    model.nodes["chosen"].update(btn_text="继续", choice_text="请选择")
    model.nodes["second"]["event_props"]["blackout"] = True
    model.nodes["second"]["event_props"]["bgm"] = "none"
    model.nodes["second"]["segments"] = [{"text": "新场景红色", "text_speed": 100, "stage": {"images": [dict(actor, x=400)]}}]
    model.nodes["locked"].update(btn_text="条件已解锁", require=["O:chosen"])
    model.nodes["free"].update(btn_text="普通选项")
    model.nodes["end"]["segments"] = [{"text": "完成结局", "text_speed": 100}]
    model.nodes["other"]["segments"] = [{"text": "其他结局", "text_speed": 100}]
    return export_web_package(root / "project.json", model, ROOT / ".temp/web-runtime-exports", overwrite=True)


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    from playwright.sync_api import sync_playwright
    from plastic_memory.qt import QImage
    out = fixture()
    errors = []
    evidence = ROOT / ".temp/web-browser-evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width":1600,"height":900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("Math.random=()=>0;")
        page.add_init_script("""window.testMedia=[];
            const NativeAudio=window.Audio;
            window.Audio=function(src){const media=new NativeAudio(src);testMedia.push(media);return media;};
            window.Audio.prototype=NativeAudio.prototype;
        """)
        page.goto((out / "index.html").as_uri())
        page.get_by_role("button", name="进入游戏", exact=True).click()
        page.get_by_role("button", name="菜单", exact=True).click()
        page.get_by_role("button", name="游戏设置", exact=True).click()
        assert page.locator("#modal-title").inner_text() == "游戏设置"
        page.locator("#modal-close").click()
        page.get_by_role("button", name="开始游戏", exact=True).click()
        page.wait_for_timeout(1100)

        def pixel():
            # file:// images intentionally taint Canvas readback; inspect the browser's rendered pixels.
            color = QImage.fromData(page.locator("#scene").screenshot()).pixelColor(400, 300)
            return [color.red(), color.green(), color.blue(), color.alpha()]

        assert pixel()[1] > 120 and pixel()[0] < 10, pixel()
        assert page.locator("#dialogs .line").last.inner_text() == "第一段 <script>测试</script>"
        assert not page.locator("#dialogs script").count()
        assert page.evaluate("testMedia.some(m=>m.src.includes('/bgm/') && m.loop && !m.paused && !m.error)")
        assert page.evaluate("testMedia.some(m=>m.src.includes('/voice/') && m.readyState>=2 && !m.error)")
        page.get_by_role("button", name="存档", exact=True).click()
        page.get_by_role("button", name="存档槽 1", exact=False).click()
        page.keyboard.press("Space")
        page.wait_for_timeout(160)
        assert page.locator("#dialogs .line").last.inner_text() == "第二段继承绿色"
        assert pixel()[1] > 240 and pixel()[0] < 10, pixel()
        assert page.locator(".dialogue").count() == 2
        page.get_by_role("button", name="隐藏", exact=True).click()
        assert page.locator("#dialogs").is_hidden()
        page.keyboard.press("h")
        assert page.locator("#dialogs").is_visible()
        page.keyboard.press("Space")
        page.wait_for_timeout(260)
        assert pixel()[2] > 240 and pixel()[1] < 10, pixel()

        # Export a save, advance, then import it through the actual file picker.
        page.get_by_role("button", name="存档", exact=True).click()
        with page.expect_download() as download:
            page.get_by_role("button", name="导出当前进度", exact=True).click()
        save_path = evidence / "browser-save.json"
        download.value.save_as(save_path)
        save = json.loads(save_path.read_text("utf-8"))
        assert save["seg_index"] == 2 and save["bgm"] == "声音 #.wav"
        page.locator("#modal-close").click()
        page.keyboard.press("Space")
        page.get_by_role("button", name="继续", exact=True).click()
        page.wait_for_selector("#veil", state="visible")
        page.mouse.click(1100, 650)
        page.wait_for_selector("#veil", state="hidden")
        assert page.locator("#dialogs .line").last.inner_text() == "新场景红色"
        assert pixel()[0] > 240 and pixel()[1] < 10, pixel()
        assert page.evaluate("testMedia.filter(m=>m.src.includes('/bgm/')).every(m=>m.paused)")
        page.keyboard.press("Space")
        assert page.get_by_role("button", name="条件已解锁", exact=True).is_visible()
        page.get_by_role("button", name="存档", exact=True).click()
        page.get_by_role("button", name="存档槽 2", exact=False).click()
        page.get_by_role("button", name="读档", exact=True).click()
        page.get_by_role("button", name="存档槽 2", exact=False).click()
        assert page.get_by_role("button", name="条件已解锁", exact=True).is_visible()
        page.get_by_role("button", name="条件已解锁", exact=True).click()
        page.wait_for_selector("#ending", state="visible")
        page.get_by_role("button", name="读档", exact=True).click()
        with page.expect_file_chooser() as chooser:
            page.get_by_role("button", name="导入存档文件", exact=True).click()
        chooser.value.set_files(str(save_path))
        page.wait_for_function("!document.getElementById('modal').open")
        page.wait_for_timeout(240)
        assert page.locator("#dialogs .line").last.inner_text() == "第三段变成蓝色"
        assert pixel()[2] > 240 and pixel()[1] < 10, pixel()
        page.get_by_role("button", name="读档", exact=True).click()
        invalid = dict(save, seg_index=999)
        with page.expect_file_chooser() as chooser:
            page.get_by_role("button", name="导入存档文件", exact=True).click()
        chooser.value.set_files({"name":"invalid.json", "mimeType":"application/json", "buffer":json.dumps(invalid).encode()})
        page.wait_for_function("document.getElementById('toast').textContent.includes('导入失败')")
        assert page.locator("#dialogs .line").last.inner_text() == "第三段变成蓝色"
        page.locator("#modal-close").click()
        # A reload must preserve the slot stored earlier.
        page.reload()
        page.get_by_role("button", name="进入游戏", exact=True).click()
        page.get_by_role("button", name="读取存档", exact=True).click()
        page.get_by_role("button", name="存档槽 1", exact=False).click()
        page.wait_for_timeout(850)
        assert page.locator("#dialogs .line").last.inner_text() == "第一段 <script>测试</script>"
        page.close()

        handler = functools.partial(QuietHandler, directory=str(out))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            hosted = browser.new_page()
            hosted.on("pageerror", lambda error: errors.append(str(error)))
            hosted.goto(f"http://127.0.0.1:{server.server_port}/index.html")
            hosted.get_by_role("button", name="进入游戏", exact=True).click()
            hosted.get_by_role("button", name="开始游戏", exact=True).click()
            hosted.wait_for_timeout(800)
            assert hosted.locator("#dialogs .line").last.inner_text() == "第一段 <script>测试</script>"
            hosted.close()

            restricted = browser.new_page()
            restricted.add_init_script("Object.defineProperty(window,'localStorage',{get(){throw new DOMException('Storage disabled','SecurityError')}})")
            restricted.goto(f"http://127.0.0.1:{server.server_port}/index.html")
            restricted.get_by_role("button", name="进入游戏", exact=True).click()
            restricted.get_by_role("button", name="开始游戏", exact=True).click()
            restricted.get_by_role("button", name="菜单", exact=True).click()
            restricted.get_by_role("button", name="存档", exact=True).click()
            restricted.get_by_role("button", name="存档槽 1", exact=False).click()
            assert "浏览器未允许保存数据" in restricted.locator("#toast").inner_text()
            restricted.close()
        finally:
            server.shutdown()
            server.server_close()
        browser.close()
    assert not errors, errors
    print("PASS: local files, encoded asset names, image actions, animations, expression inheritance/reset, custom dialogs, blackout, condition choices, audio, save/reload, JSON import/export, invalid saves, static HTTP, restricted storage")


if __name__ == "__main__":
    main()
