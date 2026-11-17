"""Stage graphics, animation playback, and typewriter text."""

import math

from plastic_memory.constants import (
    ACCENT,
    ACCENT_BRIGHT,
    FONT_UI,
    STAGE_H,
    STAGE_W,
    TEXT_MAIN,
)
from plastic_memory.core.stage import _merge_prev_image
from plastic_memory.qt import (
    QColor,
    QEasingCurve,
    QFont,
    QGraphicsBlurEffect,
    QGraphicsObject,
    QGraphicsPixmapItem,
    QGraphicsTextItem,
    QObject,
    QPainter,
    QPen,
    QRectF,
    QTimer,
    QVariantAnimation,
    Qt,
    Signal,
    _qt_alive,
)
from plastic_memory.runtime.appearance import APPEAR_LABELS, appear_duration


class RuntimeImage(QGraphicsObject):
    """舞台上的一张运行时图片：可被动画驱动，也可作为开始按钮。

    apply(st) 的 st 含 x/y/w/h/rot/opacity；rot 为绕中心旋转角度（度，
    正＝顺时针），旋转不改变中心坐标。"""

    clicked = Signal()

    def __init__(self, pixmap, start_button=False, info=None):
        super().__init__()
        self._pm = pixmap
        self._rect = QRectF()
        self._rot = 0.0
        self._start_button = start_button
        # 登录界面按钮（开幕）：文字 + 点击行为，可做运动
        self._is_button = bool(info and info.get("is_button"))
        self._btn_text = (info.get("text", "") if info else "") or "按钮"
        self._action = (info.get("action", "") if info else "") or "none"
        self._hover = False
        # 差分 2 号附图（与原图关联的子图元）：切换时 1 号透明化、2 号变实
        self._diff_pm = None                 # 2 号附图的 pixmap
        self._diff_op = 0.0                   # 2 号透明度（0=原图在场）
        self._diff_rot0 = 0.0                 # 附图随主图旋转的基准
        self.setAcceptHoverEvents(True)
        if start_button or self._is_button:
            self.setCursor(Qt.PointingHandCursor)

    def set_pixmap(self, pm):
        self._pm = pm
        self.update()

    def set_diff_pixmap(self, pm):
        """设定/清除 2 号附图素材（None=清除附图）。不动透明度。"""
        self._diff_pm = pm
        self.update()

    def set_diff_opacity(self, op):
        """差分切换：1 号图透明化、2 号附图变实（op: 0→1 交叉过渡）。"""
        self._diff_op = max(0.0, min(1.0, float(op)))
        self.update()

    def diff_on(self):
        return self._diff_op > 0.02 and self._diff_pm is not None

    def apply(self, st):
        self.prepareGeometryChange()
        self._rect = QRectF(st["x"] - st["w"] / 2, st["y"] - st["h"] / 2, st["w"], st["h"])
        self._rot = float(st.get("rot", 0.0))
        self.setOpacity(st.get("opacity", 1.0))
        self.update()

    def state(self):
        c = self._rect.center()
        return {"x": c.x(), "y": c.y(), "w": self._rect.width(),
                "h": self._rect.height(), "rot": self._rot, "opacity": self.opacity()}

    def boundingRect(self):
        # 旋转后矩形会超出未旋转包围盒：按对角线外接圆预留
        r = self._rect
        if abs(self._rot) > 0.01:
            c = r.center()
            rad = math.hypot(r.width(), r.height()) / 2
            return QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2).adjusted(-3, -3, 3, 3)
        return r.adjusted(-2, -2, 2, 2)

    def paint(self, qp, *_):
        if self._is_button:
            # 登录界面按钮：圆角 + hover 高亮（同图片一样可被运动驱动）
            qp.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = self._rect
            qp.save()
            if abs(self._rot) > 0.01:
                c = r.center()
                qp.translate(c)
                qp.rotate(self._rot)
                qp.translate(-c)
            qp.setPen(QPen(QColor(ACCENT), 2.6))
            qp.setBrush(QColor(61, 95, 168, 120) if self._hover
                        else QColor(16, 18, 21, 238))
            qp.drawRoundedRect(r, 14, 14)
            f = QFont(FONT_UI)
            f.setPixelSize(max(14, int(min(r.width(), r.height()) * 0.34)))
            f.setBold(self._hover)
            qp.setFont(f)
            qp.setPen(QColor(ACCENT_BRIGHT) if self._hover else QColor(TEXT_MAIN))
            qp.drawText(r, Qt.AlignmentFlag.AlignCenter, self._btn_text)
            qp.restore()
            return
        if self._pm is None:
            return
        qp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        qp.save()
        if abs(self._rot) > 0.01:
            c = self._rect.center()
            qp.translate(c)
            qp.rotate(self._rot)
            qp.translate(-c)
        # 1 号图（原图）：差分切换中按 diff_op 淡出，其余时候实色
        base_op = 1.0 - self._diff_op
        if base_op > 0.01 and self._pm is not None:
            qp.setOpacity(base_op * self.opacity())
            qp.drawPixmap(self._rect, self._pm, self._pm.rect())
        # 2 号附图（差分图）：随主图同步位形，按 diff_op 变实
        if self._diff_pm is not None and self._diff_op > 0.01:
            qp.setOpacity(self._diff_op * self.opacity())
            qp.drawPixmap(self._rect, self._diff_pm, self._diff_pm.rect())
        qp.restore()

    def hoverEnterEvent(self, e):
        if self._is_button:
            self._hover = True
            self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        if self._is_button:
            self._hover = False
            self.update()
        super().hoverLeaveEvent(e)

    def mousePressEvent(self, e):
        if (self._start_button or self._is_button) \
                and e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            e.accept()
            return
        super().mousePressEvent(e)


