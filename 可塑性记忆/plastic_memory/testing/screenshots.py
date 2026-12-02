"""Isolated UI screenshot generation."""

from pathlib import Path
import json
import sys

from plastic_memory import paths
from plastic_memory.app import Shell
from plastic_memory.constants import NARRATOR
from plastic_memory.core.stage import default_dlg_spec
from plastic_memory.qt import QApplication, QPointF
from plastic_memory.testing.helpers import _build_demo_model, _make_demo_assets, _wait
from plastic_memory.ui.ai_dialogs import AiStoryDialog
from plastic_memory.ui.assets import AssetPreviewDialog, ImportDialog
from plastic_memory.ui.editor import StageHubDialog
from plastic_memory.ui.library import LibraryDialog
from plastic_memory.ui.stage_dialogs import DlgEditDialog
from plastic_memory.ui.stage_editor import StageEditor
from plastic_memory.ui.story_dialogs import ChoiceEditDialog, TextEditorDialog
from plastic_memory.ui.theme import QSS, _apply_dark_palette
from plastic_memory.testing.fixtures import isolated_data


def _run_screenshots(out_dir: Path, native=False):
    out_dir.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication(sys.argv)
    _apply_dark_palette(app)
    app.setStyleSheet(QSS)
    shell = Shell()
    shell.resize(1120, 720)
    shell.show()
    if native:
        _wait(app, 900)
    app.processEvents()
    shell.menu.grab().save(str(out_dir / "01_menu.png"))

    # 仅在临时数据目录构造示例工程，截图结束后清理。
    demo_root = paths.data_root() / "projects" / "星之回忆"
    demo_fn = demo_root / "project.json"
    _make_demo_assets(demo_root)
    demo = _build_demo_model()
    demo_fn.write_text(json.dumps(demo.to_dict(), ensure_ascii=False, indent=2), "utf-8")

    # 编辑器
    shell.open_editor(str(demo_fn))
    app.processEvents()
    nid_e1 = next(nid for nid, n in shell.editor.model.nodes.items() if n["type"] == "事件")
    if native:
        _wait(app, 700)
    shell.editor.view.centerOn(QPointF(760, 60))
    app.processEvents()
    shell.editor.grab().save(str(out_dir / "02_editor.png"))

    # 连线吸附演示：拖线靠近目标（未松手）——磁吸环 + 实线
    sc_d = shell.editor.scene
    n1 = shell.editor.model.add_node("事件", 1050, 560)
    n2 = shell.editor.model.add_node("结局", 1450, 560)
    sc_d._sync_all()
    sc_d.begin_edge_drag(sc_d.node_items[n1].anchors["right"])
    c2 = sc_d.node_items[n2].pos()
    sc_d.update_temp_edge(QPointF(c2.x() + 120, c2.y() + 80))
    app.processEvents()
    shell.editor.view.centerOn(QPointF(1250, 560))
    app.processEvents()
    shell.editor.grab().save(str(out_dir / "02c_snap.png"))
    sc_d.end_edge_drag(QPointF(c2.x() + 120, c2.y() + 80))
    shell.editor.model.remove_node(n1)
    shell.editor.model.remove_node(n2)
    sc_d._sync_all()
    shell.editor.view.centerOn(QPointF(760, 60))
    app.processEvents()

    # 导入素材（7 子界面；截图停在人物图页：缩略图 + AI 抠图选项行都在）
    imp = ImportDialog(shell.editor, shell.editor.assets)
    imp.show()
    app.processEvents()
    imp._cats.setCurrentRow(5)          # 人物图
    app.processEvents()
    imp.grab().save(str(out_dir / "03_import.png"))
    imp.reject()

    # 文本编辑器（回车不关窗验证视觉）
    ted = TextEditorDialog(shell.editor, shell.editor, nid_e1)
    ted.show()
    app.processEvents()
    ted._combo.setCurrentIndex(1)
    ted._input.setText("「你还在吗？」")
    app.processEvents()
    ted.grab().save(str(out_dir / "03b_text_editor.png"))
    ted.reject()

    # 演出总览
    hub = StageHubDialog(shell.editor, shell.editor, nid_e1)
    hub.show()
    app.processEvents()
    hub.grab().save(str(out_dir / "03c_stage_hub.png"))
    hub.reject()

    # 演出编辑器（事件 E01 第 1 段）——放大窗口状态，旋转演示
    stg = StageEditor(shell.editor, shell.editor, {"kind": "seg", "nid": nid_e1, "index": 0})
    stg.resize(1500, 950)                 # 展示窗口可放大
    stg.show()
    app.processEvents()
    if stg._items:
        stg.select_image(stg._items[0])
        stg._rotate_by(0, 12)             # 旋转 12°，展示旋转功能
    app.processEvents()
    stg.grab().save(str(out_dir / "04_stage.png"))
    # 滚轮缩放演示（2.5×，看清坐标网格）
    stg.view.set_zoom(2.5)
    app.processEvents()
    stg.grab().save(str(out_dir / "04d_zoom.png"))
    stg._fit_view()
    app.processEvents()
    # 素材窗口（独立小窗）+ 大图预览
    stg._toggle_shelf(stg._shelf_char)
    app.processEvents()
    stg._shelf_char.grab().save(str(out_dir / "04b_shelf.png"))
    pv = AssetPreviewDialog(stg, "char", "小樱.png", stg.assets)
    pv.show()
    app.processEvents()
    pv.grab().save(str(out_dir / "04c_preview.png"))
    pv.reject()
    stg.reject()

    # 选项编辑对话框
    nid_o1 = next(nid for nid, n in shell.editor.model.nodes.items()
                  if n["type"] == "选项")
    cdlg = ChoiceEditDialog(shell.editor, shell.editor.model, nid_o1)
    cdlg.show()
    app.processEvents()
    cdlg._q.setPlainText("要跟上去吗？")
    cdlg._btn.setText("悄悄跟上去")
    app.processEvents()
    cdlg.grab().save(str(out_dir / "03d_choice_edit.png"))
    cdlg.reject()

    # 创造回忆入口：工程选择器（make 模式）
    lib = LibraryDialog(shell, paths.data_root() / "projects",
                        lambda p: None, lambda p: None, mode="make")
    lib.show()
    app.processEvents()
    lib.grab().save(str(out_dir / "02b_make_picker.png"))
    lib.reject()

    # 对话框编辑器（段落级自定义对话框）
    seg_shot = {"char": NARRATOR, "text": "截图用段落"}
    de = DlgEditDialog(shell.editor, shell.editor, seg_shot)
    de.show()
    app.processEvents()
    i_bounce = [i for i in range(de._cb_appear.count())
                if de._cb_appear.itemData(i) == "bounce"][0]
    de._cb_appear.setCurrentIndex(i_bounce)
    de._cb_dis.setCurrentIndex(2)
    app.processEvents()
    de.grab().save(str(out_dir / "03e_dlg_editor.png"))
    de.close()
    app.processEvents()

    # AI 剧情助手（静态界面；预填示例文本展示三步工作流）
    ai = AiStoryDialog(shell.editor, shell.editor)
    ai.show()
    app.processEvents()
    ai._input.setPlainText(
        "深夜的便利店，打工少女小樱总在打烊后遇见一位只买一罐热咖啡的神秘客人。\n"
        "某天雨夜，客人留下的伞里夹着一张写着「谢谢你」的旧车票……")
    app.processEvents()
    ai.grab().save(str(out_dir / "03f_ai_story.png"))
    ai.reject()
    app.processEvents()

    # 游玩：开幕开始界面 → 文本+演出 → 选项
    shell.open_player(str(demo_fn))
    app.processEvents()
    _wait(app, 400)
    shell.player.grab().save(str(out_dir / "05_player_opening.png"))
    shell.player._start_game()
    _wait(app, 1400)
    # 本段用自定义对话框（回弹落下 + 保留叠放），演示段落级对话框演出
    pseg = shell.player.model.nodes[
        next(nid for nid, n in shell.player.model.nodes.items()
             if n["type"] == "事件")]["segments"][0]
    pseg["dlg"] = dict(default_dlg_spec(), use=True, asset=None,
                       appear="bounce", disappear="keep",
                       x=140, y=560, w=1320, h=230,
                       fill="#101820", border="#E0C46C", text_color="#F0EDE6")
    shell.player._goto(shell.player._node)
    app.processEvents()
    _wait(app, 900)
    shell.player.grab().save(str(out_dir / "06_player_text.png"))
    pseg.pop("dlg", None)
    shell.player._goto(shell.player._node)
    app.processEvents()
    shell.player._typer.finish()
    shell.player._advance()          # 第 2 段
    _wait(app, 900)
    shell.player._typer.finish()
    shell.player._advance()          # → 选项界面
    _wait(app, 300)
    shell.player.grab().save(str(out_dir / "07_player_choices.png"))

    # 全屏游玩：切全屏→画面立即铺满（无“系统边框”感），再切回
    shell.showFullScreen()
    app.processEvents()
    _wait(app, 200)
    shell.player.grab().save(str(out_dir / "08_player_fullscreen.png"))
    shell.showNormal()
    app.processEvents()
    shell.resize(1120, 720)
    app.processEvents()
    print(f"screenshots -> {out_dir}")
    return 0


def run_screenshots(out_dir, native=False):
    """Render screenshots without changing real projects or settings."""
    with isolated_data():
        return _run_screenshots(Path(out_dir), native=native)
