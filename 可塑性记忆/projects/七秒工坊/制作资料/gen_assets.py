"""七秒工坊 · 素材批量生成（复用《可塑性记忆》自带的画师通道与差分提示词）。

用法：python gen_assets.py [--only 名字片段]
生成物直接落进上级工程目录的 assets/char 和 assets/bg，文件名遵守
「角色_表情」约定，编辑器素材架能直接认。
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

from plastic_memory.ai.client import generate_images          # noqa: E402
from plastic_memory.ai.diff import base_prompt, diff_prompt   # noqa: E402

SETTINGS = json.load(open(pathlib.Path(__file__).resolve().parents[3] / 'settings.json', encoding='utf-8'))
PROJ = pathlib.Path(__file__).resolve().parents[1] / 'assets'
CHAR = PROJ / 'char'
BG = PROJ / 'bg'

FISH = CHAR / '大肥鱼_平静.png'
CAT = CHAR / '阿橘_平静.png'
DOG = CHAR / '小柴_平静.png'

CHAR_SIZE = '928x1664'
BG_SIZE = '1664x928'

# 画风留空 = 「沿用原图」：diff.py 里 style_bit('') 一个字都不写。
STYLE = ''

CAT_BRIEF = (
    '把角色换成猫娘：橘白虎斑纹的披肩短发，头顶一对橘色猫耳，绿色竖瞳，'
    '橘白配色的女仆裙，白围裙上绣着一条小鱼干，腰后一条橘色长尾巴，'
    '气质傲娇；其余一切（画风、比例、构图、光线、背景处理）保持不变'
)
DOG_BRIEF = (
    '把角色换成柴犬娘：浅棕与白色相间的绒毛短发，下垂的三角形狗耳，琥珀色圆眼，'
    '白棕配色的工装围裙，胸前口袋插着一把小扳手，身后一条卷成圈的柴犬尾巴，'
    '气质憨直；其余一切（画风、比例、构图、光线、背景处理）保持不变'
)

EXPRESSIONS = ['微笑', '惊讶', '生气']

JOBS = []


def add(path, prompt, size, refs=(), matte=False):
    JOBS.append({'path': path, 'prompt': prompt, 'size': size,
                 'refs': tuple(refs), 'matte': matte})


# 大肥鱼：基准立绘已经在编辑器里生成好了，这里只补差分
for expr in EXPRESSIONS:
    add(CHAR / f'大肥鱼_{expr}.png', diff_prompt(expr, style=STYLE),
        CHAR_SIZE, [FISH], True)

# 猫娘 / 狗娘：先用图生图从大肥鱼基准图换人（锁画风与构图），再出各自差分
add(CAT, base_prompt('char_full', CAT_BRIEF, style=STYLE, engine='image'),
    CHAR_SIZE, [FISH], True)
add(DOG, base_prompt('char_full', DOG_BRIEF, style=STYLE, engine='image'),
    CHAR_SIZE, [FISH], True)
for expr in EXPRESSIONS:
    add(CHAR / f'阿橘_{expr}.png', diff_prompt(expr, style=STYLE),
        CHAR_SIZE, [CAT], True)
    add(CHAR / f'小柴_{expr}.png', diff_prompt(expr, style=STYLE),
        CHAR_SIZE, [DOG], True)

# 背景
add(BG / '工坊.png',
    '日系动画背景，海边玻璃工坊内景，木地板、一整面发光的鱼缸墙、'
    '工作台上散落分镜草稿与颜料罐，暖色台灯光，无人，横构图，画面下方留出角色站位',
    BG_SIZE)
add(BG / '舞台.png',
    '日系动画背景，深蓝色剧场舞台，一束聚光灯打在中央，暗红幕布与木质地板反光，'
    '无人，横构图',
    BG_SIZE)
add(BG / '栈道.png',
    '日系动画背景，夜晚海边木栈道，远处灯塔与星空，海面倒影，无人，横构图',
    BG_SIZE)


def main():
    CHAR.mkdir(parents=True, exist_ok=True)
    BG.mkdir(parents=True, exist_ok=True)
    only = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == '--only' else ''
    if not FISH.is_file():
        print('缺少基准图', FISH, flush=True)
        return 2
    failed = []
    for job in JOBS:
        path = job['path']
        if only and only not in path.stem:
            continue
        if path.is_file() and path.stat().st_size > 10000:
            print('skip', path.name, flush=True)
            continue
        for ref in job['refs']:
            if not ref.is_file():
                print('ref missing, skip', path.name, ref.name, flush=True)
                path = None
                break
        if path is None:
            continue
        print('gen', path.name, flush=True)
        try:
            images = generate_images(SETTINGS, job['prompt'], size=job['size'],
                                     n=1, references=job['refs'], timeout=300)
        except Exception as exc:                     # noqa: BLE001
            print('  FAIL', type(exc).__name__, exc, flush=True)
            failed.append(path.name)
            continue
        if not images:
            print('  FAIL 没有返回图片', flush=True)
            failed.append(path.name)
            continue
        path.write_bytes(images[0])
        if job['matte']:
            try:
                from plastic_memory.services.matting import matte_image_file
                matte_image_file(path)
                print('  matte ok', flush=True)
            except Exception as exc:                 # noqa: BLE001
                print('  matte FAIL', exc, flush=True)
        print('  ok', path.name, path.stat().st_size, flush=True)
    print('DONE failed=%d %s' % (len(failed), ','.join(failed)), flush=True)
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
