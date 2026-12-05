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
from plastic_memory.core.stage import _merge_prev_image, stage_button_action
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
from plastic_memory.runtime.appearance import (
    APPEAR_LABELS,
    EXIT_LABELS,
    appear_duration,
    exit_duration,
)
from plastic_memory.stage_text import draw_stage_text


def _stage_uid(img, i):
    """图元寻址键：图片用素材名，文字用 ref（同“同一张图”的身份语义）。"""
    ident = img.get("asset") or img.get("ref") or ""
    return f"{img.get('cat', 'char')}/{ident}#{i}"


class RuntimeImage(QGraphicsObject):
    """舞台上的一张运行时图片：可被动画驱动，也可配置按钮行为。

    apply(st) 的 st 含 x/y/w/h/rot/opacity；rot 为绕中心旋转角度（度，
    正＝顺时针），旋转不改变中心坐标。"""

    clicked = Signal()

    def __init__(self, pixmap, start_button=False, info=None):
        super().__init__()
        self._pm = pixmap
        self._rect = QRectF()
        self._rot = 0.0
        # 舞台文字（标题等）：没有 pixmap，绘制参数都在 info 里
        self._info = info or {}
        self._is_text = bool(self._info.get("is_text"))
        # 登录界面按钮（开幕）：文字 + 点击行为，可做运动
        self._is_button = bool(info and info.get("is_button"))
        self._btn_text = (info.get("text", "") if info else "") or "按钮"
        self._action = stage_button_action({"start_button": start_button, **(info or {})})
        self._start_button = self._action == "start"
        self._clickable = self._is_button or self._action != "none"
        self._hover = False
        self._pressed = False
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self.clicked.emit)
        # 差分 2 号附图（与原图关联的子图元）：切换时 1 号透明化、2 号变实
        self._diff_pm = None                 # 2 号附图的 pixmap
        self._diff_op = 0.0                   # 2 号透明度（0=原图在场）
        self._diff_key = None                # 当前差分的 (类别, 文件名)
        self._diff_from_pm = None            # 本次过渡起点；可以是上一张差分
        self._diff_rot0 = 0.0                 # 附图随主图旋转的基准
        self.setAcceptHoverEvents(True)
        if self._clickable:
            self.setCursor(Qt.PointingHandCursor)

    def set_pixmap(self, pm):
        self._pm = pm
        self.update()

    def set_diff_pixmap(self, pm, asset_key=None):
        """设定/清除 2 号附图素材（None=清除附图）。不动透明度。"""
        self._diff_pm = pm
        self._diff_key = asset_key if pm is not None else None
        self._diff_from_pm = None
        self.update()

    def begin_diff(self, pm, asset_key):
        """从已显示的表情开始过渡；相同差分保持不动。"""
        if self._diff_pm is not None and self._diff_key == asset_key and self._diff_op >= 1.0:
            return False
        previous = self._diff_pm if self._diff_pm is not None and self._diff_op >= 1.0 else self._pm
        self.set_diff_pixmap(pm, asset_key)
        self._diff_from_pm = previous
        self.set_diff_opacity(0.0)
        return True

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
        if self._is_text:
            # 舞台文字：真字体 + 描边/渐变/阴影（与编辑器同一种画法）
            r = self._rect
            if r.width() <= 0.01 or r.height() <= 0.01:
                return
            qp.save()
            if abs(self._rot) > 0.01:
                c = r.center()
                qp.translate(c)
                qp.rotate(self._rot)
                qp.translate(-c)
            draw_stage_text(qp, r, self._info)
            qp.restore()
            return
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
        # 过渡起点是上一张已显示的图，不能每次都退回基础立绘。
        base_op = 1.0 - self._diff_op
        previous = self._diff_from_pm if self._diff_from_pm is not None else self._pm
        if base_op > 0.01 and previous is not None:
            qp.setOpacity(base_op * self.opacity())
            qp.drawPixmap(self._rect, previous, previous.rect())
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
        if self._clickable \
                and e.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self._clickable and e.button() == Qt.MouseButton.LeftButton:
            pressed, self._pressed = self._pressed, False
            e.accept()
            if pressed and self.boundingRect().contains(e.pos()):
                self._click_timer.start(0)
            return
        super().mouseReleaseEvent(e)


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
        self._exits = []                 # [(动画, 图元)]：正在播退场动作、尚未移除的图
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
        self._kill_exits()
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
        self._kill_exits()
        retired = []
        for uid in list(self._items):
            it = self._items.pop(uid)
            self.scene.removeItem(it)
            retired.append(it)
        self._identity = {}
        self._retire(retired)

    def retain_images(self, images, instant_exit=False):
        """事件切换：只让新事件首段不再出现的图下场，保留同一角色的图元。

        与 clear_images 的区别是“按身份对账”，而不是先全部销毁再重建：
          · cat/asset（或文字 ref）相同的图继续复用同一个 RuntimeImage；
          · play() 会把它当作遗留图，不再重播 appear 淡入；
          · 首段没有的旧图按自己的 exit 预设播退场动作后下场
            （instant_exit=True 时立刻移除，供黑屏/快进使用）；
          · 保留图回到基础表情——新事件＝新场景，首段显式带
            diff_replace 的图会由 play() 重新落位。
        这样相邻事件共用的角色不会在节点切换时“消失再从 0 淡入”。
        """
        self._kill_anims()
        keep = {_stage_uid(img, 0).split("#")[0]
                for img in images
                if img.get("asset") or img.get("ref")}
        retired = []
        for uid, it in list(self._items.items()):
            leaving = uid.split("#")[0] not in keep
            # 已经淡出到不可见的图不算“还在场上”：重建后让它正常播出现动画。
            if leaving or it.opacity() <= 0.02:
                self._items.pop(uid, None)
                mode = (it._info or {}).get("exit") or "none"
                if leaving and not instant_exit and _qt_alive(it):
                    self._start_exit(it, mode)
                else:
                    self.scene.removeItem(it)
                    retired.append(it)
        for it in self._items.values():
            it.set_diff_pixmap(None)
            it.set_diff_opacity(0.0)
        self._identity = {}
        for uid, it in self._items.items():
            self._identity.setdefault(uid.split("#")[0], it)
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

    def play(self, stage, on_done=None, instant_appear=False):
        self._kill_anims()
        # 快速推进也让已经开始的差分落到目标表情，避免停在半透明中间帧。
        for it in self._items.values():
            if it._diff_pm is not None:
                it.set_diff_opacity(1.0)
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
            uid = _stage_uid(img, i)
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
                if pm is None and not img.get("is_button") and not img.get("is_text"):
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
            # 旧工程经常省略继承字段：同一图元继续保留当前表情。
            # 显式空值才表示回到基础图，新场景的图元本身就是基础状态。
            if "diff_replace" in img:
                name = img.get("diff_replace") or ""
                cat = img.get("diff_cat") or img.get("cat", "char")
                diff_pm = self.assets.pixmap(cat, name) if name else None
                if not name or diff_pm is not None:
                    it.set_diff_pixmap(diff_pm, (cat, name))
                    it.set_diff_opacity(1.0 if diff_pm is not None else 0.0)
            motions = img.get("motions") or []
            appear = img.get("appear") or "none"
            # 出现动画只对「新上场」的图播一次（人物图/背景图/物品图都算：
            # 图首次上场＝一次动作；遗留图推进不重播，换事件清场后重播）
            if not already_on and not instant_appear and appear in APPEAR_LABELS and appear != "none":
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

    def _start_exit(self, it, mode):
        """让图元按 exit 预设退场，播完再真正移除。"""
        dur = exit_duration(mode)
        if mode not in EXIT_LABELS or dur <= 0:
            self.scene.removeItem(it)
            self._retire([it])
            return
        base = dict(it.state())
        target = dict(base)
        if mode == "fade_out":
            target["opacity"] = 0.0
        elif mode == "fly_left_out":
            target["x"] = base["x"] - 320.0
        elif mode == "fly_right_out":
            target["x"] = base["x"] + 320.0
        elif mode == "fly_up_out":
            target["y"] = base["y"] - 200.0
        elif mode == "fly_down_out":
            target["y"] = base["y"] + 200.0
        elif mode == "zoom_out":
            target["w"] = base["w"] * 0.55
            target["h"] = base["h"] * 0.55
            target["opacity"] = 0.0
        anim = QVariantAnimation(self)
        anim.setDuration(dur)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.InOutCubic)

        def apply_t(t):
            if not _qt_alive(it):
                return
            st = dict(base)
            for key in ("x", "y", "w", "h", "rot", "opacity"):
                st[key] = base.get(key, 0.0) + (target.get(key, 0.0) - base.get(key, 0.0)) * t
            it.apply(st)

        def finished():
            self._exits = [(a, i) for a, i in self._exits if a is not anim]
            anim.deleteLater()
            if not _qt_alive(it):
                return
            if it.scene() is self.scene:
                self.scene.removeItem(it)
            it.setVisible(False)
            self._retire([it])

        anim.valueChanged.connect(lambda v: apply_t(float(v)))
        anim.finished.connect(finished)
        self._exits.append((anim, it))
        anim.start()

    def _kill_exits(self):
        """立即结束所有退场动画并移除图元（清场/快进用）。"""
        pairs, self._exits = self._exits, []
        for anim, it in pairs:
            try:
                anim.stop()
            except Exception:
                pass
            anim.deleteLater()
            if _qt_alive(it):
                if it.scene() is self.scene:
                    self.scene.removeItem(it)
                it.setVisible(False)
                self._retire([it])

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
            rel = m.get("rel")
            if rel:
                # 简单动作：以运动开始时的位置为基准做相对位移/缩放，
                # 这样它可以接在任意手编运动之后，不会跳回编辑锚点。
                to = dict(s_pos)
                for k in ("x", "y", "rot"):
                    to[k] = s_pos.get(k, 0.0) + float(rel.get(k, 0.0))
                to["w"] = s_pos.get("w", 100.0) * float(rel.get("sw", 1.0))
                to["h"] = s_pos.get("h", 100.0) * float(rel.get("sh", 1.0))
            else:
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
            key = (m.get("cat") or img.get("cat", "char"), m.get("replace", ""))
            new_pm = self.assets.pixmap(*key)
            changing = new_pm is not None and it.begin_diff(new_pm, key)
            anim = QVariantAnimation(self)
            anim.setDuration(dur)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.InOutSine)
            if changing:
                anim.valueChanged.connect(lambda t, it=it: it.set_diff_opacity(float(t)))
            # 相同或缺失的差分不改画面，但保留该运动的时长和后续动作时序。
            def finish_diff():
                if changing:
                    it.set_diff_opacity(1.0)
                done()
            anim.finished.connect(finish_diff)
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
        self._kill_exits()
        if not self._anims:
            return
        stage_imgs = getattr(self, "_stage_imgs", None)
        self._kill_anims()
        if stage_imgs:
            for i, img in enumerate(stage_imgs):
                uid = _stage_uid(img, i)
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
                        key = (m.get("cat") or img.get("cat", "char"), m.get("replace", ""))
                        new_pm = self.assets.pixmap(*key)
                        if new_pm is not None:
                            it.set_diff_pixmap(new_pm, key)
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
        """速度 0-100 → 每字毫秒数。

        二次曲线：中段提速明显，拉满时几乎瞬显。
        旧版是 280-2.4*v 的直线，默认 50 要 160ms 一个字（约 6 字/秒，慢得发指），
        就算拉到 100 也还有 40ms；现在 50 约 66ms、70 约 29ms、100 是 8ms。
        """
        s = max(0, min(100, int(speed)))
        return max(8, int(round(8 + 232 * ((100 - s) / 100.0) ** 2)))

    def start(self, text, speed, font_px, color=TEXT_MAIN):
        self._full = text or ""
        self._shown = 0
        self._speed = max(0, min(100, speed))
        f = QFont(FONT_UI)
        f.setPixelSize(font_px)
        self._item.setFont(f)
        self._item.setDefaultTextColor(QColor(color))
        self._item.setPlainText("")
        if self._speed >= 100:
            self.finish()          # 拉满 = 整段直接上屏，不再一个字一个字蹦
            return
        self._timer.start(self.interval_ms(speed))

    def set_speed(self, speed):
        """打字途中变速（2 倍速切换即时生效，不打断已上屏的文字）。"""
        self._speed = max(0, min(100, speed))
        if self._speed >= 100:
            self.finish()          # 途中拉到满速也直接补全
            return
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

    def stop(self):
        """Cancel pending typing when leaving the current playback session."""
        self._timer.stop()

    def is_done(self):
        return self._shown >= len(self._full)

    def set_item(self, item):
        """打字目标切换到另一个文本图元（自定义对话框用）。"""
        self._item = item
