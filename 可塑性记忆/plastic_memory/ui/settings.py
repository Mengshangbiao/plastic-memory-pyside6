"""Application settings: gameplay options, plus the editor's AI role config.

两层分开：
- PlayerSettingsDialog —— 游玩时的声音、文字速度、全屏，玩的人只看这个。
- SettingsDialog       —— 编辑器的设置，在播放设置之上再加 AI 工作台。
"""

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
from plastic_memory.runtime.stage import Typer
from plastic_memory.services.storage import save_settings


def text_speed_text(value):
    """滑条值 → 每秒打几个字；拉满就是整段直接上屏。"""
    if value >= 100:
        return "瞬间显示"
    return f"{1000.0 / Typer.interval_ms(value):.0f} 字/秒"


class PlayerSettingsDialog(QDialog):
    """游玩时的设置：声音、文字速度、全屏。

    编辑器的 AI 工作台不在这一层 —— 玩家不需要看见 API Key，
    要配 AI 的人从编辑器主界面进 SettingsDialog。
    """

    def __init__(self, parent, settings, title="游戏设置"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.settings = settings
        self.setMinimumWidth(520)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(28, 22, 28, 18)
        self.lay.setSpacing(12)
        self._build()

    # -- 基础部分：音量 / 文字速度 / 全屏 ----------------------------------
    def _row(self, name, key, lo=0, hi=100, default=70, fmt=None):
        h = QHBoxLayout()
        lab = QLabel(name)
        lab.setFixedWidth(96)
        lab.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:13px; color:{TEXT_MAIN};")
        sl = QSlider(Qt.Horizontal)
        sl.setRange(lo, hi)
        sl.setValue(int(self.settings.get(key, default)))
        val = QLabel(fmt(sl.value()) if fmt else f"{sl.value()}")
        val.setFixedWidth(72 if fmt else 34)
        val.setStyleSheet(f"font-family:'{FONT_MONO}'; font-size:12px; color:#969CA4;")
        sl.valueChanged.connect(lambda v: val.setText(fmt(v) if fmt else str(v)))
        h.addWidget(lab)
        h.addWidget(sl, 1)
        h.addWidget(val)
        self.lay.addLayout(h)
        return sl

    def _build(self):
        self._vol_game = self._row("游戏音量", "vol_game")
        self._vol_voice = self._row("人物音量", "vol_voice")
        self._vol_bgm = self._row("背景音量", "vol_bgm")
        self._text_speed = self._row("文字速度", "text_speed", fmt=text_speed_text)
        note = QLabel("三项音量与文字速度在游玩时实时生效：游戏音量是总闸，"
                      "人物音/背景音各自再乘一层。")
        note.setWordWrap(True)
        note.setStyleSheet("font-family:'{f}'; font-size:11px; color:#5C636B;".format(f=FONT_UI))
        self.lay.addWidget(note)

        self._fullscreen = QCheckBox("全屏显示")
        self._fullscreen.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:13px; color:{TEXT_MAIN};")
        self._fullscreen.setChecked(bool(self.settings.get("fullscreen", False)))
        self._fullscreen.toggled.connect(self._apply_fullscreen)
        self.lay.addWidget(self._fullscreen)
        self.lay.addSpacing(6)

        self._btn_row = QHBoxLayout()
        b_ok = QPushButton("保存")
        b_ok.setObjectName("btnPrimary")
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_ok.clicked.connect(self._save)
        b_cancel.clicked.connect(self.reject)
        self._btn_row.addStretch(1)
        self._btn_row.addWidget(b_cancel)
        self._btn_row.addWidget(b_ok)
        self.lay.addLayout(self._btn_row)

    def _apply_fullscreen(self, on):
        win = self.window()
        if hasattr(win, "shell_apply_fullscreen"):
            win.shell_apply_fullscreen(on)

    # -- 落盘 ---------------------------------------------------------------
    def _fields(self):
        return {
            "vol_game": self._vol_game.value(),
            "vol_voice": self._vol_voice.value(),
            "vol_bgm": self._vol_bgm.value(),
            "text_speed": self._text_speed.value(),
            "fullscreen": self._fullscreen.isChecked(),
        }

    def _more_fields(self):
        """子类往设置里追加的键（编辑器那层塞 AI 配置）。"""
        return {}

    def _save(self):
        pending = dict(self.settings)
        pending.update(self._fields())
        pending.update(self._more_fields())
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


class SettingsDialog(PlayerSettingsDialog):
    """编辑器的设置：播放设置 + AI 工作台（编剧 / 导演 / 画师各一条通道）。"""

    def __init__(self, parent, settings, player_mode=False):
        super().__init__(parent, settings, title="设置")
        if not player_mode:
            self._build_ai()

    # -- AI 工作台：三个角色各一条通道、各一把 Key --------------------------
    def _build_ai(self):
        lay = self.lay
        idx = lay.count() - 1                  # 插在「取消 / 保存」之前
        ai_head = QLabel("AI 工作台 · 三个角色")
        ai_head.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:13px; font-weight:700; color:{CHAMPAGNE};")
        lay.insertWidget(idx, ai_head)
        idx += 1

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
        lay.insertWidget(idx, self._tabs)
        idx += 1

        ai_note = QLabel("三把 Key 分开保存在你自己的 settings.json 里，不会上传别处；"
                         "某个角色不填也不影响其它功能。")
        ai_note.setWordWrap(True)
        ai_note.setStyleSheet("font-family:'{f}'; font-size:11px; color:#5C636B;".format(f=FONT_UI))
        lay.insertWidget(idx, ai_note)
        lay.insertSpacing(idx + 1, 6)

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

    # -- 落盘：AI 部分拼在播放设置后面 --------------------------------------
    def _more_fields(self):
        if not getattr(self, "_role_ui", None):
            return {}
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
        out = {
            "ai_roles": roles,
            # 编剧角色兼容旧字段（旧工程/旧测试/外部脚本仍读这些）
            "ai_provider": writer["provider"],
            "ai_base_url": writer["base"],
            "ai_model": writer["model"],
            "ai_api_key": writer["key"],
        }
        # 各通道 Key 分字段落盘，切回来不用重填
        for _name, _conf in AI_PROVIDERS.items():
            out[_conf["key_field"]] = writer["keys"].get(_name, "")
        return out
