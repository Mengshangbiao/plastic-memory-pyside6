# -*- coding: utf-8 -*-
"""批量配音：把整份剧情的台词按人物音色合成成 mp3，挂回段落。

为什么是「整个工程扫一遍」而不是「配当前这一页」：视觉小说里同一句台词常被
好几条分支复用，逐页点一遍很烦；整批扫还能顺手把「同一个人说同一句话」合并到
同一个文件上——重复台词只合成一次，素材库也不会堆一堆一模一样的 mp3。

为什么不覆盖手挂的音频：段落属性里可以手动给某一句话挂真人录音或特殊音效，
那是人工判断过的结果，批量工具默认绕开它们。
"""

from __future__ import annotations

from pathlib import Path

from plastic_memory.constants import NARRATOR
from plastic_memory.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    _qt_alive,
)

from plastic_memory.services import tts


def _lbl(text):
    lab = QLabel(text)
    lab.setStyleSheet("background:transparent;")
    return lab


class VoiceBatchDialog(QDialog):
    """扫全工程的台词，按角色卡音色批量合成，写回 ``seg["voice"]``。"""

    def __init__(self, parent, editor):
        super().__init__(parent)
        self.setWindowTitle("批量配音")
        self.setMinimumWidth(620)
        self.editor = editor
        self.model = getattr(editor, "model", None)
        self._worker = None
        self._jobs = []
        self._slots = []            # 序号 -> (节点 id, 段落下标)
        self._failures = 0
        self._first_error = ""
        self._build()
        self._refresh()

    # ------------------------------------------------------------------ 界面
    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)

        title = QLabel("批量配音")
        title.setStyleSheet("font-size:18px; font-weight:600; background:transparent;")
        lay.addWidget(title)

        hint = QLabel(
            "把剧情里的台词按人物音色合成成语音，挂回段落上——之后游戏里播的就是这些文件。\n"
            "同一句台词只合成一次；改过的台词会重新生成，没改的直接复用。")
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        lay.addWidget(hint)

        row = QHBoxLayout()
        row.addWidget(_lbl("旁白音色："))
        self._narrator = QComboBox()
        self._narrator.addItem("（不配旁白）", "")
        for voice in tts.PRESET_VOICES:
            self._narrator.addItem(voice["label"], voice["id"])
        self._narrator.setToolTip(
            "旁白没有角色卡，所以单独在这儿挑一个声音；不想要旁白配音就留空。")
        self._narrator.currentIndexChanged.connect(self._refresh)
        row.addWidget(self._narrator, 1)
        lay.addLayout(row)

        self._skip_ready = QCheckBox("跳过已经有配音的段落（保留手动挂的音频）")
        self._skip_ready.setChecked(True)
        self._skip_ready.toggled.connect(self._refresh)
        lay.addWidget(self._skip_ready)

        self._info = QLabel("")
        self._info.setWordWrap(True)
        self._info.setObjectName("hint")
        lay.addWidget(self._info)

        self._bar = QProgressBar()
        self._bar.setRange(0, 1)
        self._bar.setValue(0)
        self._bar.setTextVisible(False)
        self._bar.setVisible(False)          # 还没开始就别占一条空槽
        lay.addWidget(self._bar)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        lay.addWidget(self._status)

        lay.addStretch(1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self._b_start = QPushButton("开始配音")
        self._b_start.setObjectName("btnPrimary")
        self._b_start.setToolTip("逐句合成；中途可以停，已经配好的句子会留下。")
        self._b_start.clicked.connect(self._start)
        self._b_stop = QPushButton("停止")
        self._b_stop.setObjectName("btnGhost")
        self._b_stop.setEnabled(False)
        self._b_stop.clicked.connect(self._stop_clicked)
        self._b_close = QPushButton("关闭")
        self._b_close.setObjectName("btnGhost")
        self._b_close.clicked.connect(self.reject)
        btns.addWidget(self._b_start)
        btns.addWidget(self._b_stop)
        btns.addWidget(self._b_close)
        lay.addLayout(btns)

    # ------------------------------------------------------------------ 扫描
    def _voice_dir(self):
        assets = getattr(self.editor, "assets", None)
        if assets is not None:
            return Path(assets.dir("voice"))
        project = getattr(self.editor, "project_path", None)
        base = Path(project).parent if project else Path.cwd()
        return base / "assets" / "voice"

    def _collect(self):
        """重扫一遍：返回 (可配音的活, 统计)。"""
        self._slots = []
        jobs = []
        stats = {"total": 0, "have_voice": 0, "no_voice": 0, "narrator": 0}

        cards = {}
        for entry in getattr(self.model, "characters", []) or []:
            name = str(entry.get("name") or "").strip()
            if name:
                cards[name] = entry
        narrator = self._narrator.currentData() or ""
        skip = self._skip_ready.isChecked()

        for node_id, node in list((self.model.nodes if self.model else {}).items()):
            segs = node.get("segments") or []
            for i, seg in enumerate(segs):
                if not isinstance(seg, dict):
                    continue
                text = tts.clean_text(seg.get("text", ""))
                if not text:
                    continue                    # 空段/纯动作段，没有可读的字
                stats["total"] += 1
                who = str(seg.get("char") or NARRATOR).strip() or NARRATOR
                entry = cards.get(who) or {}
                existed = bool(str(seg.get("voice") or "").strip())
                if existed:
                    stats["have_voice"] += 1
                voice_id = str(entry.get("voice_id") or "").strip()
                rate = tts.clamp_knob(entry.get("voice_rate") or 0)
                pitch = tts.clamp_knob(entry.get("voice_pitch") or 0)
                if not voice_id and who == NARRATOR:
                    voice_id, rate, pitch = narrator, 0, 0
                if not voice_id:
                    if not existed and who != NARRATOR:
                        stats["no_voice"] += 1     # 旁白单独提示，不算"人物没音色"
                    elif who == NARRATOR and not narrator:
                        stats["bare_narrator"] = stats.get("bare_narrator", 0) + 1
                    continue
                if existed and skip:
                    continue
                if who == NARRATOR:
                    stats["narrator"] += 1
                jobs.append({
                    "index": len(jobs),
                    "name": tts.clip_filename(who, voice_id, text, rate, pitch),
                    "text": text,
                    "voice_id": voice_id,
                    "rate": rate,
                    "pitch": pitch,
                })
                self._slots.append((node_id, i))
        return jobs, stats

    def _refresh(self, *_args):
        if not self.model:
            self._b_start.setEnabled(False)
            self._info.setText("先打开一个工程。")
            return
        self._jobs, stats = self._collect()
        parts = [f"共 {stats['total']} 句台词"]
        if stats["have_voice"]:
            parts.append(f"已有配音 {stats['have_voice']} 句")
        if stats["no_voice"]:
            parts.append(f"还有 {stats['no_voice']} 句的人物没选音色")
        if stats.get("bare_narrator"):
            parts.append(f"旁白 {stats['bare_narrator']} 句没配（可在上面选）")
        if stats["narrator"]:
            parts.append(f"其中旁白 {stats['narrator']} 句")
        head = "，".join(parts) + "。"
        if self._jobs:
            self._info.setText(f"{head}\n这次会处理 {len(self._jobs)} 句。")
            self._b_start.setEnabled(True)
        else:
            self._info.setText(f"{head}\n没有需要配的句子。")
            self._b_start.setEnabled(False)
        if not self._worker:
            self._bar.setRange(0, max(1, len(self._jobs)))
            self._bar.setValue(0)

    # ------------------------------------------------------------------ 合成
    def _start(self):
        if not self.model:
            return
        if not tts.edge_tts_installed():
            QMessageBox.warning(
                self, "还没有语音引擎",
                "批量配音要用 edge-tts（微软的免费在线语音合成）。\n"
                "装一次就好，之后一直可用：\n\n"
                + tts.manual_command())
            return
        self._refresh()                  # 音色可能刚改过，重扫一遍
        if not self._jobs:
            return

        self._failures = 0
        self._first_error = ""
        self._bar.setVisible(True)
        self._bar.setRange(0, len(self._jobs))
        self._bar.setValue(0)
        self._b_start.setEnabled(False)
        self._b_stop.setEnabled(True)
        self._narrator.setEnabled(False)
        self._skip_ready.setEnabled(False)
        self._status.setText(f"正在合成… 0 / {len(self._jobs)}")

        worker = tts.BatchWorker(self._jobs, self._voice_dir())
        worker.item.connect(self._on_item)
        worker.progressed.connect(self._on_progress)
        worker.done.connect(self._on_done)
        self._worker = tts.start_worker(worker)

    def _stop_clicked(self):
        if self._worker is not None:
            self._worker.stop()
            self._b_stop.setEnabled(False)
            self._status.setText("正在停下…已经配好的句子会留下。")

    def _on_item(self, index, name, error):
        if not _qt_alive(self):
            return
        if error:
            self._failures += 1
            if not self._first_error:
                self._first_error = error
            return
        if not (0 <= index < len(self._slots)):
            return
        node_id, seg_i = self._slots[index]
        node = (self.model.nodes or {}).get(node_id) if self.model else None
        segs = (node or {}).get("segments") or []
        if 0 <= seg_i < len(segs) and isinstance(segs[seg_i], dict):
            segs[seg_i]["voice"] = name
            try:
                self.editor.mark_dirty()
            except Exception:            # noqa: BLE001 - 标记脏了不该影响配音
                pass

    def _on_progress(self, done, total):
        if not _qt_alive(self):
            return
        self._bar.setRange(0, max(1, total))
        self._bar.setValue(done)
        self._status.setText(f"正在合成… {done} / {total}")

    def _on_done(self, made, reused, failed):
        self._worker = None
        if not _qt_alive(self):
            return
        self._b_start.setEnabled(True)
        self._b_stop.setEnabled(False)
        self._narrator.setEnabled(True)
        self._skip_ready.setEnabled(True)

        parts = [f"新合成 {made} 句"]
        if reused:
            parts.append(f"复用 {reused} 句")
        if failed:
            parts.append(f"失败 {failed} 句")
        msg = "，".join(parts) + "。"
        if failed and self._first_error:
            msg += "\n第一个错误：" + self._first_error
        if made or reused:
            msg += "\n已经挂到段落上，记得保存工程。"
        self._status.setText(msg)
        # 重扫：配过的句子就不会再算进"要处理"里了
        saved = self._status.text()
        self._refresh()
        self._status.setText(saved)

    # ------------------------------------------------------------------ 收尾
    def _shutdown(self):
        worker = self._worker
        if worker is not None:
            worker.stop()
            self._worker = None

    def closeEvent(self, event):
        self._shutdown()
        super().closeEvent(event)

    def reject(self):
        self._shutdown()
        super().reject()
