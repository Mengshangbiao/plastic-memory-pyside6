"""Project asset import, lookup, and image loading."""

from pathlib import Path
from typing import List, Optional, Tuple
import shutil

from plastic_memory.ai.cards import renamed_asset
from plastic_memory.constants import ASSET_CATS, AUDIO_CATS, AUDIO_EXTS, IMAGE_EXTS
from plastic_memory.qt import QImageReader, QPixmap, Qt


class AssetManager:
    """工程素材库：7 类素材入库（拖拽即可）、清点与定位。

    文件落在 <工程>/assets/<类别>/，工程移动/导出时随行。

    Attributes:
        project_path: 工程 project.json 的路径
        root: 素材根目录 <工程>/assets/
    """

    def __init__(self, project_path: Path) -> None:
        """初始化素材管理器。

        Args:
            project_path: 工程 project.json 文件路径
        """
        self.project_path = Path(project_path)
        self.root = self.project_path.parent / "assets"

    def dir(self, cat: str) -> Path:
        """获取指定类别的素材目录。

        Args:
            cat: 素材类别（bg/char/item/audio/voice/bgm/effect）

        Returns:
            素材类别目录路径
        """
        return self.root / cat

    def rename_character_files(self, old: str, new: str, cat: str = "char") -> List[Tuple[str, str]]:
        """把 ``旧名.png`` / ``旧名_*.png`` 改成新名字。

        目标重名的不动：宁可留一张孤儿图，也不覆盖已经画好、可能还被舞台
        引用的那张。

        Args:
            old: 旧角色名
            new: 新角色名
            cat: 素材类别，默认 "char"

        Returns:
            改名成功的文件列表 [(旧文件名, 新文件名)]
        """
        old = str(old or "").strip()
        new = str(new or "").strip()
        if not old or not new or old == new:
            return []
        d = self.dir(cat)
        if not d.exists():
            return []
        done = []
        for p in sorted(d.iterdir()):
            if not p.is_file():
                continue
            target_name = renamed_asset(p.name, old, new)
            if not target_name or target_name == p.name:
                continue
            target = d / target_name
            if target.exists():
                continue
            try:
                p.rename(target)
            except OSError:
                continue
            done.append((p.name, target_name))
        return done

    def list(self, cat: str) -> List[str]:
        """列出指定类别的所有素材文件名。

        Args:
            cat: 素材类别

        Returns:
            文件名列表（已排序）
        """
        d = self.dir(cat)
        if not d.exists():
            return []
        exts = AUDIO_EXTS if cat in AUDIO_CATS else IMAGE_EXTS
        return sorted(p.name for p in d.iterdir()
                      if p.is_file() and p.suffix.lower() in exts)

    def path(self, cat: str, name: str) -> Path:
        """获取素材文件的完整路径。

        Args:
            cat: 素材类别
            name: 文件名

        Returns:
            素材文件路径
        """
        return self.dir(cat) / name

    def pixmap(self, cat: str, name: str) -> Optional[QPixmap]:
        """加载素材为 QPixmap。

        Args:
            cat: 素材类别
            name: 文件名

        Returns:
            QPixmap 对象，加载失败返回 None
        """
        p = self.path(cat, name)
        if not name or not p.exists():
            return None
        # Read again after in-place image edits instead of reusing QPixmap's path cache.
        reader = QImageReader(str(p))
        reader.setAutoTransform(True)
        image = reader.read()
        return None if image.isNull() else QPixmap.fromImage(image)

    def thumbnail(self, cat: str, name: str, side: int = 300) -> Optional[QPixmap]:
        """加载素材缩略图（只解码到指定尺寸）。

        大图（6000+px 立绘）不会整张进内存，提升性能。

        Args:
            cat: 素材类别
            name: 文件名
            side: 缩略图最大边长，默认 300px

        Returns:
            缩略图 QPixmap，加载失败返回 None
        """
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

    def import_files(self, cat: str, files: List[Path]) -> Tuple[int, List[str], List[Path]]:
        """复制文件入库（自动改名避让重名）。

        Args:
            cat: 素材类别
            files: 要导入的文件路径列表

        Returns:
            (成功数, 跳过原因列表, 入库路径列表)
        """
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
            except (OSError, shutil.Error) as e:
                skipped.append(f"{f.name}：复制失败（{e}）")
        return ok, skipped, imported

    def remove(self, cat: str, name: str) -> bool:
        """删除指定素材文件。

        Args:
            cat: 素材类别
            name: 文件名

        Returns:
            True=删除成功，False=文件不存在或删除失败
        """
        p = self.path(cat, name)
        if p.exists():
            try:
                p.unlink()
                return True
            except OSError:
                return False
        return False

    @staticmethod
    def cat_label(cat: str) -> str:
        """获取素材类别的显示标签。

        Args:
            cat: 素材类别代码

        Returns:
            显示标签（如 "背景图" "角色图"）
        """
        return dict(ASSET_CATS).get(cat, cat)
