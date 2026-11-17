"""Application settings and AI role configuration."""

from plastic_memory.ai.config import (
    AI_PROVIDERS,
    AI_ROLES,
    AI_ROLE_DEFAULT_PROVIDER,
    AI_ROLE_ORDER,
    ai_role_cfg,
    ai_role_provider_conf,
    ai_role_provider_table,
)
from plastic_memory.constants import CHAMPAGNE, FONT_MONO, FONT_UI, PANEL, TEXT_MAIN
from plastic_memory.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    Qt,
)
from plastic_memory.services.storage import save_settings


class SettingsDialog(QDialog):
    def __init__(self, parent, settings, player_mode=False):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.settings = settings
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 22, 28, 18)
        lay.setSpacing(12)

        def row(name, key, lo=0, hi=100):
            h = QHBoxLayout()
            lab = QLabel(name)
            lab.setFixedWidth(96)
            lab.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:13px; color:{TEXT_MAIN};")
            sl = QSlider(Qt.Horizontal)
            sl.setRange(lo, hi)
            sl.setValue(int(settings.get(key, 70)))
            val = QLabel(f"{sl.value()}")
            val.setFixedWidth(34)
            val.setStyleSheet(f"font-family:'{FONT_MONO}'; font-size:12px; color:#969CA4;")
            sl.valueChanged.connect(lambda v: val.setText(str(v)))
            h.addWidget(lab); h.addWidget(sl, 1); h.addWidget(val)
            lay.addLayout(h)
            return sl

        self._vol_game = row("游戏音量", "vol_game")
        self._vol_voice = row("人物音量", "vol_voice")
        self._vol_bgm = row("背景音量", "vol_bgm")
        self._text_speed = row("文字速度", "text_speed")
        note = QLabel("三项音量与文字速度在游玩时实时生效：游戏音量是总闸，"
                      "人物音/背景音各自再乘一层。")
        note.setWordWrap(True)
        note.setStyleSheet("font-family:'{f}'; font-size:11px; color:#5C636B;".format(f=FONT_UI))
        lay.addWidget(note)

        self._fullscreen = QCheckBox("全屏显示")
        self._fullscreen.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:13px; color:{TEXT_MAIN};")
        self._fullscreen.setChecked(bool(settings.get("fullscreen", False)))
        self._fullscreen.toggled.connect(self._apply_fullscreen)
        lay.addWidget(self._fullscreen)
        lay.addSpacing(6)

        # AI 工作台：编剧 / 导演 / 画师，三个角色各一条通道、各一把 Key
        ai_from = lay.count()          # 播放器模式从这里往后全部隐藏
        ai_head = QLabel("AI 工作台 · 三个角色")
        ai_head.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:13px; font-weight:700; color:{CHAMPAGNE};")
        lay.addWidget(ai_head)

        self._role_ui = {}
        self._role_keys = {}
        self._role_cur_prov = {}
        self._tabs = QTabWidget()
        self._tabs.setStyleSheet(
            f"QTabWidget::pane {{ background:{PANEL};"
            " border:1px solid rgba(255,255,255,0.10); border-radius:4px; }"
            "QTabWidget QStackedWidget { background:#101215; }"
            "QTabBar::tab { background:transparent; color:#969CA4; padding:6px 14px;"
            " font-family:'Microsoft YaHei UI'; font-size:12px; }"
            "QTabBar::tab:selected { color:#E6E8EB; border-bottom:2px solid #5C8DFF; }")
        for _role in AI_ROLE_ORDER:
            self._tabs.addTab(self._build_role_tab(_role), AI_ROLES[_role]["tab"] + " AI")
        lay.addWidget(self._tabs)

        ai_note = QLabel("三把 Key 分开保存在你自己的 settings.json 里，不会上传别处；"
                         "某个角色不填也不影响其它功能。")
        ai_note.setWordWrap(True)
        ai_note.setStyleSheet("font-family:'{f}'; font-size:11px; color:#5C636B;".format(f=FONT_UI))
        lay.addWidget(ai_note)
        lay.addSpacing(6)

        box = QHBoxLayout()
        b_ok = QPushButton("保存")
        b_ok.setObjectName("btnPrimary")
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_ok.clicked.connect(self._save)
        b_cancel.clicked.connect(self.reject)
        box.addStretch(1); box.addWidget(b_cancel); box.addWidget(b_ok)
        lay.addLayout(box)

        if player_mode:
            # 玩家不需要看到 AI 通道配置；只留音量/文字速度/全屏
            SettingsDialog._hide_from(lay, ai_from)

    @staticmethod
    def _hide_from(lay, start):
        for i in range(start, lay.count()):
            it = lay.itemAt(i)
            w = it.widget()
            if w is not None:
                w.hide()
                for ch in w.findChildren(QWidget):   # 页签里的控件也要显式隐藏
                    ch.hide()
                continue
            sub = it.layout()
            if sub is not None:
                SettingsDialog._hide_from(sub, 0)

    def _build_role_tab(self, role):
        """一个 AI 角色一页：通道 / 地址 / 模型 / Key，各存各的。"""
        meta = AI_ROLES[role]
        table = ai_role_provider_table(role)
        cfg = ai_role_cfg(self.settings, role)
        page = QWidget()
        page.setObjectName("rolePage")
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        page.setStyleSheet("background-color: #101215;")
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 8)
        v.setSpacing(8)

        desc = QLabel(meta["desc"])
        desc.setWordWrap(True)
        desc.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
        v.addWidget(desc)

        def row(name, value, placeholder=""):
            h = QHBoxLayout()
            lab = QLabel(name)
            lab.setFixedWidth(72)
            lab.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_MAIN};")
            le = QLineEdit()
            le.setText(str(value or ""))
            le.setPlaceholderText(placeholder)
            h.addWidget(lab)
            h.addWidget(le, 1)
            v.addLayout(h)
            return le

        combo = QComboBox()
        for name, conf in table.items():
            combo.addItem(conf["label"], name)
        idx = combo.findData(cfg["provider"])
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        h_prov = QHBoxLayout()
        lab_prov = QLabel("通道")
        lab_prov.setFixedWidth(72)
        lab_prov.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_MAIN};")
        h_prov.addWidget(lab_prov)
        h_prov.addWidget(combo, 1)
        v.addLayout(h_prov)

        url = row("API 地址", cfg["base"])
        model = row("模型名", cfg["model"])
        key = row("API Key", cfg["key"], table[cfg["provider"]]["key_hint"])
        key.setEchoMode(QLineEdit.EchoMode.Password)

        note = QLabel("")
        note.setWordWrap(True)
        note.setStyleSheet("font-family:'{f}'; font-size:11px; color:#5C636B;".format(f=FONT_UI))
        v.addWidget(note)

        self._role_ui[role] = {"provider": combo, "url": url,
                               "model": model, "key": key, "note": note}
        self._role_keys[role] = dict(cfg.get("keys") or {})
        if role == "writer":
            # 老版本按通道分字段存的 Key，迁移进编剧角色的钥匙串
            for _name, _conf in AI_PROVIDERS.items():
                _k = str(self.settings.get(_conf["key_field"]) or "").strip()
                if _k:
                    self._role_keys[role].setdefault(_name, _k)
        if cfg.get("key"):
            self._role_keys[role][cfg["provider"]] = cfg["key"]
        self._role_cur_prov[role] = cfg["provider"]
        combo.currentIndexChanged.connect(
            lambda _i, r=role: self._on_role_provider(r))
        self._sync_role_note(role, cfg["provider"])

        if role == "writer":                 # 兼容旧测试/旧调用
            self._ai_provider = combo
            self._ai_url = url
            self._ai_model = model
            self._ai_key = key
            self._ai_note = note
        return page

    def _on_role_provider(self, role):
        """切换某个角色的通道：先存回旧 Key，再填新通道预设与 Key。"""
        ui = self._role_ui[role]
        old = self._role_cur_prov.get(role)
        if old:
            self._role_keys.setdefault(role, {})[old] = ui["key"].text().strip()
        new = ui["provider"].currentData() or AI_ROLE_DEFAULT_PROVIDER[role]
        conf = ai_role_provider_conf(role, new)
        if new not in ("custom", "custom_image"):
            ui["url"].setText(conf["base"])
            ui["model"].setText(conf["model"])
        ui["key"].setText(self._role_keys.get(role, {}).get(new, ""))
        ui["key"].setPlaceholderText(conf["key_hint"])
        self._role_cur_prov[role] = new
        self._sync_role_note(role, new)

    def _sync_role_note(self, role, provider):
        ui = self._role_ui[role]
        conf = ai_role_provider_conf(role, provider)
        ui["key"].setPlaceholderText(conf["key_hint"])
        if role == "director":
            if provider == "zhihu":
                ui["note"].setText(
                    "知乎直答也可当导演（提交演示用）：深度思考模型会返回思考过程，"
                    "每日 100 次免费额度。")
            elif provider == "deepseek":
                ui["note"].setText(
                    "导演默认 DeepSeek：JSON 模式输出分场/分镜，max_tokens 建议 8192。"
                    "Key 与编剧、画师分开保存。")
            else:
                ui["note"].setText(
                    "任意 OpenAI 兼容文本通道；地址填到 /chat/completions 之前。")
            return
        if role == "painter":
            if provider == "qwen":
                ui["note"].setText(
                    "千问：qwen-image 出图，qwen-image-edit 做差分；Key 是百炼的 "
                    "DASHSCOPE_API_KEY。生成后走 rembg 抠图再入库。")
            else:
                ui["note"].setText(
                    "任意图像 HTTP 接口：按「提交任务 → 轮询 → 下载」三步接入。")
            return
        if provider == "zhihu":
            ui["note"].setText(
                "知乎直答是本作的默认文本大脑：zhida-thinking-1p5 深度思考并返回思考过程，"
                "zhida-fast-1p5 回答更快。每日 100 次免费额度，北京时间 0 点重置。"
                f"到 {conf['console']} 申请 access_secret。")
        elif provider == "deepseek":
            ui["note"].setText(
                f"DeepSeek 通道：到 {conf['console']} 创建 sk- 开头的密钥。")
        else:
            ui["note"].setText(
                "自定义通道：填任意 OpenAI 兼容服务的地址与模型名，"
                "地址填到 /chat/completions 之前的那一段。")

    def _apply_fullscreen(self, on):
        win = self.window()
        if hasattr(win, "shell_apply_fullscreen"):
            win.shell_apply_fullscreen(on)

    def _save(self):
        roles = {}
        for role in AI_ROLE_ORDER:
            ui = self._role_ui[role]
            provider = ui["provider"].currentData() or AI_ROLE_DEFAULT_PROVIDER[role]
            conf = ai_role_provider_conf(role, provider)
            self._role_keys.setdefault(role, {})[provider] = ui["key"].text().strip()
            keys = {k: v for k, v in self._role_keys.get(role, {}).items() if v}
            roles[role] = {
                "provider": provider,
                "base": ui["url"].text().strip() or conf["base"],
                "model": ui["model"].text().strip() or conf["model"],
                "key": keys.get(provider, ""),
                "keys": keys,
            }
        writer = roles["writer"]
        pending = dict(self.settings)
        pending.update({
            "vol_game": self._vol_game.value(),
            "vol_voice": self._vol_voice.value(),
            "vol_bgm": self._vol_bgm.value(),
            "text_speed": self._text_speed.value(),
            "fullscreen": self._fullscreen.isChecked(),
            "ai_roles": roles,
            # 编剧角色兼容旧字段（旧工程/旧测试/外部脚本仍读这些）
            "ai_provider": writer["provider"],
            "ai_base_url": writer["base"],
            "ai_model": writer["model"],
            "ai_api_key": writer["key"],
        })
        # 各通道 Key 分字段落盘，切回来不用重填
        for _name, _conf in AI_PROVIDERS.items():
            pending[_conf["key_field"]] = writer["keys"].get(_name, "")
        try:
            save_settings(pending)
        except Exception as exc:
            QMessageBox.warning(
                self, "设置没有保存",
                f"设置文件没有写进去：{type(exc).__name__}：{exc}\n"
                "输入内容仍保留在窗口中，检查磁盘空间或写入权限后可以重试。")
            return
        self.settings.update(pending)
        win = self.window()
        if hasattr(win, "audio") and win.audio is not None:
            win.audio.apply_volumes()
        self.accept()