class StageAnimator(QObject):
    """演出执行器：把段的舞台数据（图片初始态 + 运动列表）跑成动画。

    语义（对齐用户要求）：
      · 图片一旦上台就留在舞台上，直到被「隐藏」清出；
      · 每张图的运动按列表顺序发生（多图之间并行）；
      · 变化＝从当前状态插值到保存的末状态；隐藏＝透明度渐变到设定值；
      · 差分＝运动发生时替换为另一张图（淡出旧图淡入新图）；
      · skip() 把所有动画直接快进到末状态。
    """

    def __init__(self, scene, assets, audio=None):
        super().__init__(scene)
        self.scene = scene
        self.assets = assets
        self.audio = audio
        self._items = {}                 # "cat/asset#i" -> RuntimeImage（寻址用）
        self._identity = {}              # "cat/asset" -> RuntimeImage（同一张图的身份表）
        self._base = None                # 事件底图（可模糊）
        self._base_name = None
        self._anims = []
        self._pending = 0
        self._on_done = None
        self._stage_imgs = []
        self._retired = []               # 已下场但本轮回合仍持引用（防点击处理中析构）

    # -- 基础 -------------------------------------------------------------
    def _retire(self, items):
        """removeItem 后先留一回合引用：按钮的 clicked 可能正处在自己的鼠标事件里。"""
        if not items:
            return
        self._retired.extend(items)
        QTimer.singleShot(0, self._clear_retired)

    def _clear_retired(self):
        self._retired = []

    def clear(self):
        self._kill_anims()
        retired = []
        for uid in list(self._items):
            it = self._items.pop(uid)
            self.scene.removeItem(it)
            retired.append(it)
        self._identity = {}
        if self._base is not None:
            self.scene.removeItem(self._base)
            self._base = None
            self._base_name = None
        self._retire(retired)

    def clear_images(self):
        """只清段级舞台图片（人物/背景图），保留事件底图。场景切换时用。"""
        self._kill_anims()
        retired = []
        for uid in list(self._items):
            it = self._items.pop(uid)
            self.scene.removeItem(it)
            retired.append(it)
        self._identity = {}
        self._retire(retired)

    def set_base_bg(self, name, blur=False):
        """事件级背景（右键事件设置的背景图，可模糊化），铺在最底层。"""
        if name == self._base_name:
            return
        if self._base is not None:
            self.scene.removeItem(self._base)
            self._base = None
        self._base_name = name or None
        if not name:
            return
        pm = self.assets.pixmap("bg", name)
        if pm is None:
            return
        it = QGraphicsPixmapItem(pm)
        it.setZValue(-10)
        sc = max(STAGE_W / pm.width(), STAGE_H / pm.height())
        it.setScale(sc)
        it.setPos((STAGE_W - pm.width() * sc) / 2, (STAGE_H - pm.height() * sc) / 2)
        if blur:
            ef = QGraphicsBlurEffect()
            ef.setBlurRadius(18)
            it.setGraphicsEffect(ef)
        self.scene.addItem(it)
        self._base = it

    # -- 播放 -------------------------------------------------------------
    def restore(self, stages):
        """静默重建已读段落的末状态，不重播出现动画、运动或音效。"""
        self.clear_images()
        for stage in stages:
            images = [dict(_merge_prev_image(img), appear="none")
                      for img in (stage or {}).get("images", [])]
            self.play({"images": images})
            for it in self._items.values():
                it.setVisible(it.opacity() > 0.02)

    def play(self, stage, on_done=None):
        self._kill_anims()
        self._on_done = on_done
        self._pending = 0
        self._stage_imgs = (stage or {}).get("images", [])
        images = self._stage_imgs
        # 图元身份表：cat/asset 去重键 -> 图元（实例序号 #i 只作寻址，
        # 不再作为"同一张图"的判据——舞台继承把遗留图插到列表头部后
        # 序号会变，旧判据会把它误判成新图重播出现动画）。
        self._identity = {}
        for uid, it in self._items.items():
            key = uid.split("#")[0]
            self._identity.setdefault(key, it)
        for i, img in enumerate(images):
            uid = f"{img.get('cat', 'char')}/{img.get('asset', '')}#{i}"
            key = uid.split("#")[0]
            it = self._identity.get(key)
            if it is not None:
                # 同身份旧实例序号若与本次不同：迁移登记，保持身份表一致
                old_uid = next((u for u, v in self._items.items() if v is it), None)
                if old_uid is not None and old_uid != uid:
                    self._items.pop(old_uid, None)
                    self._items[uid] = it
            already_on = it is not None          # 图元已在场上（前段遗留）
            if it is None:
                pm = (self.assets.pixmap(img.get("cat", "char"), img["asset"])
                      if img.get("asset") else None)
                if pm is None and not img.get("is_button"):
                    continue
                it = RuntimeImage(pm, bool(img.get("start_button")), img)
                it.setZValue((0 if img.get("layer") == "bg" else 10) + i)
                self.scene.addItem(it)
                self._items[uid] = it
                self._identity[key] = it
            it.setVisible(True)
            it.apply(img)                    # 就位于初始状态
            # 差分状态就位（时序正确性）：
            # · diff_replace 表示前段已到达的差分，随本段运动继续保留；
            # · 本段 motions 中的差分尚未发生，由运动链按序切换。
            dm = None
            if img.get("diff_replace"):
                dm = {"replace": img["diff_replace"],
                      "cat": img.get("diff_cat") or img.get("cat", "char")}
            diff_pm = None
            if dm and dm.get("replace"):
                diff_pm = self.assets.pixmap(
                    dm.get("cat") or img.get("cat", "char"), dm.get("replace", ""))
            it.set_diff_pixmap(diff_pm)
            it.set_diff_opacity(1.0 if diff_pm is not None else 0.0)
            motions = img.get("motions") or []
            appear = img.get("appear") or "none"
            # 出现动画只对「新上场」的图播一次（人物图/背景图/物品图都算：
            # 图首次上场＝一次动作；遗留图推进不重播，换事件清场后重播）
            if not already_on and appear in APPEAR_LABELS and appear != "none":
                # PPT 式出现动画先行，完成后再接原有运动链
                self._pending += 1
                self._play_appear(it, img,
                                  lambda it=it, img=img, ms=list(motions):
                                  self._run_motions(it, img, ms))
                continue
            if not motions:
                continue
            self._pending += 1
            self._run_motions(it, img, list(motions))
        if self._pending == 0:
            self._finish()

    def _play_appear(self, it, img, on_done):
        """图片出现动画：从偏移/透明态过渡到锚点态（驱动 apply(st)）。

        与对话框的 animate_appear 同一套方式集；图片的位置在 _rect 里，
        故不能用 setPos 驱动，改用状态插值。
        """
        mode = img.get("appear") or "none"
        dur = appear_duration(mode)
        if mode not in APPEAR_LABELS or dur <= 0:
            on_done()
            return
        base = dict(it.state())
        off_x = off_y = 0.0
        if mode == "fly_left":
            off_x = -300.0
        elif mode == "fly_right":
            off_x = 300.0
        elif mode == "fly_up":
            off_y = 170.0
        elif mode == "fly_down":
            off_y = -170.0
        elif mode == "bounce":
            off_y = -200.0
        zoom_k = 0.55
        anim = QVariantAnimation(self)
        anim.setDuration(dur)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        if mode == "bounce":
            anim.setEasingCurve(QEasingCurve.Type.OutBounce)
        elif mode == "zoom":
            anim.setEasingCurve(QEasingCurve.Type.OutBack)

        def apply_t(t):
            if not _qt_alive(it):
                return
            st = dict(base)
            if mode == "fade":
                st["opacity"] = base.get("opacity", 1.0) * t
            elif mode in ("fly_left", "fly_right", "fly_up", "fly_down", "bounce"):
                k = 1.0 - t
                st["x"] = base["x"] + off_x * k
                st["y"] = base["y"] + off_y * k
            elif mode == "zoom":
                k = zoom_k + (1.0 - zoom_k) * t
                st["w"] = base.get("w", 100) * k
                st["h"] = base.get("h", 100) * k
                st["opacity"] = base.get("opacity", 1.0) * t
            elif mode == "shake":
                st["x"] = base["x"] + math.sin(t * math.pi * 6) * 22.0 * (1.0 - t)
            it.apply(st)

        anim.valueChanged.connect(lambda v: apply_t(float(v)))

        def _appear_finished():
            try:
                self._anims.remove(anim)
            except ValueError:
                pass
            anim.deleteLater()
            if not _qt_alive(it):
                return
            it.apply(base)
            on_done()

        anim.finished.connect(_appear_finished)
        self._anims.append(anim)
        anim.start()

    def _run_motions(self, it, img, motions):
        if not motions:
            self._one_done()
            return
        m = motions[0]
        if m.get("loop"):
            # 重复运动：从始到末、末到始往返循环，永不“完成”。
            # 该图的运动链到此为止（之后的运动不再执行），也不阻塞段落推进。
            self._one_done()
            self._start_pingpong(it, img, m)
            return
        self._apply_motion(it, img, m, lambda: self._run_motions(it, img, motions[1:]))

    def _start_pingpong(self, it, img, m):
        """往返循环动画：t∈[0,1] 反复，方向翻转实现 从始→末→始→末…"""
        kind = m.get("kind", "变化")
        dur = max(60, int(m.get("dur", 500)))
        if m.get("sfx"):
            self._sfx(m["sfx"])
        state = {"fwd": True}
        if kind == "隐藏":
            s_op, t_op = it.opacity(), float(m.get("to_op", 0.0))
            s_pos, to = None, None
        else:
            s_pos = it.state()
            to = m.get("to") or s_pos
            s_op = t_op = None
        anim = QVariantAnimation(self)
        anim.setDuration(dur)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.InOutSine)

        def on_val(t, it=it, state=state, s_pos=s_pos, to=to, s_op=s_op, t_op=t_op):
            k = t if state["fwd"] else (1.0 - t)
            if s_pos is not None:
                st = {kk: s_pos[kk] + (to.get(kk, s_pos[kk]) - s_pos[kk]) * k
                      for kk in ("x", "y", "w", "h")}
                st["rot"] = s_pos.get("rot", 0.0) + (to.get("rot", s_pos.get("rot", 0.0))
                                                     - s_pos.get("rot", 0.0)) * k
                st["opacity"] = it.opacity()
                it.apply(st)
            else:
                it.setOpacity(s_op + (t_op - s_op) * k)

        def on_fin(anim=anim, state=state):
            state["fwd"] = not state["fwd"]
            anim.start()          # 新一轮（方向已翻转）

        anim.valueChanged.connect(on_val)
        anim.finished.connect(on_fin)
        self._anims.append(anim)
        anim.start()

    def _apply_motion(self, it, img, m, done):
        kind = m.get("kind", "变化")
        dur = max(30, int(m.get("dur", 500)))
        if m.get("sfx"):
            self._sfx(m["sfx"])
        if kind == "差分":
            # 2 号附图语义：1 号图透明化、2 号变实（交叉过渡，不销毁原图）
            new_pm = self.assets.pixmap(m.get("cat") or img.get("cat", "char"), m.get("replace", ""))
            if new_pm is not None:
                it.set_diff_pixmap(new_pm)
            anim = QVariantAnimation(self)
            anim.setDuration(dur)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.InOutSine)
            anim.valueChanged.connect(lambda t, it=it: it.set_diff_opacity(float(t)))
            anim.finished.connect(lambda it=it, done=done: (it.set_diff_opacity(1.0), done()))
            self._anims.append(anim)
            anim.start()
            return
        if kind == "隐藏":
            start = it.opacity()
            to_op = float(m.get("to_op", 0.0))
            anim = QVariantAnimation(self)
            anim.setDuration(dur)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.valueChanged.connect(
                lambda t, it=it, s=start, o=to_op: it.setOpacity(s + (o - s) * t))
            anim.finished.connect(lambda it=it, o=to_op, done=done: (
                it.setVisible(o > 0.02), done()))
            self._anims.append(anim)
            anim.start()
            return
        # 变化：插值 x/y/w/h/rot
        start = it.state()
        to = m.get("to") or start
        anim = QVariantAnimation(self)
        anim.setDuration(dur)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.InOutCubic)

        def on_val(t, it=it, s=start, to=to):
            st = {k: s[k] + (to.get(k, s[k]) - s[k]) * t for k in ("x", "y", "w", "h")}
            st["rot"] = s.get("rot", 0.0) + (to.get("rot", s.get("rot", 0.0))
                                              - s.get("rot", 0.0)) * t
            st["opacity"] = it.opacity()
            it.apply(st)
        anim.valueChanged.connect(on_val)
        anim.finished.connect(done)
        self._anims.append(anim)
        anim.start()

    def _sfx(self, name):
        if self.audio is not None:
            for cat in ("sfx", "click"):
                p = self.assets.path(cat, name)
                if p.exists():
                    self.audio.play_sfx(p)
                    return

    def skip(self):
        """快进：把每张图直接摆到全部运动的末状态。"""
        if not self._anims:
            return
        stage_imgs = getattr(self, "_stage_imgs", None)
        self._kill_anims()
        if stage_imgs:
            for i, img in enumerate(stage_imgs):
                uid = f"{img.get('cat', 'char')}/{img.get('asset', '')}#{i}"
                it = self._items.get(uid)
                if it is None:
                    continue
                st = {"x": img["x"], "y": img["y"], "w": img["w"], "h": img["h"],
                      "rot": img.get("rot", 0.0),
                      "opacity": img.get("opacity", 1.0)}
                for m in img.get("motions") or []:
                    if m.get("kind") == "变化":
                        to = m.get("to") or {}
                        for k in ("x", "y", "w", "h"):
                            if k in to:
                                st[k] = to[k]
                        if "rot" in to:
                            st["rot"] = to["rot"]
                        if "rot" in to:
                            st["rot"] = to["rot"]
                    elif m.get("kind") == "隐藏":
                        st["opacity"] = float(m.get("to_op", 0.0))
                    elif m.get("kind") == "差分":
                        new_pm = self.assets.pixmap(m.get("cat") or img.get("cat", "char"), m.get("replace", ""))
                        if new_pm is not None:
                            it.set_diff_pixmap(new_pm)
                            it.set_diff_opacity(1.0)   # 快进：直接 2 号实、1 号透明
                it.setVisible(st["opacity"] > 0.02)
                it.apply(st)
        self._pending = 0
        self._finish()

    def _one_done(self):
        self._pending -= 1
        if self._pending <= 0:
            self._finish()

    def _finish(self):
        cb, self._on_done = self._on_done, None
        # 不清 _stage_imgs：loop 运动启动即 finish（不阻塞段落），
        # 但 skip() 仍需要舞台数据把图片摆到末状态；数据随 play()/clear() 重置。
        if cb:
            cb()

    def _kill_anims(self):
        for a in self._anims:
            try:
                a.stop()
            except Exception:
                pass
            a.deleteLater()
        self._anims = []
        self._pending = 0


