"""Shared audio channels and volume control."""

from plastic_memory.qt import QAudioOutput, QMediaPlayer, QUrl, _HAS_AUDIO


class AudioBus:
    """三通道音频：BGM（循环）/ 人物音 / 音效池。

    音量随设置实时生效：游戏音量为总闸，人物音、背景音各自再乘一层。
    缺 QtMultimedia 时静默降级（所有播放为空操作，设置照常保存）。
    """

    def __init__(self, settings, parent=None):
        self.settings = settings
        self._bgm_url = None
        if not _HAS_AUDIO:
            self._bgm = self._voice = self._sfx = None
            return
        self._bgm = self._mk(parent, loops=True)
        self._voice = self._mk(parent)
        self._sfx = [self._mk(parent) for _ in range(3)]
        self.apply_volumes()

    def _mk(self, parent, loops=False):
        p = QMediaPlayer(parent)
        out = QAudioOutput(parent)
        p.setAudioOutput(out)
        if loops:
            try:
                p.setLoops(QMediaPlayer.Loops.Infinite)
            except AttributeError:
                p.setLoops(QMediaPlayer.Infinite)
        return p

    def _vol(self, channel):
        g = self.settings.get("vol_game", 70) / 100.0
        v = self.settings.get(channel, 70) / 100.0
        return max(0.0, min(1.0, g * v))

    def apply_volumes(self):
        if not _HAS_AUDIO:
            return
        self._bgm.audioOutput().setVolume(self._vol("vol_bgm"))
        self._voice.audioOutput().setVolume(self._vol("vol_voice"))
        sfx = max(0.0, min(1.0, self.settings.get("vol_game", 70) / 100.0))
        for p in self._sfx:
            p.audioOutput().setVolume(sfx)

    @staticmethod
    def _play(player, url):
        player.stop()
        player.setSource(url)
        player.play()

    def play_bgm(self, path):
        if not _HAS_AUDIO:
            return
        if not path:
            self.stop_bgm()
            return
        url = QUrl.fromLocalFile(str(path))
        if self._bgm_url == url:
            return
        self._bgm_url = url
        self._play(self._bgm, url)

    def stop_bgm(self):
        self._bgm_url = None
        if _HAS_AUDIO:
            self._bgm.stop()

    def play_voice(self, path):
        if _HAS_AUDIO and path:
            self._play(self._voice, QUrl.fromLocalFile(str(path)))

    def play_sfx(self, path):
        if not (_HAS_AUDIO and path):
            return
        url = QUrl.fromLocalFile(str(path))
        try:
            for p in self._sfx:
                if p.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                    self._play(p, url)
                    return
        except Exception:
            pass
        self._play(self._sfx[0], url)

    def stop_all(self):
        self.stop_bgm()
        if _HAS_AUDIO:
            self._voice.stop()
            for p in self._sfx:
                p.stop()
