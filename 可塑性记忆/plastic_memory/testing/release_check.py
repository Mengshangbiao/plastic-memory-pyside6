"""Exercise the shipped Workshop with the real player, on an isolated copy.

Also available in the frozen player via --verify-project PROJECT OUTPUT.
Evidence is written even on failure; source projects and shipped saves stay intact.
"""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import sys
import traceback

from PySide6.QtTest import QTest
from plastic_memory import paths
from plastic_memory.constants import STAGE_H, STAGE_W
from plastic_memory.core.graph import GraphModel, choice_group, choice_visible, validate_game
from plastic_memory.core.stage import _stage_image
from plastic_memory.qt import QApplication, QColor, QImage, QMainWindow, QMessageBox, QPainter, QRectF, QTimer, Qt
from plastic_memory.runtime.player import DlgGItem, PlayerPage, SaveSlotsDialog
from plastic_memory.services.audio import AudioBus
from plastic_memory.services.storage import DEFAULT_SETTINGS
from plastic_memory.ui.settings import PlayerSettingsDialog
from plastic_memory.ui.theme import QSS, _apply_dark_palette


def _require(condition, message):
    if not condition:
        raise AssertionError(message)


def _click_item(player, item, *, opening=False):
    QApplication.processEvents()
    point = player.view.mapFromScene(item.sceneBoundingRect().center())
    previous = (player._node, player._phase)
    QTest.mousePress(player.view.viewport(), Qt.MouseButton.LeftButton, pos=point)
    _require((player._node, player._phase) == previous, "鼠标按下时不应切换剧情")
    QTest.mouseRelease(player.view.viewport(), Qt.MouseButton.LeftButton, pos=point)
    for _ in range(100):
        QTest.qWait(20)
        if (player._node, player._phase) != previous:
            break
    if opening:
        _require(player._phase == "text", "开幕按钮释放后应开始剧情")