class Typer(QObject):
    """打字机：逐字上屏，速度由设置/段落自定义（0-100）映射。"""

    done = Signal()

    def __init__(self, text_item: QGraphicsTextItem, parent=None):
        super().__init__(parent)
        self._item = text_item
        self._full = ""
        self._shown = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    @staticmethod
    def interval_ms(speed):
        return max(18, int(280 - 2.4 * max(0, min(100, speed))))

    def start(self, text, speed, font_px, color=TEXT_MAIN):
        self._full = text or ""
        self._shown = 0
        self._speed = max(0, min(100, speed))
        f = QFont(FONT_UI)
        f.setPixelSize(font_px)
        self._item.setFont(f)
        self._item.setDefaultTextColor(QColor(color))
        self._item.setPlainText("")
        self._timer.start(self.interval_ms(speed))

    def set_speed(self, speed):
        """打字途中变速（2 倍速切换即时生效，不打断已上屏的文字）。"""
        self._speed = max(0, min(100, speed))
        if self._timer.isActive():
            self._timer.setInterval(self.interval_ms(self._speed))

    def _tick(self):
        if self._shown >= len(self._full):
            self._timer.stop()
            self.done.emit()
            return
        self._shown += 1
        self._item.setPlainText(self._full[:self._shown])
        if self._shown >= len(self._full):
            self._timer.stop()
            self.done.emit()

    def finish(self):
        self._timer.stop()
        self._shown = len(self._full)
        self._item.setPlainText(self._full)
        self.done.emit()

    def is_done(self):
        return self._shown >= len(self._full)

    def set_item(self, item):
        """打字目标切换到另一个文本图元（自定义对话框用）。"""
        self._item = item
