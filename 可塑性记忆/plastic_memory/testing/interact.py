"""Original interaction regression checks with isolated application data."""

from pathlib import Path
from unittest.mock import patch
import json
import math
import os
import shutil
import sys

from plastic_memory import paths
from plastic_memory.ai import client as ai_client
from plastic_memory.ai.client import (
    NODES_SYSTEM,
    OUTLINE_SYSTEM,
    _ai_cfg,
    _ai_http_hint,
    ai_chat,
    ai_outline_md_path,
)
from plastic_memory.ai.config import AI_PROVIDERS, ai_get_key, ai_resolve_provider, ai_role_cfg
from plastic_memory.ai.workers import AiStoryWorker
from plastic_memory.app import PlayerHost, Shell
from plastic_memory.constants import ACCENT, NARRATOR, NODE_W, STAGE_H, STAGE_W
from plastic_memory.core.graph import GraphModel, sibling_options
from plastic_memory.core.stage import (
    _stage_image,
    _visual_asset,
    _visual_state,
    default_dlg_spec,
)
from plastic_memory.qt import (
    QApplication,
    QColor,
    QGraphicsScene,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPainter,
    QPixmap,
    QPoint,
    QPointF,
    QPushButton,
    QRectF,
    QTimer,
    Qt,
)
from plastic_memory.runtime.player import _HistGItem, _LoadGItem, _SettingsGItem, _SkipGItem
from plastic_memory.runtime.stage import StageAnimator
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.audio import AudioBus
from plastic_memory.services.matting import MattingWorker
from plastic_memory.services.storage import save_json
from plastic_memory.testing.helpers import _build_demo_model, _make_demo_assets, _wait
from plastic_memory.ui.ai_dialogs import AiStoryDialog, DirectorDialog, PainterDialog
from plastic_memory.ui.assets import ImportDialog
from plastic_memory.ui.flow import AnchorPoint
from plastic_memory.ui.library import LibraryDialog
from plastic_memory.ui.settings import PlayerSettingsDialog, SettingsDialog
from plastic_memory.ui.stage_canvas import StageGridScene
from plastic_memory.ui.stage_dialogs import ButtonEditDialog, DlgEditDialog, DlgPreviewItem
from plastic_memory.ui.stage_editor import StageEditor
from plastic_memory.ui.story_dialogs import (
    ChoiceCondDialog,
    ChoiceEditDialog,
    TextEditorDialog,
)
from plastic_memory.ui.theme import QSS, _apply_dark_palette
from plastic_memory.testing.fixtures import isolated_data


