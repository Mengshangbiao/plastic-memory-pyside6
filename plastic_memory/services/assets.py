"""Project asset import, lookup, and image loading."""

from pathlib import Path
import shutil

from plastic_memory.constants import ASSET_CATS, AUDIO_CATS, AUDIO_EXTS, IMAGE_EXTS
from plastic_memory.qt import QImageReader, QPixmap, Qt


class AssetManager:
    """工程素材库：7 类素材入库（拖拽即可）、清点与定位。

    文件落在 <工程>/assets/<类别>/，工程移动/导出时随行。
    """

    def __init__(self, project_path: Path):
        self.project_path = Path(project_path)
        self.root = self.project_path.parent / "assets"

    def dir(self, cat):
        return self.root / cat

    def list(self, cat):
        d = self.dir(cat)
        if not d.exists():
            return []
        exts = AUDIO_EXTS if cat in AUDIO_CATS else IMAGE_EXTS
        return sorted(p.name for p in d.iterdir()
                      if p.is_file() and p.suffix.lower() in exts)

    def path(self, cat, name):
        return self.dir(cat) / name

    def pixmap(self, cat, name):
        p = self.path(cat, name)
        if not name or not p.exists():
            return None
        pm = QPixmap(str(p))
        return None if pm.isNull() else pm

    def thumbnail(self, cat, name, side=300):
        """只解码到缩略图尺寸：大图（6000+px 立绘）不会整张进内存。"""
        p = self.path(cat, name)
        if not name or not p.exists():
            return None
        reader = QImageReader(str(p))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and max(size.width(), size.height()) > side:
            reader.setScaledSize(size.scaled(
                side, side, Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
        return None if image.isNull() else QPixmap.fromImage(image)

    def import_files(self, cat, files):
        """复制入库（自动改名避让重名），返回 (成功数, 跳过原因列表, 入库路径)。"""
        d = self.dir(cat)
        d.mkdir(parents=True, exist_ok=True)
        ok, skipped, imported = 0, [], []
        for f in files:
            f = Path(f)
            if not f.is_file():
                skipped.append(f"{f.name}：不是文件")
                continue
            want_audio = cat in AUDIO_CATS
            ext = f.suffix.lower()
            if want_audio and ext not in AUDIO_EXTS:
                skipped.append(f"{f.name}：不是音频文件")
                continue
            if (not want_audio) and ext not in IMAGE_EXTS:
                skipped.append(f"{f.name}：不是图片文件")
                continue
            dst = d / f.name
            i = 2
            while dst.exists():
                dst = d / f"{f.stem} ({i}){f.suffix}"
                i += 1
            try:
                shutil.copy2(str(f), str(dst))
                ok += 1
                imported.append(dst)
            except Exception:
                skipped.append(f"{f.name}：复制失败")
        return ok, skipped, imported

    def remove(self, cat, name):
        p = self.path(cat, name)
        if p.exists():
            try:
                p.unlink()
                return True
            except Exception:
                return False
        return False

    @staticmethod
    def cat_label(cat):
        return dict(ASSET_CATS).get(cat, cat)
