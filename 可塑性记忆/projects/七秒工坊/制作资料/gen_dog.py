"""七秒工坊 · 重做小柴：上一版画成了「狗脸人身」，要的是柴犬娘（人脸的兽耳娘）。"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

from plastic_memory.ai.client import generate_images            # noqa: E402
from plastic_memory.ai.diff import base_prompt, diff_prompt     # noqa: E402

SETTINGS = json.load(open(pathlib.Path(__file__).resolve().parents[3] / 'settings.json', encoding='utf-8'))
CHAR = pathlib.Path(__file__).resolve().parents[1] / 'assets/char'
CAT = CHAR / '阿橘_平静.png'
DOG = CHAR / '小柴_平静.png'

BRIEF = (
    '把角色换成柴犬娘：她是一张人类女孩的脸（有鼻子有嘴唇的少女五官，'
    '不是狗的脸、不要狗的口鼻和狗的眼型），浅棕与白色相间的柔软短发，'
    '头顶一对下垂的三角形狗耳，琥珀色人类眼睛，白棕配色的工装围裙，'
    '胸前口袋插一把小扳手，身后一条卷成圈的柴犬尾巴，气质憨直有精神；'
    '其余一切（画风、比例、构图、光线、背景处理、裙摆十字绣边）保持不变'
)


def main():
    print('gen 小柴_平静 基准（以阿橘为风格锚）', flush=True)
    imgs = generate_images(SETTINGS, base_prompt('char_full', BRIEF, style='',
                                                engine='image'),
                           size='928x1664', n=1, references=[CAT], timeout=300)
    DOG.write_bytes(imgs[0])
    from plastic_memory.services.matting import matte_image_file
    matte_image_file(DOG)
    print('  基准 ok', flush=True)

    for expr in ('微笑', '惊讶', '生气', '难过'):
        path = CHAR / f'小柴_{expr}.png'
        print('gen', path.name, flush=True)
        imgs = generate_images(SETTINGS, diff_prompt(expr, style=''),
                               size='928x1664', n=1, references=[DOG],
                               timeout=300)
        path.write_bytes(imgs[0])
        matte_image_file(path)
        print('  ok', path.name, flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