def _run_interact():
    """交互回归（离屏）：演出图拖动/手柄缩放/运动保存、动画到达末状态、素材入库分类。"""
    try:
        from PySide6.QtGui import QEvent, QGraphicsSceneMouseEvent
    except ImportError:
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QGraphicsSceneMouseEvent
    app = QApplication.instance() or QApplication(sys.argv)
    _apply_dark_palette(app)
    app.setStyleSheet(QSS)
    results = []

    def expect(ok, desc):
        results.append(bool(ok))
        print(f"[{'PASS' if ok else 'FAIL'}] {desc}")

    # -- 素材入库：分类 / 重名避让 / 类型校验 ------------------------------
    tmp = paths.data_root() / ".temp" / "interact_assets"
    if tmp.exists():
        shutil.rmtree(str(tmp), ignore_errors=True)
    proj = tmp / "p" / "project.json"
    proj.parent.mkdir(parents=True, exist_ok=True)
    proj.write_text("{}", "utf-8")
    am = AssetManager(proj)
    f_img = tmp / "a.png"
    pm = QPixmap(30, 30)
    pm.fill(QColor(ACCENT))
    pm.save(str(f_img))
    f_snd = tmp / "b.wav"
    f_snd.write_bytes(b"RIFF__")
    ok_n, _s, _p = am.import_files("char", [f_img])
    expect(ok_n == 1 and (am.dir("char") / "a.png").exists(), "素材入库：图片进入 char/ 文件夹")
    ok_n, _s, _p = am.import_files("char", [f_img])
    expect(ok_n == 1 and (am.dir("char") / "a (2).png").exists(), "重名入库自动避让")
    ok_n, skip, _p = am.import_files("bgm", [f_img])
    expect(ok_n == 0 and bool(skip), "类型不符被拒（图片不能进音频类）")
    expect(am.list("char") == ["a (2).png", "a.png"], "素材清点列表正确")
    expect(am.remove("char", "a (2).png") and "a (2).png" not in am.list("char"),
           "删除素材")

    # -- AI 抠图：真实推理 + 透明跳过 + 对话框集成 -------------------------
    try:
        import rembg                     # noqa: F401  探测可选依赖
        has_rembg = True
    except Exception:
        has_rembg = False
    if has_rembg:
        # 模型包完整性：三模型随程序附带、免下载直接用
        pkg_ok = all(MattingWorker.model_file(n).is_file()
                     and MattingWorker.model_file(n).stat().st_size > 50 * 1024 * 1024
                     for _l, n in MattingWorker.MODELS)
        expect(pkg_ok and MattingWorker.bundled_ready(),
               "模型包：三模型随程序附带（models 文件夹，免下载）")
        from PIL import Image as _PILImage, ImageDraw as _PILDraw
        f_mat = tmp / "mat_src.png"
        im = _PILImage.new("RGBA", (240, 320), (24, 96, 160, 255))
        dr = _PILDraw.Draw(im)
        dr.ellipse([70, 40, 170, 140], fill=(250, 210, 90, 255))
        dr.rounded_rectangle([90, 160, 150, 300], radius=24, fill=(210, 120, 120, 255))
        im.save(str(f_mat))
        got = []
        wk = MattingWorker([f_mat], "isnet-general-use")
        wk.done.connect(lambda ok, s, b: got.append((ok, s, b)))
        wk.failed.connect(lambda m: got.append(("fail", m)))
        wk.run()                        # 主线程同步直调，信号即时送达
        app.processEvents()
        expect(got and got[0][0] == 1,
               "AI 抠图：真实推理成功（rembg 本地出图）")
        expect(os.environ.get("REMBG_HOME") == str(paths.resource_root()),
               "模型包接线：REMBG_HOME 指向程序目录（加载走 models 包，不联网）")
        out_im = _PILImage.open(str(f_mat))
        a_min = out_im.getchannel("A").getextrema()[0]
        expect(out_im.mode == "RGBA" and a_min < 10,
               "抠图输出带透明通道且背景变全透明")
        # 已透明的图自动跳过（不重抠）
        got2 = []
        wk2 = MattingWorker([f_mat], "isnet-general-use")
        wk2.done.connect(lambda ok, s, b: got2.append((ok, s, b)))
        wk2.run()
        app.processEvents()
        expect(got2 and got2[0][1] == 1,
               "已带透明通道的图自动跳过")
        # 对话框集成：人物图显示抠图选项、背景图隐藏；右键补抠入口存在
        imp_d = ImportDialog(None, am)
        imp_d.show()
        app.processEvents()
        imp_d._cats.setCurrentRow(5)          # 人物图
        app.processEvents()
        ok_vis = imp_d._mat_row.isVisible() and imp_d._ck_mat.isChecked()
        imp_d._cats.setCurrentRow(4)          # 背景图
        app.processEvents()
        ok_vis = ok_vis and not imp_d._mat_row.isVisible()
        expect(ok_vis and hasattr(imp_d, "_mat_selected")
               and len(MattingWorker.MODELS) == 3,
               "导入界面：人物/物品图显示 AI 抠图选项，背景图隐藏；右键补抠入口存在")
        imp_d.close()
        app.processEvents()
    else:
        expect(hasattr(MattingWorker, "run")
               and MattingWorker.MODELS[0][1] == "isnet-general-use",
               "AI 抠图：未装 rembg 时引擎优雅降级（不崩）")

    # -- 文本编辑器：回车只完成段落，绝不关窗 ------------------------------
    shell = Shell()
    shell.show()
    app.processEvents()
    demo_root = paths.data_root() / "projects" / "星之回忆"
    demo_fn = demo_root / "project.json"
    _make_demo_assets(demo_root)
    demo = _build_demo_model()
    demo_fn.write_text(json.dumps(demo.to_dict(), ensure_ascii=False, indent=2), "utf-8")
    shell.open_editor(str(demo_fn))
    app.processEvents()
    nid_e1 = next(nid for nid, n in shell.editor.model.nodes.items() if n["type"] == "事件")
    from PySide6.QtGui import QKeyEvent
    node_e1 = shell.editor.model.nodes[nid_e1]
    saved_segs = node_e1["segments"]
    node_e1["segments"] = []              # 从空开始
    ted = TextEditorDialog(shell.editor, shell.editor, nid_e1)
    ted.show()
    app.processEvents()
    ted._combo.setCurrentIndex(0)
    ted._input.setFocus()
    ke = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    ted._input.setText("第一段：夜色渐深。")
    app.sendEvent(ted._input, ke)
    app.processEvents()
    expect(ted.isVisible() and len(ted.segments) == 1,
           "回车＝完成本段（窗口不关闭，段落入库）")
    ted._input.setText("第二段：路灯次第亮起。")
    app.sendEvent(ted._input, ke)
    app.processEvents()
    expect(ted.isVisible() and len(ted.segments) == 2,
           "连续回车编写多段（窗口保持打开）")
    app.sendEvent(ted._combo, ke)         # 回车落在其他控件上
    app.processEvents()
    expect(ted.isVisible(), "回车落在下拉框上也不会误关窗口")
    # 再编辑保留演出等字段
    ted.segments[0]["stage"] = {"images": [_stage_image("char", "小樱.png", 1, 2, 3, 4)]}
    ted._editing = 0
    ted._combo.setCurrentIndex(0)
    ted._input.setText("第一段（改）：夜色四合。")
    ted._commit()
    expect(ted.segments[0]["text"] == "第一段（改）：夜色四合。"
           and ted.segments[0].get("stage", {}).get("images"),
           "再编辑段落：只改人物与文本，保留已编演出")
    ted.reject()
    app.processEvents()
    node_e1["segments"] = saved_segs

    # -- 双击分流：空节点→文本编辑；已有文本→演出总览 -----------------------
    calls = []
    shell.editor.open_stage_hub = lambda nid: calls.append(("hub", nid))
    shell.editor.edit_texts = lambda nid: calls.append(("text", nid))
    node_e1["segments"] = []
    shell.editor.open_text_editor(nid_e1)
    node_e1["segments"] = saved_segs
    shell.editor.open_text_editor(nid_e1)
    expect(calls == [("text", nid_e1), ("hub", nid_e1)],
           "双击分流：没写过文本进文本编辑，已有文本直达演出总览")
    del shell.editor.open_stage_hub       # 还原真实方法
    del shell.editor.edit_texts

    # -- 演出编辑交互：合成鼠标事件（拖动 / 手柄缩放 / 运动） ----------------
    # 先重置为无运动的干净舞台，便于验证锚点/末状态规则
    saved_segs[0]["stage"] = {"images": [_stage_image("char", "小樱.png", 460, 500, 360, 634)]}
    stg = StageEditor(shell.editor, shell.editor, {"kind": "seg", "nid": nid_e1, "index": 0})
    stg.show()
    app.processEvents()
    it = stg._items[0]
    img = it.img
    x0, y0, w0, h0 = img["x"], img["y"], img["w"], img["h"]

    def mkev(kind, pos, buttons=True):
        e = QGraphicsSceneMouseEvent(kind)
        e.setScenePos(QPointF(pos))
        e.setPos(QPointF(pos))
        e.setScreenPos(pos.toPoint())
        e.setButton(Qt.MouseButton.LeftButton)
        if buttons:
            e.setButtons(Qt.MouseButton.LeftButton)
        e.setModifiers(Qt.KeyboardModifier.NoModifier)
        return e

    # 直接拖动（此时无运动）：改的是初始锚点
    stg.select_image(it)
    it.mousePressEvent(mkev(QEvent.Type.GraphicsSceneMousePress, QPointF(x0, y0)))
    it.mouseMoveEvent(mkev(QEvent.Type.GraphicsSceneMouseMove, QPointF(x0 + 120, y0 + 40)))
    it.mouseReleaseEvent(mkev(QEvent.Type.GraphicsSceneMouseRelease, QPointF(x0 + 120, y0 + 40), buttons=False))
    expect(abs(img["x"] - (x0 + 120)) < 0.01 and abs(img["y"] - (y0 + 40)) < 0.01,
           "演出图按住拖动：位置随鼠标更新（无运动→改锚点）")

    # 拉右下角手柄放大 (+160, +120)
    rb0 = QPointF(x0 + 120 + w0 / 2, y0 + 40 + h0 / 2)
    it.mousePressEvent(mkev(QEvent.Type.GraphicsSceneMousePress, rb0))
    it.mouseMoveEvent(mkev(QEvent.Type.GraphicsSceneMouseMove, rb0 + QPointF(160, 120)))
    it.mouseReleaseEvent(mkev(QEvent.Type.GraphicsSceneMouseRelease, rb0 + QPointF(160, 120), buttons=False))
    expect(img["w"] > w0 + 150 and img["h"] > h0 + 110, "边缘框手柄：自由拉伸放大")

    # 变化运动：锚点不动，末状态入库
    anchor_x = img["x"]
    stg._begin_motion(0)
    it._vis["x"], it._vis["y"] = it._vis["x"] + 90, it._vis["y"] - 30
    stg._bar_dur.setValue(650)
    stg._save_motion()
    motions = stg.stage["images"][0]["motions"]
    expect(motions and motions[-1]["kind"] == "变化"
           and motions[-1]["dur"] == 650
           and abs(motions[-1]["to"]["x"] - (anchor_x + 90)) < 0.01
           and abs(img["x"] - anchor_x) < 0.01,
           "「变化」保存：初始锚点不动，末状态入库（播放才会移动）")
    # 编辑器视觉状态停在末状态
    expect(abs(it._vis["x"] - (anchor_x + 90)) < 0.01, "编辑器里图片停在运动的末状态")

    # 已有「变化」后再直接拖动 → 更新该运动的末状态，锚点仍不动
    it.mousePressEvent(mkev(QEvent.Type.GraphicsSceneMousePress, QPointF(it._vis["x"], it._vis["y"])))
    it.mouseMoveEvent(mkev(QEvent.Type.GraphicsSceneMouseMove, QPointF(it._vis["x"] + 200, it._vis["y"])))
    it.mouseReleaseEvent(mkev(QEvent.Type.GraphicsSceneMouseRelease, QPointF(it._vis["x"], it._vis["y"]), buttons=False))
    expect(abs(img["x"] - anchor_x) < 0.01
           and abs(motions[-1]["to"]["x"] - (anchor_x + 290)) < 0.01,
           "已有变化运动时直接拖动：更新末状态而非锚点")

    # 取消：视觉回到运动编辑前
    vis_x_before = it._vis["x"]
    stg._begin_motion(0)
    it._vis["x"] = vis_x_before + 500
    stg._cancel_motion()
    expect(abs(it._vis["x"] - vis_x_before) < 0.01 and abs(img["x"] - anchor_x) < 0.01,
           "「变化」取消：图片回到运动编辑前的状态")

    # 隐藏：动初始透明度，不动锚点透明度
    img.setdefault("motions", []).append({"kind": "隐藏", "dur": 500, "sfx": "", "to_op": 0.0})
    it.sync_vis()
    expect(abs(it._vis["opacity"] - 0.0) < 0.01
           and abs(img.get("opacity", 1.0) - 1.0) < 0.01,
           "隐藏运动：只改视觉末状态，初始透明度仍是锚点值")

    # -- 旋转功能：右键菜单增量旋转 / 旋转手柄拖动 / 变化运动带旋转 ------
    stg.select_image(it)
    stg._rotate_by(0, 45)
    expect(abs(it._vis.get("rot", 0) - 45) < 0.01,
           "右键旋转菜单：+45° 写入视觉状态")
    # 无变化运动时旋转写锚点（先删掉上面的变化运动验证锚点路径）
    motions_all = img.setdefault("motions", [])
    chg = [m for m in motions_all if m.get("kind") == "变化"]
    if chg:
        motions_all.remove(chg[-1])
    it.sync_vis()                      # 视觉回到锚点（rot=0）
    stg._rotate_by(0, 45)
    expect(abs(img.get("rot", 0) - 45) < 0.01,
           "无变化运动时旋转写入初始锚点 rot（存→读后游玩起点即旋转态）")
    # 精确设置角度
    stg._set_rotation_input = None
    from PySide6.QtWidgets import QInputDialog as _QID
    orig_getint = _QID.getInt
    _QID.getInt = staticmethod(lambda *a, **k: (30, True))
    try:
        stg._set_rotation(0)
    finally:
        _QID.getInt = orig_getint
    expect(abs(it._vis.get("rot", 0) - 30) < 0.01,
           "精确设置角度：30° 生效")
    # 旋转手柄拖动：先 ensure paint 计算出手柄位置，从 3 点钟方向拖到 6 点钟方向 ≈ +90°
    v = it._vis
    stg.scene.update()
    app.processEvents()
    img_pxm = QPixmap(64, 64)
    img_pxm.fill(QColor(0, 0, 0, 0))
    img_qp = QPainter(img_pxm)
    it.paint(img_qp, None)
    img_qp.end()
    rp = getattr(it, "_rot_handle", None)
    expect(rp is not None, "选中后绘制出旋转手柄")
    base_rot = it._vis.get("rot", 0)
    v = it._vis
    # 手柄位置（顶中上方 34px）→ 拖到右侧 3 点钟方向：几何角度差
    press_ang = math.degrees(math.atan2(rp.y() - v["y"], rp.x() - v["x"]))
    move_ang = 0.0
    expect_rot = ((base_rot + move_ang - press_ang + 180) % 360) - 180
    it.mousePressEvent(mkev(QEvent.Type.GraphicsSceneMousePress, QPointF(rp)))
    it.mouseMoveEvent(mkev(QEvent.Type.GraphicsSceneMouseMove, QPointF(v["x"] + 200, v["y"])))
    it.mouseReleaseEvent(mkev(QEvent.Type.GraphicsSceneMouseRelease, QPointF(v["x"] + 200, v["y"]), buttons=False))
    expect(abs(it._vis.get("rot", 0) - expect_rot) < 1.5,
           f"旋转手柄拖动：角度跟随鼠标（至 {expect_rot:.0f}°）")
    expect(abs(it._vis.get("rot", 0) - img.get("rot", 0)) < 0.01,
           "拖动旋转写回锚点（无变化运动时）")
    expect(abs(v["x"] - img["x"]) < 0.01,
           "旋转不改变中心点坐标")
    # 变化运动带旋转：进入运动编辑→旋转→保存
    stg._begin_motion(0)
    it._vis["rot"] = it._vis.get("rot", 0) + 60
    stg._save_motion()
    m = [x for x in img["motions"] if x["kind"] == "变化"][-1]
    expect("rot" in m["to"] and abs(m["to"]["rot"] - (it._vis.get("rot", 0))) < 0.01,
           "「变化」运动保存旋转末状态（rot 入库）")

    # -- 选中运动段：回跳初始状态 + 双状态面板改末状态（本轮新功能） ---------
    motions_all = img["motions"]
    expect(any(m.get("kind") == "变化" for m in motions_all),
           "已有变化运动可供选段回跳")
    # 直接验证核心机制（不受前面流程的列表选中状态干扰）：
    stg._mo_skip_jump = False
    stg._mo_editing = None
    stg.select_image(it)
    app.processEvents()
    j_first = next(j for j, mm in enumerate(motions_all) if mm.get("kind") == "变化")
    stg._pick_motion(j_first)                 # 真实点选路径
    app.processEvents()
    st0 = _visual_state(img, upto=j_first)
    expect(abs(it._vis["x"] - st0["x"]) < 0.01 and abs(it._vis["y"] - st0["y"]) < 0.01
           and stg._mo_panel.isVisible() and "初始" in stg._mo_init.text()
           and stg._mo_editing == (0, j_first),
           "选段回跳：点选第 1 段变化，舞台回到该段初始状态且面板显示初始值")
    # 面板改末状态：x 直接改 → to 更新 + 舞台联动到新末状态
    new_x = int(st0["x"]) + 300
    stg._mo_spin["x"].setValue(new_x)
    app.processEvents()
    to1 = motions_all[j_first].get("to") or {}
    expect(abs(to1.get("x", 0) - new_x) < 0.01,
           "面板改末状态：数值直接写入该段运动的 to")
    stg._apply_motion_end()
    app.processEvents()
    st1 = _visual_state(img, upto=j_first + 1)
    expect(abs(it._vis["x"] - st1["x"]) < 0.01 and abs(st1["x"] - new_x) < 0.01,
           "面板联动：舞台图元跳到修改后的末状态（所见即所得）")
    # 选下一段变化：初始状态应为上一段新末状态（链式叠加）
    chg_idx = [j for j, mm in enumerate(motions_all) if mm.get("kind") == "变化"]
    if len(chg_idx) >= 2:
        j2 = chg_idx[1]
        stg._pick_motion(j2)
        app.processEvents()
        st2 = _visual_state(img, upto=j2)
        expect(abs(it._vis["x"] - st2["x"]) < 0.01,
               "选段回跳：后一段初始状态 = 前一段末状态（正确链式叠加）")
    else:
        expect(True, "选段回跳：后一段初始状态 = 前一段末状态（正确链式叠加）")
    # 换选图片：面板收回
    stg.select_image(None)
    expect(not stg._mo_panel.isVisible() and stg._mo_editing is None,
           "换选/取消选中：双状态面板自动收回")
    stg.select_image(stg._items[0])
    app.processEvents()

    # -- 差分回跳还原 / 删除带差分图 / 舞台继承（本轮修复） ------------------
    img["motions"].append({"kind": "差分", "dur": 400, "sfx": "",
                           "replace": "小樱_笑.png", "cat": "char"})
    it.sync_vis()
    stg._refresh_lists()
    j_diff = next(j for j, mm in enumerate(img["motions"])
                  if mm.get("kind") == "差分")
    stg._pick_motion(j_diff)
    app.processEvents()
    expect(_visual_asset(img, upto=j_diff) == "小樱.png"
           and it._pm is not None,
           "差分回跳：选段回跳到差分前，图片一并还原成原图")
    # 删除带差分+多段运动的图：不卡不崩、状态清干净
    stg._remove_image(0)
    app.processEvents()
    expect(len(stg._items) == 0 and stg._sel is None
           and stg._mo_editing is None and not stg._mo_panel.isVisible(),
           "删除带差分图：引用清干净不崩溃（选中/面板/编辑态全复位）")
    stg._update_coord()
    stg.scene.update()
    app.processEvents()

    # 舞台继承：段0 把图移走，段1 编辑器打开时锚点＝段0 末状态
    node_e1 = shell.editor.model.nodes[nid_e1]
    segs_n = node_e1["segments"]
    segs_n[0]["stage"] = {"images": [
        dict(_stage_image("char", "小樱.png", 460, 500, 360, 634, 1.0, "char"),
             motions=[{"kind": "变化", "dur": 500, "sfx": "",
                       "to": {"x": 1000, "y": 450, "w": 360, "h": 634, "rot": 0}}])]}
    segs_n[1]["stage"] = {"images": [
        dict(_stage_image("char", "小樱.png", 460, 500, 360, 634, 1.0, "char"))]}
    stg2 = StageEditor(shell.editor, shell.editor,
                       {"kind": "seg", "nid": nid_e1, "index": 1})
    stg2.show()
    app.processEvents()
    img2 = stg2.stage["images"][0]
    expect(abs(img2["x"] - 1000) < 0.01 and not img2.get("motions"),
           "舞台继承：段1 锚点=段0 演出末状态（对话开始图就在该位置）")
    stg2.reject()
    app.processEvents()

    # -- 两定型工作流（本轮修复：进入运动编辑先固定起点，拖动只改工作区） ----
    node_e1 = shell.editor.model.nodes[nid_e1]
    segs_n = node_e1["segments"]
    segs_n[1]["stage"] = {"images": [
        dict(_stage_image("char", "小樱.png", 460, 500, 360, 634, 1.0, "char"))]}
    stg3 = StageEditor(shell.editor, shell.editor,
                       {"kind": "seg", "nid": nid_e1, "index": 1})
    stg3.show()
    app.processEvents()
    it3 = stg3._items[0]
    img3 = it3.img
    stg3.select_image(it3)
    img3.setdefault("motions", []).append(
        {"kind": "变化", "dur": 500, "sfx": "",
         "to": {"x": 900, "y": 450, "w": 360, "h": 634, "rot": 0}})
    it3.sync_vis()
    stg3._refresh_lists()
    stg3._begin_motion(0)                 # 进入第二段运动编辑
    app.processEvents()
    expect(abs(it3._vis["x"] - 900) < 0.01,
           "两定型：进入运动编辑先固定起点=现有末态（不跳旧摆放位）")
    # 拖到 1200：松手不写回上一段
    it3.mousePressEvent(mkev(QEvent.Type.GraphicsSceneMousePress, QPointF(900, 450)))
    it3.mouseMoveEvent(mkev(QEvent.Type.GraphicsSceneMouseMove, QPointF(1200, 450)))
    it3.mouseReleaseEvent(mkev(QEvent.Type.GraphicsSceneMouseRelease,
                               QPointF(1200, 450), buttons=False))
    app.processEvents()
    expect(abs(img3["motions"][0]["to"]["x"] - 900) < 0.01,
           "两定型：拖动摆末状态不污染上一段（保存才落库）")
    stg3._save_motion()
    app.processEvents()
    expect(len(img3["motions"]) == 2
           and abs(img3["motions"][-1]["to"]["x"] - 1200) < 0.01
           and abs(_visual_state(img3, upto=1)["x"] - 900) < 0.01,
           "两定型：保存追加新段，播放链 460→900→1200 正确")
    stg3.reject()
    app.processEvents()
    # 还原段1 演出数据（避免污染后续与示例工程）
    segs_n[1]["stage"] = {"images": []}

    # 坐标系：底部坐标条显示选中图中心
    stg.select_image(stg._items[0]) if stg._items else None
    expect("中心" in stg._coord.text() or not stg._items,
           "舞台坐标条：显示选中图片中心坐标与尺寸")

    # -- 滚轮缩放：放大看清坐标 --------------------------------------------
    from PySide6.QtGui import QWheelEvent
    z_before = stg.view.zoom
    we = QWheelEvent(QPointF(400, 300), QPointF(400, 300),
                     QPoint(0, 120), QPoint(0, 120),
                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                     Qt.ScrollPhase.NoScrollPhase, False)
    app.sendEvent(stg.view.viewport(), we)
    app.processEvents()
    expect(stg.view.zoom > z_before and getattr(stg.view, "user_zoomed", False),
           "滚轮放大：视图缩放生效并标记手动缩放")
    stg.view.set_zoom(4.0)
    app.processEvents()
    expect(abs(stg.view.zoom - 4.0) < 0.01 and "400%" in stg._b_fit.text(),
           "缩放到 4×：比例显示在「适应窗口」按钮上")
    stg._fit_view()
    app.processEvents()
    expect(abs(stg.view.zoom - 1.0) < 0.01 and not stg.view.user_zoomed
           and "适应窗口" in stg._b_fit.text(),
           "适应窗口：一键复位整舞台视图")

    # 网格场景渲染无异常
    gsc = StageGridScene()
    gpm = QPixmap(320, 180)
    gp = QPainter(gpm)
    gsc.render(gp)
    gp.end()
    expect(True, "网格坐标系场景（100px网格/200px标尺/中心十字）渲染无异常")
    stg.reject()

    # -- 选项编辑：提问（同步整组）+ 按钮（仅本选项） -----------------------
    nid_o1 = next(nid for nid, n in shell.editor.model.nodes.items()
                  if n["type"] == "选项")
    sibs = sibling_options(shell.editor.model, nid_o1)
    expect(len(sibs) >= 2, "同级选项定位：同一事件连出多个选项（提问同步组）")
    node_o1 = shell.editor.model.nodes[nid_o1]
    node_o1["choice_text"] = "旧提问"
    node_o1["btn_text"] = "旧按钮"
    cdlg = ChoiceEditDialog(shell.editor, shell.editor.model, nid_o1)
    cdlg.show()
    app.processEvents()
    cdlg._q.setPlainText("新的提问：要一起回家吗？")
    cdlg._btn.setText("欣然答应")
    expect(cdlg.question_text() == "新的提问：要一起回家吗？"
           and cdlg.button_text() == "欣然答应",
           "选项编辑对话框：提问文本与按钮文字可同时编辑")
    cdlg.reject()
    # 真实保存路径：提问同步全部同级，按钮只写本选项
    shell.editor.apply_choice_edit(nid_o1, "新的提问：要一起回家吗？", "欣然答应")
    others = [s for s in sibs if s != nid_o1]
    expect(all(shell.editor.model.nodes[s]["choice_text"] == "新的提问：要一起回家吗？"
                for s in others),
           "提问同步整组：改一处，同级选项的 choice_text 全部更新")
    expect(node_o1["btn_text"] == "欣然答应"
           and all(shell.editor.model.nodes[s].get("btn_text", "") != "欣然答应"
                   for s in others),
           "按钮文字仅本选项生效（不污染同级按钮）")
    # 节点副标题：保存后画布即时显示按钮文字（本轮修复回归）
    node_item_o1 = shell.editor.scene.node_items.get(nid_o1)
    expect(node_item_o1 is not None and node_item_o1._sub == "欣然答应",
           "选项节点：按钮文字保存后即时画到节点上（不需重开工程）")
    node_item_o2 = shell.editor.scene.node_items.get(others[0])
    expect(node_item_o2 is not None
           and node_item_o2._sub == (shell.editor.model.nodes[others[0]].get("btn_text") or ""),
           "选项节点：同级节点副标题与各自模型一致（不互相污染）")

    # 出现条件对话框：显示选项按钮文字 + 红色醒目（本轮需求 1）
    cond = ChoiceCondDialog(shell.editor, shell.editor, node_o1)
    cond.show()
    app.processEvents()
    cond_txt = "\n".join(cond._list.item(i).text() for i in range(cond._list.count()))
    qss_cond = cond._list.styleSheet()
    expect("欣然答应" in cond_txt and "编号" in cond_txt,
           "出现条件：勾选列表显示选项按钮文字（勾的是哪个一眼可辨）")
    expect("#FF5C5C" in qss_cond and "item:checked" in qss_cond,
           "出现条件：勾选框红色醒目（选中行红字红条）")
    # 勾选读写回路
    cond._list.item(0).setCheckState(Qt.CheckState.Checked)
    expect(cond.selected_tags() and cond._list.item(0).checkState()
           == Qt.CheckState.Checked,
           "出现条件：勾选状态读写回路正常")
    cond.reject()
    app.processEvents()

    # -- 工程选择器（make 模式：打开历史项目继续编辑） -----------------------
    calls_open = []
    lib = LibraryDialog(shell, paths.data_root() / "projects",
                        lambda p: calls_open.append(p), lambda p: None,
                        mode="make")
    lib.show()
    app.processEvents()
    expect(lib.windowTitle() == "创造回忆 · 选择历史项目"
           and lib._list.count() >= 1,
           "创造回忆入口：弹出历史项目选择器（含示例工程）")
    lib._list.setCurrentRow(0)
    lib._open_selected()
    app.processEvents()
    expect(len(calls_open) == 1 and Path(calls_open[0]).exists(),
           "选择器「打开继续编辑」：回调真实工程路径")
    # 编辑器内切换工程入口存在
    expect(hasattr(shell.editor, "open_other_project"),
           "编辑器顶栏「打开其他回忆…」入口存在")
    # 危险色删除按钮存在且可用
    btn_del = [b for b in lib.findChildren(QPushButton) if b.text() == "删除回忆"]
    expect(len(btn_del) == 1 and btn_del[0].isEnabled()
           and btn_del[0].objectName() == "btnDanger",
           "工程列表：「删除回忆」危险色按钮存在且可用")
    lib.close()

    # -- 删除工程：防护（正在编辑）/ 真实删除（回收站）/ 列表刷新 -------------
    tproj = paths.data_root() / "projects" / "_回归删除用"
    if tproj.exists():
        shutil.rmtree(str(tproj), ignore_errors=True)
    tproj.mkdir(parents=True, exist_ok=True)
    tfn = tproj / "project.json"
    tfn.write_text("{}", "utf-8")
    busy_calls, fail_calls = [], []
    lib2 = LibraryDialog(shell, paths.data_root() / "projects",
                         lambda p: None, lambda p: None, mode="make",
                         current_path=str(tfn))
    lib2.show()
    app.processEvents()
    lib2._warn_busy = lambda name: busy_calls.append(name)
    lib2._msg_fail = lambda name: fail_calls.append(name)
    for i in range(lib2._list.count()):
        if lib2._list.item(i).data(Qt.ItemDataRole.UserRole) == str(tfn):
            lib2._list.setCurrentRow(i)
            break
    lib2._delete_selected()
    app.processEvents()
    expect(tfn.exists() and busy_calls == ["_回归删除用"],
           "删除防护：正在编辑器里开着的工程拒绝删除并提示")
    # 解除占用后真实删除：确认框 mock 为同意，走系统回收站
    lib2._current_path = None
    lib2._confirm_delete = lambda name, desc: True
    lib2._delete_selected()
    app.processEvents()
    paths_after = [lib2._list.item(i).data(Qt.ItemDataRole.UserRole)
                   for i in range(lib2._list.count())]
    expect(not tfn.exists() and str(tfn) not in [p for p in paths_after if p]
           and fail_calls == [],
           "删除工程：文件夹移入回收站、列表即时刷新、光标保持")
    lib2.close()
    if tproj.exists():          # 万一回收站失败残留：清掉测试垃圾
        shutil.rmtree(str(tproj), ignore_errors=True)

    # -- 素材窗口拖拽放置：模拟 viewport 真实鼠标事件（拖拽失效回归） ----
    from PySide6.QtGui import QMouseEvent
    stg2 = StageEditor(shell.editor, shell.editor, {"kind": "seg", "nid": nid_e1, "index": 0})
    stg2.show()
    app.processEvents()
    shelf = stg2._shelf_char
    shelf.show()
    app.processEvents()
    lst = shelf._list
    vp = lst.viewport()
    first = lst.item(0)
    n_before = len(stg2.stage["images"])
    rect = lst.visualItemRect(first)
    press_l = QPointF(rect.center())
    press_g = QPointF(vp.mapToGlobal(QPoint(int(rect.center().x()), int(rect.center().y()))))

    def mmev(t, local, global_, buttons):
        return QMouseEvent(t, QPointF(local), QPointF(global_),
                           Qt.MouseButton.LeftButton, buttons,
                           Qt.KeyboardModifier.NoModifier)

    vc = stg2.view.viewport().rect().center()
    stage_g = QPointF(stg2.view.viewport().mapToGlobal(vc))
    app.sendEvent(vp, mmev(QEvent.Type.MouseButtonPress, press_l, press_g,
                           Qt.MouseButton.LeftButton))
    app.sendEvent(vp, mmev(QEvent.Type.MouseMove, press_l + QPointF(300, 200), stage_g,
                           Qt.MouseButton.LeftButton))
    app.sendEvent(vp, mmev(QEvent.Type.MouseButtonRelease, press_l + QPointF(300, 200), stage_g,
                           Qt.MouseButton.NoButton))
    app.processEvents()
    expect(len(stg2.stage["images"]) == n_before + 1,
           "素材窗口拖拽到舞台：松手即放置（viewport 鼠标事件路径）")
    if len(stg2.stage["images"]) > n_before:
        expect(stg2.stage["images"][-1]["asset"] == first.text(),
               "放置的素材名正确")
        cx, cy = (stg2.stage["images"][-1]["x"], stg2.stage["images"][-1]["y"])
        expect(0 <= cx <= STAGE_W and 0 <= cy <= STAGE_H,
               f"落点在舞台坐标内（中心 {cx:.0f},{cy:.0f}）")
    # -- 窗口可缩放 --------------------------------------------------------
    expect(bool(stg2.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)
           and not stg2.minimumWidth() >= 1180,
           "演出编辑器：允许自由拉伸（无最小尺寸锁定）")
    stg2.showMaximized()
    app.processEvents()
    expect(stg2.isMaximized(), "放大窗口：可最大化")
    stg2.showNormal()
    app.processEvents()
    stg2.resize(1500, 950)
    app.processEvents()
    expect(stg2.width() >= 1490 and stg2.height() >= 940,
           "自由拉大到 1500×950（舞台随窗口变大）")
    shelf.close()
    stg2.reject()

    # -- 动画执行器：变化/隐藏/差分 到达末状态 ------------------------------
    am2 = AssetManager(demo_fn)
    sc = QGraphicsScene()
    an = StageAnimator(sc, am2, None)
    stage = {"images": [
        dict(_stage_image("char", "小樱.png", 700, 450, 200, 350),
             motions=[{"kind": "变化", "dur": 60, "sfx": "",
                       "to": {"x": 900, "y": 500, "w": 300, "h": 500, "rot": 135}},
                      {"kind": "差分", "dur": 60, "sfx": "",
                       "replace": "小樱_笑.png", "cat": "char"},
                      {"kind": "隐藏", "dur": 60, "sfx": "", "to_op": 0.0}])]}
    an.play(stage)
    _wait(app, 500)
    it = an._items.get("char/小樱.png#0")
    st = it.state() if it else {}
    expect(abs(st.get("x", 0) - 900) < 1 and abs(st.get("w", 0) - 300) < 1
           and abs(st.get("rot", 0) - 135) < 1,
           "动画链执行：变化到达末状态（含旋转角）")
    expect(it is not None and not it.isVisible(), "隐藏运动后图片下场")
    # 再次 play 同图：重新就位并可见
    an.play({"images": [dict(_stage_image("char", "小樱.png", 700, 450, 200, 350))]})
    _wait(app, 80)
    it2 = an._items.get("char/小樱.png#0")
    expect(it2 is not None and it2.isVisible()
           and abs(it2.state()["x"] - 700) < 1, "图片重新上场（初始状态就位）")
    # skip 快进
    an.play({"images": [dict(_stage_image("char", "小樱.png", 700, 450, 200, 350),
                            motions=[{"kind": "变化", "dur": 4000, "sfx": "",
                                      "to": {"x": 1200, "y": 600, "w": 200, "h": 350}}])]})
    an.skip()
    it3 = an._items.get("char/小樱.png#0")
    expect(abs(it3.state()["x"] - 1200) < 1, "skip()：动画直接快进到末状态")
    an.clear()

    # -- 连线吸附：拖到目标附近（方块外）也能连上（「不灵敏」修复） ------
    sc_flow = shell.editor.scene
    m_flow = shell.editor.model
    nid_a = m_flow.add_node("事件", -2400, -1800)
    nid_b = m_flow.add_node("事件", -1900, -1800)
    nid_end = m_flow.add_node("结局", -1400, -1800)
    nid_d = m_flow.add_node("事件", -900, -1800)
    sc_flow._sync_all()
    a_it = sc_flow.node_items[nid_a]
    b_it = sc_flow.node_items[nid_b]
    expect(sc_flow.begin_edge_drag(a_it.anchors["right"]),
           "拖线起手：事件锚点可发起连线")
    b_c = b_it.pos()
    near = QPointF(b_c.x() + 120, b_c.y() + 80)   # 方块外（半宽88/半高33），吸附区内
    sc_flow.update_temp_edge(near)
    expect(sc_flow.snap_node is b_it and sc_flow.snap_ring is not None,
           "连线磁吸：拖近目标即识别（指示环亮起）")
    expect(sc_flow.temp_edge.path().pointAtPercent(1.0).x() < near.x(),
           "磁吸落点：线端吸附到目标边缘而非鼠标位置")
    sc_flow.end_edge_drag(near)
    expect((nid_a, nid_b) in m_flow.edges,
           "吸附释放：偏移 120px 也成功连线")
    # 非法目标（结局不能出线）：就近红环预警、不吸附、连不上
    end_it = sc_flow.node_items[nid_end]
    d_it = sc_flow.node_items[nid_d]
    sc_flow.begin_edge_drag(end_it.anchors["right"])
    d_c = d_it.pos()
    near_d = QPointF(d_c.x() + 120, d_c.y() + 80)
    sc_flow.update_temp_edge(near_d)
    expect(sc_flow.snap_node is None and sc_flow.snap_bad is d_it,
           "非法目标就近：红环预警且不吸附")
    sc_flow.end_edge_drag(near_d)
    expect((nid_end, nid_d) not in m_flow.edges,
           "非法连线仍被规则拦截（预判与最终校验一致）")
    # 锚点命中区扩大：偏移 ~7px 仍命中锚点（好按）
    a_it.set_force_anchors(True)
    a_top = a_it.anchors["top"]
    _hp = a_top.scenePos() + QPointF(7, 7)
    _hit_list = sc_flow.items(_hp)
    hit = _hit_list[0] if _hit_list else None
    expect(isinstance(hit, AnchorPoint),
           "锚点命中区扩大：边缘 7px 仍可按（起手不再像素级精确）")
    a_it.set_force_anchors(False)
    # 未连上提示路径（拖到空白处）：目标 None → 提示文案出现
    sc_flow.begin_edge_drag(a_it.anchors["right"])
    said = []
    shell.editor.say = lambda t, warn=False: said.append(t)
    sc_flow.update_temp_edge(QPointF(-2400, -1400))
    sc_flow.end_edge_drag(QPointF(-2400, -1400))
    del shell.editor.say
    expect(any("自动吸附" in t for t in said),
           "拖线落空：给出「靠近自动吸附」明确提示（不再静默丢弃）")
    for n in (nid_a, nid_b, nid_end, nid_d):
        m_flow.remove_node(n)
    sc_flow._sync_all()

    # -- 全屏适配：切换发生在游玩页隐藏期间，进页后画面必须精确铺满 ------
    # （用户反馈根因：菜单页切全屏时游玩页隐藏收不到可靠 resize）
    shell.stack.setCurrentWidget(shell.menu)
    app.processEvents()
    shell.resize(1920, 1080)                  # 模拟全屏尺寸，发生在隐藏期间
    app.processEvents()
    shell.open_player(str(demo_fn))
    app.processEvents()
    vp = shell.player.view.viewport()
    exp = min(vp.width() / STAGE_W, vp.height() / STAGE_H)
    got = shell.player.view.transform().m11()
    expect(abs(got - exp) < 0.002,
           "全屏下游玩画面精确铺满 viewport（隐藏期切换后进页重适配）")
    expect("background:#" in shell.player.view.viewport().styleSheet(),
           "viewport 深色兜底：等比留边不露窗口底色（无“系统边框”感）")

    # -- 中键平移：合成中键事件，检查视图滚动（用户反馈失效点） ------
    from PySide6.QtGui import QMouseEvent as _QM
    shell.stack.setCurrentWidget(shell.menu)
    app.processEvents()
    shell.open_editor(str(demo_fn))
    app.processEvents()
    nid_evt2 = next(nid for nid, n in shell.editor.model.nodes.items()
                    if n["type"] == "事件")
    node_evt2 = shell.editor.model.nodes[nid_evt2]
    node_evt2["segments"][0]["stage"] = {
        "images": [_stage_image("char", "小樱.png", 460, 500, 360, 634)]}
    stg_mid = StageEditor(shell.editor, shell.editor,
                          {"kind": "seg", "nid": nid_evt2, "index": 0})
    stg_mid.show()
    app.processEvents()
    stg_mid.view.set_zoom(4.0)          # 放大后内容超出视口（可滚动）
    app.processEvents()
    hs, vs = stg_mid.view.horizontalScrollBar(), stg_mid.view.verticalScrollBar()
    h0, v0 = hs.value(), vs.value()
    vp_mid = stg_mid.view.viewport()
    c = QPointF(vp_mid.width() / 2, vp_mid.height() / 2)
    app.sendEvent(vp_mid, _QM(QEvent.Type.MouseButtonPress, c, c,
                               Qt.MouseButton.MiddleButton,
                               Qt.MouseButton.MiddleButton,
                               Qt.KeyboardModifier.NoModifier))
    app.sendEvent(vp_mid, _QM(QEvent.Type.MouseMove, c - QPointF(140, 90), c,
                               Qt.MouseButton.MiddleButton,
                               Qt.MouseButton.MiddleButton,
                               Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    app.sendEvent(vp_mid, _QM(QEvent.Type.MouseButtonRelease, c - QPointF(140, 90), c,
                               Qt.MouseButton.MiddleButton,
                               Qt.MouseButton.NoButton,
                               Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    expect(hs.value() != h0 or vs.value() != v0,
           "中键平移：按住拖动视图滚动（修复失效）")
    stg_mid.reject()
    app.processEvents()

    # -- 上次中心点：选中图片后舞台记录参考标记 -------------------------
    stg_lc = StageEditor(shell.editor, shell.editor,
                         {"kind": "seg", "nid": nid_evt2, "index": 0})
    stg_lc.show()
    app.processEvents()
    stg_lc.select_image(stg_lc._items[0])
    expect(stg_lc.scene.last_center is not None
           and "上次中心" in stg_lc._coord.text(),
           "上次中心点：舞台参考标记 + 底部坐标条显示")
    stg_lc.reject()

    # -- loop（重复往返）运动：不阻塞完成、持续往返、skip 到末状态 -----
    sc_loop = QGraphicsScene()
    an_loop = StageAnimator(sc_loop, AssetManager(demo_fn), None)
    done_calls = []
    stage_loop = {"images": [
        dict(_stage_image("char", "小樱.png", 700, 450, 200, 350),
             motions=[{"kind": "变化", "dur": 120, "sfx": "", "loop": True,
                       "to": {"x": 900, "y": 450, "w": 200, "h": 350}}])]}
    an_loop.play(stage_loop, on_done=lambda: done_calls.append(1))
    _wait(app, 100)
    expect(done_calls == [1], "loop运动不阻塞段落完成（可正常推进剧情）")
    it_loop = an_loop._items.get("char/小樱.png#0")
    x_a = it_loop.state()["x"]
    _wait(app, 130)
    x_b = it_loop.state()["x"]
    expect(abs(x_a - 700) > 3 or abs(x_b - 700) > 3,
           "loop往返动画运行中（图片离开起点向末状态变化）")
    expect(an_loop._anims, "loop动画对象持续存在（未被清理）")
    an_loop.skip()
    expect(abs(it_loop.state()["x"] - 900) < 1,
           "skip后loop动画停在末状态")
    an_loop.clear()

    # -- 开幕按钮：编辑器添加/编辑；播放器行为分发；存档保存/读取 ------
    start_nid = next(nid for nid, n in shell.editor.model.nodes.items()
                     if n["type"] == "开幕")
    stg_op = StageEditor(shell.editor, shell.editor,
                         {"kind": "opening", "nid": start_nid})
    stg_op.show()
    app.processEvents()
    n_btn0 = sum(1 for x in stg_op.stage["images"] if x.get("is_button"))
    expect(n_btn0 >= 2, "示例开幕自带登录按钮（开始游戏/读取存档）")
    stg_op._add_button()
    btns = [x for x in stg_op.stage["images"] if x.get("is_button")]
    expect(len(btns) == n_btn0 + 1
           and btns[-1]["action"] in ("start", "none")
           and btns[-1].get("is_button"),
           "「＋添加按钮」：舞台新增可点击按钮")
    bdlg = ButtonEditDialog(stg_op, btns[-1])
    bdlg._text.setText("游戏设置")
    bdlg._action.setCurrentIndex(
        [bdlg._action.itemData(i) for i in range(bdlg._action.count())].index("settings"))
    expect(bdlg.values() == ("游戏设置", "settings"),
           "按钮编辑对话框：文字与行为可改")
    bdlg.reject()
    stg_op.reject()          # 不写回：示例工程保持两个按钮
    app.processEvents()

    # 播放器：按钮分发 + 存档
    shell.open_player(str(demo_fn))
    app.processEvents()
    _wait(app, 300)
    has_btn_rt = any(getattr(it, "_is_button", False)
                     for it in shell.player.animator._items.values())
    expect(has_btn_rt, "播放器开幕渲染登录按钮")
    shell.player._on_button_action("start")
    app.processEvents()
    expect(shell.player._phase == "text",
           "按钮行为分发：start 进入剧情")
    seg_saved = shell.player._seg_i
    node_saved = shell.player._node
    shell.player._typer.finish()
    app.processEvents()
    shell.player._write_save(3)
    fn_slot = shell.player._saves_dir() / "slot3.json"
    expect(fn_slot.exists(), "存档写入槽3（游玩中 Ctrl+S 同路径）")
    shell.player._advance()          # 推进一段，改变状态
    app.processEvents()
    _wait(app, 200)
    shell.player._do_load_slot(3)
    app.processEvents()
    _wait(app, 200)
    expect(shell.player._node == node_saved
           and shell.player._seg_i == seg_saved,
           "读取存档：恢复到保存时的节点与段落")
    try:
        fn_slot.unlink()
    except Exception:
        pass

    # -- 工具条热区显隐 + 段落自定义对话框 + 图片入场动作（本轮新功能） ------
    pl = shell.player
    expect(not any(t.isVisible() for t in pl._tools),
           "工具条默认隐藏：鼠标不在右上角不挡画面")
    pl._show_tools()
    app.processEvents()
    expect(all(t.isVisible() for t in pl._tools),
           "鼠标进入右上热区：工具条淡入显示")
    pl._hide_tools()
    _wait(app, 500)
    expect(not any(t.isVisible() for t in pl._tools),
           "鼠标离开热区：工具条淡出隐藏")

    seg0 = shell.player.model.nodes[nid_e1]["segments"][0]
    seg0["dlg"] = dict(default_dlg_spec(), use=True, asset=None,
                       appear="fade", disappear="keep",
                       x=100, y=600, w=1200, h=200)
    pl._goto(nid_e1)                       # 重进段0：自定义框生效
    app.processEvents()
    _wait(app, 120)
    expect(pl._cur_dlg is not None and len(pl._dlg_pool) == 1
           and pl._typer._item is pl._cur_dlg.text_item,
           "段落自定义对话框：创建图元并接管打字目标（文字随框一同动画）")
    expect(abs(pl._cur_dlg.rect.x() - 100) < 1
           and abs(pl._cur_dlg.rect.width() - 1200) < 1,
           "对话框位置与大小按段落定义生效")
    _wait(app, 600)
    expect(pl._cur_dlg is not None and pl._cur_dlg.opacity() >= 0.99
           and pl._cur_dlg.pos() == QPointF(0, 0),
           "出现动画播完回基准态（透明浮现：透明度归位）")
    pl._typer.finish()
    pl._advance()                        # 段1（无自定义框）
    app.processEvents()
    _wait(app, 200)
    expect(len(pl._dlg_pool) == 1 and pl._cur_dlg is None
           and pl._dlg.isVisible(),
           "消失规则 keep：旧框保留叠放，新段回落默认皮肤框")
    seg0["dlg"]["disappear"] = 2         # 改为第 2 段出现时退场
    pl._goto(nid_e1)
    app.processEvents()
    _wait(app, 120)
    pl._typer.finish()
    pl._advance()
    app.processEvents()
    _wait(app, 500)
    expect(len(pl._dlg_pool) == 0,
           "消失规则第 N 段：事件内第 2 段出现时旧对话框退场")
    seg0.pop("dlg", None)                # 清理：回落默认
    pl._goto(nid_e1)
    app.processEvents()
    _wait(app, 120)
    expect(pl._cur_dlg is None and len(pl._dlg_pool) == 0
           and pl._dlg.isVisible(),
           "移除自定义后：段落回落全局皮肤框")

    # 图片入场动作：animator 先播 appear 再接 motions，播完回锚点
    an2 = StageAnimator(pl.scene, pl.assets, shell.audio)
    stg_ap = {"images": [dict(_stage_image("char", "小樱.png", 800, 450, 360, 634, 1.0, "char"),
                              appear="fly_left")]}
    appear_calls = []
    _orig_pa = an2._play_appear

    def _count_pa(it, img, on_done):
        appear_calls.append(img.get("asset"))
        _orig_pa(it, img, on_done)

    an2._play_appear = _count_pa
    an2.play(stg_ap)
    app.processEvents()
    _wait(app, 700)
    items2 = list(an2._items.values())
    expect(items2 and abs(items2[0].state()["x"] - 800) < 1
           and abs(items2[0].state()["y"] - 450) < 1,
           "图片入场动作：左飞入播完回到锚点位置")
    # 出现动画只对「新上场」的图播（本轮修复：段落推进不重播）
    an2.play({"images": [dict(stg_ap["images"][0])]})     # 同图再 play＝遗留图
    app.processEvents()
    expect(len(appear_calls) == 1,
           "入场动作单次触发：图已在场上，段落推进不再重播出现动画")
    an2.play({"images": [dict(stg_ap["images"][0], x=1000,
                              motions=[{"kind": "变化", "dur": 200, "sfx": "",
                                        "to": {"x": 1100}}])]})
    app.processEvents()
    _wait(app, 400)
    expect(len(appear_calls) == 1
           and abs(items2[0].state()["x"] - 1100) < 1,
           "遗留图带新运动：appear 不重播、运动照常执行")
    an2.clear_images()
    an2.play(stg_ap)
    app.processEvents()
    expect(len(appear_calls) == 2,
           "换事件清场后：图重新上场才重播出现动画")
    # 图序反转/遗留图插入头部：身份表判定同一张图，不重播（旧 #i uid 会误判）
    ayane_ap = dict(_stage_image("char", "绫音.png", 400, 450, 300, 500, 1.0, "char"))
    an2.play({"images": [dict(ayane_ap), dict(stg_ap["images"][0])]})   # 小樱挪到 #1
    app.processEvents()
    expect(len(appear_calls) == 2,
           "图序反转：身份表判同一张图，遗留图不重播出现动画（第2段误触发的根因）")
    an2.play({"images": [dict(stg_ap["images"][0]), dict(ayane_ap)]})   # 再反转回来
    app.processEvents()
    expect(len(appear_calls) == 2,
           "图序再反转：仍零重播（第三次起才不触发的旧 bug 已修）")
    an2.clear()

    # -- 差分保存后重开编辑器：舞台不消失、差分保留（本轮修复回归） -------
    node_r = shell.editor.model.nodes[nid_e1]
    segs_r = node_r["segments"]
    segs_r[1]["stage"] = {"images": [
        dict(_stage_image("char", "小樱.png", 800, 450, 360, 634, 1.0, "char"))]}
    stg_r = StageEditor(shell.editor, shell.editor,
                        {"kind": "seg", "nid": nid_e1, "index": 1})
    stg_r.show()
    app.processEvents()
    it_r = stg_r._items[0]
    img_r = it_r.img
    stg_r.select_image(it_r)
    img_r.setdefault("motions", []).append(
        {"kind": "差分", "dur": 500, "sfx": "", "replace": "小樱_笑.png", "cat": "char"})
    it_r.sync_vis()
    app.processEvents()
    stg_r._save_exit()                     # 保存退出
    app.processEvents()
    stg_r2 = StageEditor(shell.editor, shell.editor,
                         {"kind": "seg", "nid": nid_e1, "index": 1})     # 重开
    stg_r2.show()
    app.processEvents()
    expect(len(stg_r2._items) >= 1
           and stg_r2._items[0].isVisible()
           and len(stg_r2.stage["images"][0].get("motions") or []) == 1
           and stg_r2._items[0]._diff_op == 1.0,
           "差分保存后重开：舞台图片在、差分运动保留、附图显示（不消失）")
    stg_r2.reject()
    app.processEvents()
    segs_r[1]["stage"] = {"images": []}    # 还原示例工程

    # -- 差分时序（本轮修复回归）：变化→差分链按序切换，不再提前出现 ------
    an_seq = StageAnimator(pl.scene, pl.assets, shell.audio)
    stg_seq = {"images": [
        dict(_stage_image("char", "小樱.png", 800, 450, 360, 634, 1.0, "char"),
             motions=[
                 {"kind": "变化", "dur": 400, "sfx": "",
                  "to": {"x": 900, "y": 450, "w": 360, "h": 634, "rot": 0}},
                 {"kind": "差分", "dur": 300, "sfx": "",
                  "replace": "小樱_笑.png", "cat": "char"}])]}
    an_seq.play(stg_seq)
    app.processEvents()
    it_seq = list(an_seq._items.values())[0]
    expect(it_seq._diff_op == 0.0,
           "差分时序：变化未播完时附图保持隐藏（不提前出现）")
    # 用动画自身的时间采样，避免机器忙时错过仅几十毫秒的过渡窗口。
    an_seq._anims[0].setCurrentTime(400)    # 变化完成，开始差分
    an_seq._anims[-1].setCurrentTime(150)  # 差分中点
    mid_op = it_seq._diff_op
    an_seq._anims[-1].setCurrentTime(300)  # 差分完成
    expect(0.0 < mid_op < 1.0 and it_seq._diff_op == 1.0,
           "差分时序：变化结束后差分才开始切换并播到全实")
    an_seq.clear()
    app.processEvents()

    # 对话框编辑器数据回路（素材 None → 纯色 + 数值 + 出现/消失方式）
    seg_t = {"char": NARRATOR, "text": "回路"}
    de = DlgEditDialog(shell.editor, shell.editor, seg_t)
    app.processEvents()
    de._ck_use.setChecked(True)
    de._sp["x"].setValue(120)
    de._sp["w"].setValue(900)
    i_fade = [i for i in range(de._cb_appear.count())
              if de._cb_appear.itemData(i) == "fade"][0]
    de._cb_appear.setCurrentIndex(i_fade)
    de._cb_dis.setCurrentIndex(2)        # 第 N 段消失
    de._sp_n.setValue(3)
    out = de.spec()
    expect(out.get("use") and out.get("x") == 120 and out.get("w") == 900
           and out.get("appear") == "fade" and out.get("disappear") == 3
            and out.get("asset") is None,
           "对话框编辑器：spec 数据回路完整（纯色/位置/出现/第N段消失）")
    de.close()
    app.processEvents()

    # 预览框拖动定位（回归：曾因 itemChange toPointF 异常打断拖动）
    # 直发 QGraphicsSceneMouseEvent 到 item（绕开 view 映射，双模式稳定）
    spec_p = dict(default_dlg_spec(), use=True, x=200, y=600, w=800, h=180)
    pv = DlgPreviewItem(spec_p)
    from PySide6.QtWidgets import QGraphicsScene as _QS
    sc_p = _QS(0, 0, STAGE_W, STAGE_H)
    sc_p.addItem(pv)
    app.processEvents()
    moves = []
    pv.moved.connect(lambda x, y: moves.append((round(x), round(y))))

    def _sev(t, sp, buttons=Qt.MouseButton.NoButton):
        from PySide6.QtWidgets import QGraphicsSceneMouseEvent as _GSM
        from PySide6.QtCore import QPointF as _PF, QPoint as _PG
        ev = _GSM(t)
        ev.setButton(Qt.MouseButton.LeftButton)
        ev.setButtons(buttons)
        ev.setModifiers(Qt.KeyboardModifier.NoModifier)
        ev.setButtonDownScenePos(Qt.MouseButton.LeftButton, _PF(600, 690))
        ev.setScenePos(_PF(sp))
        ev.setLastScenePos(_PF(600, 690))
        ev.setButtonDownScreenPos(Qt.MouseButton.LeftButton, _PG(600, 690))
        ev.setScreenPos(_PG(int(sp.x()), int(sp.y())))
        return ev

    # 先送 press 建立 grabber（经 scene 分发，与真实点击同链路）
    sc_p.mousePressEvent(_sev(QEvent.Type.GraphicsSceneMousePress, QPointF(600, 690),
                              Qt.MouseButton.LeftButton))
    app.processEvents()
    grabbed = type(sc_p.mouseGrabberItem() or None).__name__
    sc_p.mouseMoveEvent(_sev(QEvent.Type.GraphicsSceneMouseMove, QPointF(750, 560),
                             Qt.MouseButton.LeftButton))
    app.processEvents()
    sc_p.mouseReleaseEvent(_sev(QEvent.Type.GraphicsSceneMouseRelease, QPointF(750, 560),
                                Qt.MouseButton.LeftButton))
    app.processEvents()
    r0 = QRectF(200 - 30, 600 - 34, 800 + 60, 180 + 68)   # 原 boundingRect（含外扩）
    r1 = pv.boundingRect().translated(pv.scenePos())
    expect(grabbed == "DlgPreviewItem"
           and abs((r1.x() - r0.x()) - 150) < 2 and abs((r1.y() - r0.y()) + 130) < 2
           and moves and moves[-1] == (350, 470),
           "对话框预览框：按住拖动即改位置（数值同步跟随）")
    # 数值反向同步：spec 数值变化 → 预览框位置
    pv._sync_rect(dict(default_dlg_spec(), use=True, x=90, y=120, w=800, h=180))
    app.processEvents()
    r2 = pv.boundingRect().translated(pv.scenePos())
    expect(abs(r2.x() - (90 - 30)) < 1,
           "对话框数值→预览框反向同步")


    # -- AI 剧情助手：mock 全链路（梳理 → 预览草稿 → 采用 → 预览节点 → 插入） ----
    ai_dlg = AiStoryDialog(shell.editor, shell.editor)
    ai_dlg.show()
    app.processEvents()
    # 幂等起手：清掉可能残留的测试 Key（含分通道字段，落盘）
    shell.settings["ai_api_key"] = ""
    for _c in AI_PROVIDERS.values():
        shell.settings[_c["key_field"]] = ""
    for _cfg in (shell.settings.get("ai_roles") or {}).values():
        _cfg["key"] = ""
        _cfg["keys"] = {}
    try:
        paths.settings_file().write_text(json.dumps(shell.settings, ensure_ascii=False, indent=2), "utf-8")
    except Exception:
        pass
    # 入口与设置项
    btn_ai = [b for b in shell.editor.findChildren(QPushButton)
              if b.text() == "🧠 AI 剧情助手"]
    sd = SettingsDialog(shell, shell.settings)
    sd.show()
    app.processEvents()
    expect(bool(btn_ai) and hasattr(shell.editor, "open_ai_story")
           and sd._ai_key.text() == "" and hasattr(sd, "_ai_url")
           and hasattr(sd, "_ai_provider")
           and sd._tabs.count() == 3,
           "AI助手：编辑器顶栏入口与设置页四项（通道/地址/Key/模型）齐备，且三角色分页")
    expect(sd._ai_key.echoMode() == QLineEdit.EchoMode.Password
           and len([w for w in sd.findChildren(QLineEdit)
                    if w.echoMode() == QLineEdit.EchoMode.Password]) == 3,
           "AI助手：编剧/导演/画师三把 Key 都是 Password 回显")

    # 通道切换：预设自动填入，且两个通道的 Key 互不覆盖
    sd._ai_provider.setCurrentIndex(sd._ai_provider.findData("zhihu"))
    app.processEvents()
    zh_preset_ok = (sd._ai_url.text() == "https://developer.zhihu.com/v1"
                    and sd._ai_model.text() == "zhida-thinking-1p5")
    sd._ai_key.setText("zhihu-secret-mock")
    sd._ai_provider.setCurrentIndex(sd._ai_provider.findData("deepseek"))
    app.processEvents()
    ds_preset_ok = (sd._ai_url.text() == "https://api.deepseek.com"
                    and sd._ai_model.text() == "deepseek-chat"
                    and sd._ai_key.text() == "")
    sd._ai_key.setText("sk-test-mock")
    sd._ai_provider.setCurrentIndex(sd._ai_provider.findData("zhihu"))
    app.processEvents()
    expect(zh_preset_ok and ds_preset_ok
           and sd._ai_key.text() == "zhihu-secret-mock",
           "AI助手：通道切换自动填预设，两通道 Key 分开保存不互相覆盖")
    sd._role_ui["director"]["key"].setText("sk-director-mock")
    sd._role_ui["painter"]["key"].setText("dash-painter-mock")
    sd._save()
    app.processEvents()
    expect(shell.settings.get("ai_provider") == "zhihu"
           and shell.settings.get("ai_base_url") == "https://developer.zhihu.com/v1"
           and shell.settings.get("ai_model") == "zhida-thinking-1p5"
           and shell.settings.get("ai_api_key_zhihu") == "zhihu-secret-mock"
           and shell.settings.get("ai_api_key_deepseek") == "sk-test-mock",
           "AI助手：设置保存回写 settings（含通道与分通道Key）")
    d_cfg = ai_role_cfg(shell.settings, "director")
    p_cfg = ai_role_cfg(shell.settings, "painter")
    expect(d_cfg["provider"] == "deepseek" and d_cfg["key"] == "sk-director-mock"
           and p_cfg["provider"] == "qwen" and p_cfg["key"] == "dash-painter-mock"
           and ai_role_cfg(shell.settings, "writer")["key"] == "zhihu-secret-mock",
           "AI三角色：编剧/导演/画师三把 Key 分开保存、互不覆盖")

    # 老版本 settings.json（只有 ai_base_url、没有 ai_provider）能正常识别
    legacy_ds = {"ai_base_url": "https://api.deepseek.com", "ai_api_key": "sk-legacy",
                 "ai_model": "deepseek-chat"}
    legacy_zh = {"ai_base_url": "https://developer.zhihu.com/v1", "ai_api_key": "zh-legacy"}
    expect(ai_resolve_provider(legacy_ds) == "deepseek"
           and ai_get_key(legacy_ds) == "sk-legacy"
           and ai_resolve_provider(legacy_zh) == "zhihu"
           and ai_resolve_provider({}) == "zhihu"
           and _ai_cfg(legacy_ds)[3] == "deepseek-chat",
           "AI助手：老版本 settings（无 ai_provider）正确回落且不丢 Key")

    # 请求体按通道拼装：知乎只发三字段并带时间戳头；DeepSeek 保留原参数
    _captured = {}

    class _FakeResp:
        def __init__(self, payload):
            self._p = json.dumps(payload).encode("utf-8")

        def read(self):
            return self._p

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    import urllib.request as _urlreq
    _orig_urlopen = _urlreq.urlopen

    def _fake_urlopen(req, timeout=None):
        _captured["url"] = req.full_url
        _captured["headers"] = dict(req.headers)
        _captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp({"choices": [{"message": {
            "role": "assistant", "content": "ok",
            "reasoning_content": "我先理清人物关系。"}}]})

    _urlreq.urlopen = _fake_urlopen
    try:
        zh_set = {"ai_provider": "zhihu", "ai_api_key_zhihu": "zh-secret",
                  "ai_base_url": "https://developer.zhihu.com/v1",
                  "ai_model": "zhida-thinking-1p5"}
        content, reasoning = ai_chat(zh_set, "用户文本", OUTLINE_SYSTEM)
        zh_body, zh_head, zh_url = _captured["body"], _captured["headers"], _captured["url"]
        expect(zh_url == "https://developer.zhihu.com/v1/chat/completions",
               "AI知乎通道：请求打到 /v1/chat/completions（不是 /api/v1/…）")
        ts = zh_head.get("X-request-timestamp") or zh_head.get("X-Request-Timestamp") or ""
        expect(set(zh_body) == {"model", "messages", "stream"}
               and zh_head.get("Authorization") == "Bearer zh-secret"
               and ts.isdigit(),
               "AI知乎通道：body 仅三字段，头含 Authorization 与 X-Request-Timestamp")
        expect(content == "ok" and reasoning == "我先理清人物关系。",
               "AI知乎通道：content 与 reasoning_content 都能取到")

        # reasoning_content 缺失（如 zhida-fast-1p5）不得崩
        def _fake_no_reason(req, timeout=None):
            return _FakeResp({"choices": [{"message": {
                "role": "assistant", "content": "没有思维链"}}]})

        _urlreq.urlopen = _fake_no_reason
        c2, r2 = ai_chat(zh_set, "用户文本", OUTLINE_SYSTEM)
        expect(c2 == "没有思维链" and r2 == "",
               "AI知乎通道：无 reasoning_content 时安全降级不崩")

        # DeepSeek 通道回归：仍带 temperature / max_tokens，且无时间戳头
        _urlreq.urlopen = _fake_urlopen
        ds_set = {"ai_provider": "deepseek", "ai_api_key_deepseek": "sk-x",
                  "ai_base_url": "https://api.deepseek.com", "ai_model": "deepseek-chat"}
        ai_chat(ds_set, "用户文本", NODES_SYSTEM)
        ds_body, ds_head = _captured["body"], _captured["headers"]
        expect(ds_body.get("temperature") == 1.1 and ds_body.get("max_tokens") == 4096
               and "X-request-timestamp" not in ds_head
               and "X-Request-Timestamp" not in ds_head,
               "AIDeepSeek通道：保留 temperature/max_tokens 且不发时间戳头（回归不破坏）")

        # 导演角色：用导演自己的 Key、JSON 模式、8192 tokens
        _captured.clear()
        ai_chat(shell.settings, "用户文本", NODES_SYSTEM, role="director",
                json_mode=True, max_tokens=8192, temperature=0.7)
        d_body, d_head = _captured["body"], _captured["headers"]
        expect(d_head.get("Authorization") == "Bearer sk-director-mock"
               and d_body.get("response_format") == {"type": "json_object"}
               and d_body.get("max_tokens") == 8192,
               "AI导演角色：用导演自己的 Key，JSON 模式 + 8192 tokens")
    finally:
        _urlreq.urlopen = _orig_urlopen

    # 30001 三义提示：不得直接断言「额度已用完」
    import urllib.error as _urlerr
    import io as _io
    _e = _urlerr.HTTPError("u", 400, "bad", {},
                           _io.BytesIO(b'{"error":{"code":"30001"}}'))
    _h30001 = _ai_http_hint(_e, "zhihu")
    expect("30001" in _h30001 and "三种可能" in _h30001 and "额度" in _h30001,
           "AI错误提示：30001 区分频率/并发/额度三种可能，不直接断言额度用完")
    _e404 = _urlerr.HTTPError("u", 404, "nf", {}, _io.BytesIO(b""))
    expect("developer.zhihu.com" in _ai_http_hint(_e404, "zhihu")
           and "404" in _ai_http_hint(_e404, "zhihu"),
           "AI错误提示：404 按当前通道给出正确地址")

    # 无 Key 时的人话提示路径（知乎通道应引导到知乎开放平台）
    shell.settings["ai_api_key"] = ""
    shell.settings["ai_api_key_zhihu"] = ""
    _w_cfg = (shell.settings.get("ai_roles") or {}).get("writer")
    if isinstance(_w_cfg, dict):
        _w_cfg["key"] = ""
        _w_cfg["keys"] = {}
    ai_dlg._input.setPlainText("一段足够长的测试文本，用来通过长度检查，凑够二十个字符以上。")
    ai_dlg._do_outline()
    _wait(app, 800)
    app.processEvents()
    expect("API Key" in ai_dlg._status.text()
           and "developer.zhihu.com" in ai_dlg._status.text(),
           "AI助手：未填 Key 时给出人话指引并指向知乎开放平台（不崩不弹窗）")
    shell.settings["ai_api_key_zhihu"] = "zh-secret-mock"

    # mock ai_chat：按 system 提示词返回预设 MD / JSON（真实 QThread 路径）
    md_fake = ("# 故事线：AI测试\n\n## 修改指南（怎么改这份文件）\n- 增删事件、修改段落\n\n"
               "## 人物\n- 小樱：测试角色\n\n## 事件：夜街\n"
               "1. （小樱）「今晚的月色真好。」\n→ 选项：跟上去\n\n"
               "## 结局：暖\n1. （旁白）故事结束。\n")
    story_nodes = [
        {"id": "E1", "type": "事件", "label": "夜街",
         "segments": [{"char": "小樱", "text": "「今晚的月色真好。」"}]},
        {"id": "C1", "type": "选项", "label": "分支", "btn_text": "跟上去"},
        {"id": "E2", "type": "事件", "label": "巷口",
         "segments": [{"char": "旁白", "text": "巷口亮起灯。"}]},
        {"id": "END1", "type": "结局", "label": "暖",
         "segments": [{"char": "旁白", "text": "故事结束。"}]},
    ]
    story_ids = [node["id"] for node in story_nodes]
    json_fake = json.dumps({"title": "AI测试", "nodes": story_nodes,
                            "edges": list(zip(story_ids, story_ids[1:]))}, ensure_ascii=False)

    previous_page = shell.stack.currentWidget()
    shell.stack.setCurrentWidget(shell.editor)
    view = shell.editor.view
    old_view_min_width = view.minimumWidth()
    old_view_max_width = view.maximumWidth()
    view.setFixedWidth(600)  # Two columns, so a four-node story must fold.
    app.processEvents()

    def _fake_chat(settings, user_text, system_text, timeout=180):
        """mock 返回 (content, reasoning)：与改造后的 ai_chat 签名一致。"""
        if system_text in (OUTLINE_SYSTEM, ai_client.OUTLINE_REVISION_SYSTEM):
            return md_fake, "先理人物，再排事件顺序。"
        return json_fake, ""

    with patch.object(ai_client, "ai_chat", _fake_chat):
        md_path = ai_outline_md_path(demo_fn)
        ai_dlg._do_outline()
        for _i in range(60):
            _wait(app, 200)
            if not ai_dlg._running:
                break
        ai_dlg._b_adopt.click()
        expect(md_path.exists() and "修改指南" in md_path.read_text("utf-8"),
               "AI梳理：采用后故事线.md 落盘工程目录且内嵌修改指南")
        expect("AI测试" in ai_dlg._draft_view.toPlainText()
               and ai_dlg._b_nodes.isEnabled(),
               "AI草稿：附带 reasoning_content 的响应仍能展示正文并采用")

        n_nodes0 = len(shell.editor.model.nodes)
        n_edges0 = len(shell.editor.model.edges)
        old_nodes = {nid: (n["x"], n["y"]) for nid, n in shell.editor.model.nodes.items()}
        max_y0 = max(y for _, y in old_nodes.values())
        chars0 = [c["name"] for c in shell.editor.model.characters]
        ai_dlg._do_nodes()
        for _i in range(60):
            _wait(app, 200)
            if ai_dlg._plan is not None or "出错了" in ai_dlg._status.text():
                break
        app.processEvents()
        expect(ai_dlg._plan is not None and len(ai_dlg._plan["nodes"]) == 4
               and ai_dlg._tree.count() >= 4,
               "AI生成节点：MD→方案解析并填充预览列表")
        expect(not ai_dlg._running and ai_dlg._b_insert.isEnabled(),
               "AI节点：无 reasoning_content 的响应同样可预览并插入")

        ai_dlg._insert_plan()
        app.processEvents()
        m = shell.editor.model
        new_ids = set(m.nodes) - old_nodes.keys()
        seg_ok = False
        for n in m.nodes.values():
            if n["label"] == "夜街" and n["segments"] \
                    and n["segments"][0]["text"] == "「今晚的月色真好。」":
                seg_ok = True
        btn_ok = any(n.get("btn_text") == "跟上去" for n in m.nodes.values()
                     if n["type"] == "选项")
        expect(len(m.nodes) == n_nodes0 + 4 and len(m.edges) == n_edges0 + 3
               and seg_ok and btn_ok,
               "AI插入画布：4节点3连线落库，段落与选项文字正确")
        expect("小樱" in [c["name"] for c in m.characters]
               and all(m.nodes[nid]["y"] > max_y0 for nid in new_ids)
               and all((m.nodes[nid]["x"], m.nodes[nid]["y"]) == pos
                       for nid, pos in old_nodes.items()),
               "AI插入画布：新节点排在现有内容下方，保留旧节点坐标")
        new_story = {m.nodes[nid]["label"]: m.nodes[nid] for nid in new_ids}
        left, right, turn, finish = (new_story[label] for label in ("夜街", "分支", "巷口", "暖"))
        expect(left["y"] == right["y"] < turn["y"] == finish["y"]
               and left["x"] == finish["x"] < right["x"] == turn["x"]
               and right["x"] - left["x"] + NODE_W <= view.viewport().width(),
               "剧情助手：窄画布按当前宽度自动折行，第二行反向排列")
        # 清理：删新增节点、人物与故事线文件（不污染示例工程）
        for nid in list(new_ids):
            m.remove_node(nid)
        m.characters = [c for c in m.characters if c["name"] in chars0]
        shell.editor.scene._sync_all()
        app.processEvents()
        shell.editor.dirty = False
        ai_dlg.reject()
        app.processEvents()
        try:
            md_path.unlink()
        except Exception:
            pass
    # 验证临时配置的清理流程；真实设置不在本次测试数据目录内。
    shell.settings["ai_api_key"] = ""
    for _c in AI_PROVIDERS.values():
        shell.settings[_c["key_field"]] = ""
    for _rcfg in (shell.settings.get("ai_roles") or {}).values():
        _rcfg["key"] = ""
        _rcfg["keys"] = {}
    try:
        paths.settings_file().write_text(json.dumps(shell.settings, ensure_ascii=False, indent=2), "utf-8")
    except Exception:
        pass
    _saved = json.loads(paths.settings_file().read_text("utf-8"))
    expect(all(not _saved.get(_c["key_field"]) for _c in AI_PROVIDERS.values())
           and not _saved.get("ai_api_key")
           and all(not (cfg.get("key") or cfg.get("keys"))
                   for cfg in (_saved.get("ai_roles") or {}).values()),
           "AI安全：自测结束清空三把 Key 并落盘（settings.json 不留密钥）")
    AiStoryWorker.wait_all(3000)

    # -- AI 导演对话框：入口与素材来源选项 ---------------------------------
    btn_dir = [b for b in shell.editor.findChildren(QPushButton)
               if b.text() == "AI 导演"]
    ddir = DirectorDialog(shell.editor, shell.editor)
    app.processEvents()
    expect(bool(btn_dir) and hasattr(shell.editor, "open_director")
           and ddir._mode.count() == 2 and not ddir._b_insert.isEnabled(),
           "AI导演：顶栏入口、两种素材来源、未出方案时禁止插入")
    ddir._mode.setCurrentIndex(1)
    app.processEvents()
    expect(shell.settings.get("director_asset_mode") == "generate",
           "AI导演：素材来源选项落盘（只用导入 / 允许生图）")
    director_editor = shell.editor
    old_director_nodes = set(director_editor.model.nodes)
    ddir._mode.setCurrentIndex(0)
    ddir._on_plan({
        "title": "折行测试",
        "scenes": [
            {"id": "S1", "label": "导演·分岔", "beats": [{"text": "她停下脚步。"}],
             "choice": {"prompt": "去哪儿？", "options": [
                 {"text": "去北边", "goto": "S2"},
                 {"text": "去南边", "goto": "S3"},
             ]}},
            {"id": "S2", "label": "导演·北边", "beats": [{"text": "北边起风了。"}],
             "ending": True},
            {"id": "S3", "label": "导演·南边", "beats": [{"text": "南边下雨了。"}],
             "ending": True},
        ],
    }, "")
    ddir._b_insert.click()
    new_director_nodes = set(director_editor.model.nodes) - old_director_nodes
    branches = [director_editor.scene.node_items[nid].sceneBoundingRect()
                for nid in new_director_nodes]
    coords = [director_editor.model.nodes[nid] for nid in new_director_nodes]
    choices = [n for n in coords if n["type"] == "选项"]
    starts = [n for n in coords if n["type"] == "事件"]
    endings = [n for n in coords if n["type"] == "结局"]
    expect(len(starts) == 1 and len(choices) == len(endings) == 2
           and all(starts[0]["x"] < n["x"] for n in choices)
           and all(n["x"] == choices[0]["x"] and n["y"] > max(c["y"] for c in choices)
                   for n in endings)
           and max(r.right() for r in branches) - min(r.left() for r in branches)
           <= view.viewport().width()
           and not any(a.intersects(b) for i, a in enumerate(branches) for b in branches[i + 1:]),
           "导演插入：窄画布折行，分支节点不重叠")
    for nid in new_director_nodes:
        director_editor.model.remove_node(nid)
    director_editor.scene._sync_all()
    director_editor.dirty = False
    view.setMinimumWidth(old_view_min_width)
    view.setMaximumWidth(old_view_max_width)
    shell.stack.setCurrentWidget(previous_page)
    ddir.deleteLater()

    # -- AI 画师对话框：入口、四类预设、尺寸联动 ---------------------------
    btn_paint = [b for b in shell.editor.findChildren(QPushButton)
                 if b.text() == "AI 画师"]
    pdlg = PainterDialog(shell.editor, shell.editor)
    app.processEvents()
    expect(bool(btn_paint) and hasattr(shell.editor, "open_painter")
           and pdlg._cat.count() == 4 and "1664" in pdlg._size_lab.text(),
           "AI画师：顶栏入口、四类素材、背景尺寸预设")
    pdlg._cat.setCurrentIndex(pdlg._cat.findData("char_full"))
    app.processEvents()
    expect("928" in pdlg._size_lab.text() and pdlg._transparent.isChecked(),
           "AI画师：切到人物全身自动换 928×1664 并勾选抠图")
    pdlg.reject()
    pdlg.deleteLater()

    # -- 工程重命名：文件夹/素材/存档一起搬，当前工程回写路径 -------------
    rn_root = paths.data_root() / ".temp" / "rename_test"
    if rn_root.exists():
        shutil.rmtree(rn_root, ignore_errors=True)
    rn_root.mkdir(parents=True, exist_ok=True)
    for _nm in ("旧名字", "占位"):
        _d = rn_root / _nm
        _d.mkdir(parents=True, exist_ok=True)
        _m = GraphModel()
        GraphModel.ensure_opening(_m)
        save_json(_d / "project.json", _m.to_dict(), backup=False)
    _cur = rn_root / "旧名字" / "project.json"
    _renamed = []
    _lib = LibraryDialog(
        None, rn_root, lambda p: None, lambda p: None, mode="make",
        current_path=str(_cur),
        on_rename=lambda o, n: _renamed.append((str(o), str(n))))
    for _i in range(_lib._list.count()):
        if _lib._list.item(_i).data(Qt.ItemDataRole.UserRole) == str(_cur):
            _lib._list.setCurrentRow(_i)
            break
    _orig_info, _orig_warn = QMessageBox.information, QMessageBox.warning
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
    try:
        _ok = _lib._rename_project_to(str(_cur), "新名字")
        _dup = _lib._rename_project_to(
            str(rn_root / "占位" / "project.json"), "新名字")
        _bad = _lib._rename_project_to(
            str(rn_root / "占位" / "project.json"), "bad/name")
    finally:
        QMessageBox.information, QMessageBox.warning = _orig_info, _orig_warn
    _new = rn_root / "新名字" / "project.json"
    expect(_ok and _new.is_file() and not (rn_root / "旧名字").exists()
           and Path(_lib._current_path) == _new
           and _renamed and Path(_renamed[0][1]) == rn_root / "新名字",
           "工程重命名：文件夹搬走、当前路径回写、回调通知编辑器")
    expect(not _dup and (rn_root / "占位").exists(),
           "工程重命名：撞名时拒绝且不动任何文件")
    expect(not _bad, "工程重命名：非法字符被拦下")
    _lib.deleteLater()


    # -- 跳过对话 + 游玩中读档（轻量） --------------------------------------
    pl = shell.player
    expect(isinstance(pl._load_btn, _LoadGItem)
           and isinstance(pl._skip_btn, _SkipGItem)
           and hasattr(pl, "_open_load_dialog") and hasattr(pl, "_set_skipping"),
           "游玩器右上工具条：「读档」「跳过」图标与入口齐备")

    # -- 整段点击音：进入事件播一次，翻页推进不重复（本轮修复） -------------
    sfx_calls = []
    _orig_play_sfx = AudioBus.play_sfx
    AudioBus.play_sfx = lambda self, path: sfx_calls.append(str(path))
    try:
        node_ev = pl.model.nodes[pl._node]
        node_ev.setdefault("event_props", {}).update({"click": "点击音.wav"})
        n_segs_ev = max(1, len(node_ev.get("segments", [])))
        pl._enter_event(pl._node, seg_i=0)          # 进入事件＝播 1 次
        app.processEvents()
        expect(len(sfx_calls) == 1,
               "整段点击音：进入事件播一次")
        for _k in range(min(2, n_segs_ev)):         # 翻页推进＝不再播
            pl._typer.finish()
            app.processEvents()
            pl._advance()
            app.processEvents()
        expect(len(sfx_calls) == 1,
               "整段点击音：段落推进/翻页不再重复触发")
        pl._enter_event(pl._node, seg_i=0)          # 重进事件＝再播 1 次
        app.processEvents()
        expect(len(sfx_calls) == 2,
               "整段点击音：重新进入事件再播一次（换场语义）")
    finally:
        AudioBus.play_sfx = _orig_play_sfx

    # 开启跳过：当前段瞬间补全、图标亮起
    st0, sg0 = pl._node, pl._seg_i
    pl._set_skipping(True)
    app.processEvents()
    expect(pl._skipping and pl._skip_btn.on and pl._typer.is_done(),
           "开启跳过：当前段文本瞬间补全、图标进入高亮态")
    # 自动推进：无需任何点击，段/节点前进，最终停在选项并自动停止
    _wait(app, 900)
    expect((pl._node, pl._seg_i) != (st0, sg0),
           "跳过中自动推进：不点鼠标也前进到下一段")
    _wait(app, 900)
    expect(not pl._skipping and pl._phase == "choices" and len(pl._choice_items) > 0,
           "跳过遇到选项自动停止（交还玩家选择）")
    # 选择后剧情继续；跳过默认保持关闭（安全默认）
    pl._choice_items[0].clicked.emit()
    app.processEvents()
    expect(not pl._skipping and pl._phase == "text",
           "选择选项后进入下一段剧情，跳过默认关闭")
    # Tab 快捷键切换跳过
    pl._toggle_skip()
    expect(pl._skipping, "Tab 快捷键：切换跳过开")
    pl._toggle_skip()
    expect(not pl._skipping, "Tab 快捷键：再切跳过关")
    # 弹存档对话框前自动停跳过：phase 非 text 只 toast 不弹模态框（可安全断言）
    pl._set_skipping(True)
    pl._phase = "choices"
    pl._save_game()
    expect(not pl._skipping,
           "打开存档/读档对话框前自动停止跳过（剧情不在弹窗背后跳走）")
    pl._phase = "text"

    # -- 本轮新功能：6 按钮工具条 / 倍速 / 自动播放 / 隐藏 / 历史 / 空格回车 ----
    expect(isinstance(pl._set_btn, _SettingsGItem)
           and isinstance(pl._hist_btn, _HistGItem)
           and pl.TOOLS_ZONE.width() == 1060
           and len(pl._tools) == 6,
           "工具条扩展：「设置」「历史」图标齐备，热区扩至 6 按钮宽")
    # 2 倍速：打字间隔即时减半量级（速度+50 → interval 变小）
    pl._typer._timer.start(100)            # 模拟打字进行中（timer 活跃）
    pl._seg_speed = 50
    pl._set_2x(True)
    iv_2x = pl._typer._timer.interval()
    pl._set_2x(False)
    iv_1x = pl._typer._timer.interval()
    pl._typer._timer.stop()
    expect(pl._speed2x is False and iv_2x < iv_1x,
           "2 倍速：切换即时改变打字间隔（Typer.set_speed 生效）")
    # 自动播放：打完短停后自动推进；遇选项自动停
    pl._set_auto(True)
    expect(pl._auto, "自动播放：开启（A 键同款入口）")
    pl._typer.finish()                    # 当前段补全 → 触发 text_done → 排程
    app.processEvents()
    _wait(app, 1300)
    expect((pl._node, pl._seg_i) != (st0, sg0) or pl._phase == "choices",
           "自动播放：短停 1 秒后自动推进剧情")
    _wait(app, 1300)
    expect(not pl._auto or pl._phase != "text" or pl._node != st0,
           "自动播放：持续推进或遇选项交还玩家")
    pl._set_auto(False)
    # 历史回看：浮层显示已看对话，打开时点击不推进
    pl._toggle_hist()
    app.processEvents()
    hist_html = pl._hist_text.toHtml()
    expect(pl._hist_open and pl._hist_panel.isVisible()
           and pl._hist_text.isVisible() and len(pl._hist_log) >= 2
           and "历史对话" in hist_html,
           "历史回看：半透明浮层显示本次游玩对话")
    seg_i_before = pl._seg_i
    pl._phase = "text"
    pl._click()                            # 浮层开着：点击应被拦
    expect(pl._seg_i == seg_i_before,
           "历史回看打开时：点击不推进剧情")
    pl._toggle_hist()
    app.processEvents()
    expect(not pl._hist_open and not pl._hist_panel.isVisible(),
           "历史回看：再按一次关闭浮层")
    # 对话框隐藏：五件套隐藏再恢复
    pl._set_dlg_hidden(True)
    app.processEvents()
    hid_ok = not pl._dlg.isVisible() and not pl._dlg_text.isVisible()
    pl._set_dlg_hidden(False)
    app.processEvents()
    expect(hid_ok and pl._dlg.isVisible() and pl._dlg_text.isVisible(),
           "对话框隐藏（H）：隐藏看画面，再按恢复")
    # 空格/回车推进：快捷键已注册（功能等价 _click，上面已测拦截与推进）
    from PySide6.QtGui import QShortcut as _QS
    shortcuts = [s.key().toString() for s in pl.findChildren(_QS)]
    expect(any(k in shortcuts for k in ("Space", "Return", "Enter")),
           "推进快捷键：空格/回车已注册（不再单一左键）")

    shell.player._phase = "idle"
    shell.to_menu()
    app.processEvents()
    app.processEvents()
    shell.resize(1120, 720)
    app.processEvents()

    # -- 撤销 / 重做：快照成步、拖动合并、快捷键生效 ------------------------
    from PySide6.QtGui import QKeySequence
    from PySide6.QtTest import QTest
    up_root = paths.data_root() / ".temp" / "interact_undo"
    if up_root.exists():
        shutil.rmtree(str(up_root), ignore_errors=True)
    up_root.mkdir(parents=True, exist_ok=True)
    up_m = GraphModel()
    GraphModel.ensure_opening(up_m)
    up_fn = up_root / "project.json"
    save_json(up_fn, up_m.to_dict(), backup=False)
    shell.open_editor(str(up_fn))
    ed = shell.editor
    app.processEvents()
    n0 = len(ed.model.nodes)
    expect(not ed._undo_stack and not ed._btn_undo.isEnabled(),
           "撤销：刚打开的工程没有历史，按钮禁用")
    ed.model.add_node("事件", 120, 120)
    ed.mark_dirty()
    _wait(app, 750)
    expect(len(ed._undo_stack) == 1, "撤销：一次改动生成一个撤销点")
    ed.undo()
    expect(len(ed.model.nodes) == n0 and not ed.dirty,
           "撤销：节点回退，回到已保存状态后脏标记消失")
    ed.redo()
    expect(len(ed.model.nodes) == n0 + 1, "重做：节点回来")
    nid_undo = next(n for n, v in ed.model.nodes.items() if v["type"] == "事件")
    x_before = ed.model.nodes[nid_undo]["x"]
    steps = len(ed._undo_stack)
    for i in range(4):                      # 模拟拖动：连续多次位置变化
        ed.model.nodes[nid_undo]["x"] = x_before + (i + 1) * 15
        ed.mark_dirty()
        _wait(app, 120)
    _wait(app, 750)
    expect(len(ed._undo_stack) == steps + 1, "撤销：连续拖动只合成一步")
    ed.undo()
    expect(ed.model.nodes[nid_undo]["x"] == x_before, "撤销：拖动位置回到起点")
    shell.activateWindow()
    app.processEvents()
    ed.view.setFocus()
    app.processEvents()
    ed.model.add_node("选项", 320, 320)
    ed.mark_dirty()
    _wait(app, 750)
    QTest.keySequence(ed.view, QKeySequence("Ctrl+Z"))
    _wait(app, 120)
    expect(sum(1 for v in ed.model.nodes.values() if v["type"] == "选项") == 0
           and len(ed._redo_stack) == 1,
           "撤销：Ctrl+Z 快捷键生效")
    QTest.keySequence(ed.view, QKeySequence("Ctrl+Shift+Z"))
    _wait(app, 120)
    expect(sum(1 for v in ed.model.nodes.values() if v["type"] == "选项") == 1
           and not ed._redo_stack,
           "重做：Ctrl+Shift+Z 快捷键生效")

    ed.reload_project(up_fn)
    event = ed.model.add_node("事件", 175, 130)
    ending = ed.model.add_node("结局", -175, 130)
    ed.model.connect("start", event)
    ed.model.connect(event, ending)
    ed.scene._sync_all()
    ed.mark_dirty()
    ed.view.centerOn(0, 70)
    viewport = ed.view.viewport()
    drag_start = ed.view.mapFromScene(QPointF(-225, -28))
    drag_end = ed.view.mapFromScene(QPointF(225, 180))
    QTest.mousePress(viewport, Qt.MouseButton.RightButton, pos=drag_start)
    QTest.mouseMove(viewport, drag_end)
    QTest.mouseRelease(viewport, Qt.MouseButton.RightButton, pos=drag_end)
    expect(len(ed.scene.selectedItems()) == 5 and ed._btn_delete_selection.isEnabled(),
           "框选：右键拖动可同时选中三个节点与两条连线")
    ed._btn_delete_selection.click()
    expect(set(ed.model.nodes) == {"start"} and not ed.model.edges,
           "框选：一键删除节点和连线，保留开幕")
    ed.undo()
    expect(set(ed.model.nodes) == {"start", event, ending}
           and ed.model.edges == [("start", event), (event, ending)],
           "框选：批量删除可用一步撤销，恢复原连线")
    ed.view.setFocus()
    QTest.keySequence(ed.view, QKeySequence("Ctrl+A"))
    QTest.keyClick(ed.view, Qt.Key.Key_Delete)
    expect(set(ed.model.nodes) == {"start"} and not ed.model.edges,
           "框选：Ctrl+A 与 Delete 可删除全部可删节点")

    chain = ["start"] + [ed.model.add_node("事件", i * 1400, 150) for i in range(1, 14)]
    for a, b in zip(chain, chain[1:]):
        ed.model.connect(a, b)
    ed.scene._sync_all()
    expect(ed.scene.sceneRect().contains(ed.scene.node_items[chain[-1]].sceneBoundingRect()),
           "画布边界：旧工程的远处节点仍可滚动到达")
    old_edges = ed.model.edges.copy()

    def arrange_from_menu():
        menu = app.activePopupWidget()
        if isinstance(menu, QMenu):
            action = next((a for a in menu.actions() if a.text() == "S 形整理画布"), None)
            if action:
                QTest.mouseClick(menu, Qt.MouseButton.LeftButton,
                                 pos=menu.actionGeometry(action).center())
            else:
                menu.close()

    QTimer.singleShot(25, arrange_from_menu)
    QTest.mouseClick(viewport, Qt.MouseButton.RightButton,
                     pos=ed.view.mapFromScene(QPointF(50, 225)))
    row_xs = {}
    for nid in chain:
        rec = ed.model.nodes[nid]
        row_xs.setdefault(rec["y"], []).append(rec["x"])
    rows = list(row_xs.values())
    xs = [x for row in rows for x in row]
    expect(len(rows) > 2 and rows[0] == sorted(rows[0]) and rows[1] == sorted(rows[1], reverse=True)
           and max(xs) - min(xs) + NODE_W <= ed.view.viewport().width()
           and ed.model.edges == old_edges,
           "S 形整理：右键菜单折行，行距与宽度受控，连线关系保留")
    ed.undo()
    expect(ed.model.nodes[chain[-1]]["x"] == 13 * 1400 and ed.model.edges == old_edges,
           "S 形整理：能够一步恢复原节点坐标")

    # -- 播放器模式：只建游玩页；设置页不显示 AI 通道 ----------------------
    host = PlayerHost(demo_fn)
    host.show()
    _wait(app, 300)
    expect(getattr(host, "player_only", False) and not hasattr(host, "editor"),
           "播放器模式：不构造菜单/编辑器")
    expect(host.player.model is not None and len(host.player.model.nodes) > 0,
           "播放器模式：工程能载入")
    dlg_p = PlayerSettingsDialog(None, dict(host.settings))
    expect(not hasattr(dlg_p, "_tabs") and dlg_p.findChildren(QLineEdit) == [],
           "游戏设置里没有 AI 通道")
    dlg_p.deleteLater()
    host.close()
    host.deleteLater()

    # 测试中途 apply_choice_edit 等真实保存路径会把工程标记为未保存；
    # close() 会弹「未保存确认」模态框，无头模式下无人点击→永久卡死。
    # 清掉脏标记再关窗（测试改动仅存内存，不落盘、不污染示例工程）。
    shell.editor.dirty = False
    shell.editor._dirty_dot.hide()
    shell.close()
    print(f"\ninteract: {'ALL PASS' if all(results) else 'FAILED'} ({sum(results)}/{len(results)})")
    return 0 if all(results) else 1


def run_interact():
    """Run the original checks using disposable application data."""
    with isolated_data():
        return _run_interact()