def _render(player, filename):
    image = QImage(STAGE_W, STAGE_H, QImage.Format.Format_ARGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    player.scene.render(painter, QRectF(0, 0, STAGE_W, STAGE_H),
                        QRectF(0, 0, STAGE_W, STAGE_H))
    painter.end()
    _require(image.save(str(filename)), "截图写入失败")
    return image


def _diff_continuity(player):
    """小柴连续保持生气差分：换句和读档均不得插入基础立绘帧。"""
    def sprite_hash():
        item = player.animator._identity["char/小柴_平静.png"]
        image = QImage(STAGE_W, STAGE_H, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        item.paint(painter)
        painter.end()
        return hashlib.sha256(bytes(image.constBits())).hexdigest()

    player._goto("n2")
    player._typer.finish()
    player._click()
    player.animator.skip()
    expected = sprite_hash()
    frames = 0
    for seg in (2, 3, 4, 5):
        player._typer.finish()
        player._click()
        _require(player._seg_i == seg, "差分验证未推进到预期段落")
        for elapsed in (0, 125, 250, 500):
            for animation in list(player.animator._anims):
                animation.setCurrentTime(elapsed)
            _require(sprite_hash() == expected, f"第 {seg + 1} 段 {elapsed} ms 出现差分闪回")
            frames += 1
    player._write_save(9)
    player._goto("n3")
    player._do_load_slot(9)
    _require(sprite_hash() == expected, "读档后差分状态丢失")
    return {"node": "n2", "unchanged_frames": frames, "save_load": "passed"}


def _image_buttons(player, output):
    """在副本的开幕替换按钮行为，实际点击图片并打开各类弹窗。"""
    opening = player.model.nodes[player._start_nid]
    original = opening["open_stage"]
    source = next(img for img in original["images"] if img.get("asset")
                  and player.assets.pixmap(img.get("cat", "char"), img["asset"]) is not None)
    image = _stage_image(source.get("cat", "char"), source["asset"], 800, 400, 320, 120)
    image["motions"] = [{"kind": "变化", "dur": 80, "to": {"x": 850, "rot": 12}}]
    results = []
    try:
        for action in ("load", "settings", "exit", "start", "legacy_start", "none"):
            behavior = {"start_button": True} if action == "legacy_start" else {"action": action}
            opening["open_stage"] = {"images": [dict(image, **behavior)]}
            player._goto(player._start_nid)
            player.animator.skip()
            item = next(iter(player.animator._items.values()))
            _require(not item._is_button and item._pm is not None, "图片按钮丢失原图外观")
            _require(item.state()["x"] == 850 and item.state()["rot"] == 12, "按钮运动丢失")
            _require(player._has_start == (action in ("start", "legacy_start")), "开始按钮判定错误")
            dialogs = []

            def dismiss():
                dialog = QApplication.activeModalWidget()
                if dialog is None:
                    return
                dialogs.append((type(dialog).__name__, player.scene.mouseGrabberItem() is None))
                dialog.grab().save(str(output / f"image-button-{action}.png"))
                if isinstance(dialog, QMessageBox):
                    QTest.mouseClick(dialog.button(QMessageBox.StandardButton.No), Qt.MouseButton.LeftButton)
                else:
                    dialog.reject()

            timer = QTimer(player)
            timer.timeout.connect(dismiss)
            timer.start(20)
            point = player.view.mapFromScene(item.sceneBoundingRect().center())
            try:
                QTest.mousePress(player.view.viewport(), Qt.MouseButton.LeftButton, pos=point)
                if action != "none":
                    _require(player._phase == "opening" and not dialogs, "按下图片时错误推进或打开弹窗")
                QTest.mouseRelease(player.view.viewport(), Qt.MouseButton.LeftButton, pos=point)
                QTest.qWait(120)
            finally:
                timer.stop()
                timer.deleteLater()
            expected = {"load": SaveSlotsDialog, "settings": PlayerSettingsDialog,
                        "exit": QMessageBox}.get(action)
            if expected:
                _require(dialogs == [(expected.__name__, True)], f"{action} 弹窗或鼠标释放错误：{dialogs}")
                _require(player._phase == "opening", f"{action} 同时推进了剧情")
            else:
                _require(player._phase == "text", f"{action} 未进入剧情")
            results.append({"action": action, "status": "passed", "dialogs": dialogs})
    finally:
        opening["open_stage"] = original
        player._goto(player._start_nid)
    return results


def _routes(player, output):
    result = []
    routes = [("o1", "o3"), ("o1", "o4"), ("o1", "o5"),
              ("o2", "o3"), ("o2", "o4")]
    for first, second in routes:
        for ending in ("n15", "n16", "n17"):
            player._goto(player._start_nid)
            player.animator.skip()

            class FixedRandom:
                def choice(self, values):
                    wanted = "x" + ending[1:]
                    _require(wanted in values, "随机目标缺失")
                    return wanted

            player._rng = FixedRandom()
            starts = [it for it in player.animator._items.values()
                      if it._start_button or (it._is_button and it._action == "start")]
            _require(len(starts) == 1, "教程开幕应有一个开始按钮")
            _click_item(player, starts[0], opening=True)
            visited, segments, selections = [], [], []
            for step in range(600):
                if not visited or visited[-1] != player._node:
                    visited.append(player._node)
                if player._phase == "ending":
                    break
                if player._phase == "choices":
                    options, _ = choice_group(player.model, player._node)
                    visible = [n for n in options if choice_visible(player.model, n, player._history)]
                    chosen = first if player._node == "n6" else second
                    if player._node == "n10":
                        _require(("o5" in visible) == (first == "o1"), "隐藏选项出现条件失效")
                    _require(chosen in visible, "所选分支不可见")
                    if ending == "n15" and second == "o3":
                        _render(player, output / f"choices-{first}-{player._node}.png")
                    selections.append({"node": player._node, "visible": visible, "chosen": chosen})
                    _click_item(player, player._choice_items[visible.index(chosen)])
                elif player._phase == "text":
                    segments.append([player._node, player._seg_i])
                    player._typer.finish()
                    player.animator.skip()
                    if player._phase != "ending":
                        # Follow the same action as a normal background click.
                        player._click()
                else:
                    raise AssertionError(f"剧情停在意外状态 {player._phase}")
                QApplication.processEvents()
            else:
                raise AssertionError("路线超过 600 步仍未结束")
            _require(player._node == ending, "随机结局不正确")
            _require(("n7" in visited) == (first == "o1"), "阿橘路线互斥失败")
            _require(("n8" in visited) == (first == "o2"), "小柴路线互斥失败")
            _require("n9" in visited and "n14" in visited, "合流场景缺失")
            _require("x" + ending[1:] in visited, "中转事件的正文被跳过")
            _require(not player._auto and not player._skipping, "结局未停止自动推进")
            _require(player._ending_btn.isVisible(), "缺少返回标题按钮")
            last_text = player.model.nodes[ending]["segments"][-1]["text"]
            text_item = player._cur_dlg.text_item if player._cur_dlg else player._dlg_text
            _require(text_item.toPlainText() == last_text, "末段文本未完整保留")
            for _ in range(3):
                player._click()
                player._advance()
            _require(player._node == ending and player._phase == "ending", "普通推进离开了结局")
            player._write_save(1)
            player._goto(player._start_nid)
            player._do_load_slot(1)
            player.animator.skip()
            _require(player._phase == "ending" and player._node == ending, "结局存读档不一致")
            _require(player._history == {"O:" + first, "O:" + second}, "读档丢失选择历史")
            if first == "o1" and second == "o3":
                player._toast.hide()
                _render(player, output / f"ending-{ending}.png")
                player.grab().save(str(output / f"native-ending-{ending}.png"))
            _click_item(player, player._ending_btn)
            QTest.qWait(1000)
            _require(player._phase == "opening", "手动返回标题失败")
            _require(not player._ending_btn.isVisible(), "返回标题后残留结局按钮")
            result.append({"choices": [first, second], "ending": ending,
                           "visited": visited, "segments": len(segments),
                           "selections": selections, "save_load": True, "return_title": True})
    return result


def _skins(player, output):
    original = player.model.to_dict()
    cases = []
    for skin in ("SAKURA", "night", "paper"):
        for count in (2, 3, 4):
            player.model = GraphModel()
            player.model.load_dict(deepcopy(original))
            player.model.skin = {"dialog": skin, "choice": skin}
            player._apply_skin()
            for i in range(2, count):
                nid = f"skin{i}"
                player.model.add_node("选项", 0, 0, node_id=nid)
                player.model.nodes[nid].update(btn_text=f"测试选项 {i + 1}", choice_text="选择下一步")
                player.model.connect("n6", nid)
                player.model.connect(nid, "n7")
            node = player.model.nodes["n6"]
            # Exercise a lingering custom panel immediately before choices.
            node["segments"][-1]["dlg"] = {
                "use": True, "x": 520, "y": 100, "w": 520, "h": 580,
                "fill": "#FFFFEE", "disappear": "keep", "appear": "none"}
            player._enter_event("n6", len(node["segments"]) - 1)
            _require(player._dlg_pool, "自定义对话框测试未建立")
            player._typer.finish()
            player.animator.skip()
            player._click()
            player._toast.hide()
            _require(len(player._choice_items) == count, "选项数量不正确")
            _require(not player._dlg_pool and not any(isinstance(it, DlgGItem)
                         for it in player.scene.items()), "选项出现时残留自定义面板")
            rectangles = [it.sceneBoundingRect() for it in player._choice_items]
            _require(all(r.bottom() < STAGE_H - 236 for r in rectangles), "选项覆盖下方对话框")
            _render(player, output / f"skin-{skin}-{count}.png")
            # Transparent canvas around each isolated button must remain transparent.
            item = player._choice_items[0]
            image = QImage(700, 164, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.translate(40, 40)
            item.paint(painter)
            painter.end()
            outside = all(image.pixelColor(x, y).alpha() == 0
                          for y in range(164) for x in range(700)
                          if not (40 <= x < 660 and 40 <= y < 124))
            _require(outside, "选项按钮绘制超出自身区域")
            cases.append({"skin": skin, "choices": count, "custom_panel_removed": True,
                          "paint_confined": True, "overlap": False})
    return cases


def verify_project(project_path, output):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = {"frozen": bool(getattr(sys, "frozen", False)), "platform": sys.platform,
              "status": "running", "routes": [], "skins": []}
    host = None
    try:
        source = Path(project_path).resolve()
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        game = output / "sandbox" / "七秒 工坊"
        game.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, game / "project.json")
        shutil.copytree(source.parent / "assets", game / "assets", dirs_exist_ok=True)
        with paths.use_data_root(output / "sandbox"):
            app = QApplication.instance() or QApplication([])
            _apply_dark_palette(app)
            app.setStyleSheet(QSS)
            host = QMainWindow()
            host.settings = dict(DEFAULT_SETTINGS)
            host.audio = AudioBus(host.settings, host)
            host.to_menu = host.close
            player = PlayerPage(host)
            host.setCentralWidget(player)
            host.resize(1280, 720)
            host.show()
            host.raise_()
            host.activateWindow()
            player.load(game / "project.json")
            QTest.qWait(200)
            player.grab().save(str(output / "native-opening.png"))
            errors, warnings = validate_game(player.model)
            _require(not errors, str(errors))
            report["validation"] = {"errors": errors, "warnings": warnings}
            report["qt_platform"] = app.platformName()
            report["image_buttons"] = _image_buttons(player, output)
            report["diff_continuity"] = _diff_continuity(player)
            report["routes"] = _routes(player, output)
            report["skins"] = _skins(player, output)
            _require(hashlib.sha256(source.read_bytes()).hexdigest() == before, "原工程被改写")
            report["source_unchanged"] = True
            report["status"] = "passed"
    except Exception:
        report["status"] = "failed"
        report["error"] = traceback.format_exc()
    finally:
        if host is not None:
            host.close()
        (output / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(verify_project(Path(sys.argv[1]), Path(sys.argv[2])))
