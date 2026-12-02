"""把画好的插画做成 B 站封面：裁 16:10、压暗左侧、竖排压标题。"""
import pathlib

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent / '封面'
ART = ROOT / 'art_raw.png'
YAHEI = r'C:\Windows\Fonts\msyhbd.ttc'

LINES = ('七秒', '工坊')
SUB = '用《可塑性记忆》做的教程游戏'
TAG = '教程  ·  从零做一部回忆'
CAST = '大肥鱼 · 阿橘 · 小柴'


def cover(size, out_name):
    w, h = size
    im = Image.open(ART).convert('RGB')
    tw = w / h
    if im.width / im.height > tw:      # 原图更宽 → 裁两边
        nw = int(im.height * tw)
        box = ((im.width - nw) // 2, 0, (im.width + nw) // 2, im.height)
    else:
        nh = int(im.width / tw)
        box = (0, (im.height - nh) // 2, im.width, (im.height + nh) // 2)
    im = im.crop(box).resize((w, h), Image.LANCZOS)

    # 左侧压暗：给字让路，向右逐渐放开
    shade = Image.new('L', (w, h), 0)
    d = ImageDraw.Draw(shade)
    edge = w * 0.55
    for x in range(int(edge)):
        t = max(0.0, 1 - x / edge)
        d.line([(x, 0), (x, h)], fill=int(230 * (t ** 1.15)))
    im = Image.composite(Image.new('RGB', (w, h), (5, 9, 20)), im, shade)

    # 底部压一点
    bot = Image.new('L', (w, h), 0)
    db = ImageDraw.Draw(bot)
    for y in range(int(h * 0.7), h):
        db.line([(0, y), (w, y)],
                fill=int(130 * (y - h * 0.7) / (h * 0.3)))
    im = Image.composite(Image.new('RGB', (w, h), (4, 6, 16)), im, bot)

    d = ImageDraw.Draw(im, 'RGBA')
    f_title = ImageFont.truetype(YAHEI, int(h * 0.175))
    f_sub = ImageFont.truetype(YAHEI, int(h * 0.048))
    f_tag = ImageFont.truetype(YAHEI, int(h * 0.032))
    f_cast = ImageFont.truetype(YAHEI, int(h * 0.026))

    x0 = int(w * 0.06)

    # 顶部标签
    tg_w = d.textlength(TAG, font=f_tag)
    px, py = int(h * 0.020), int(h * 0.012)
    ty = int(h * 0.075)
    d.rounded_rectangle(
        [x0, ty, x0 + tg_w + px * 2, ty + int(h * 0.032) + py * 2],
        radius=int(h * 0.020), fill=(10, 26, 48, 175),
        outline=(120, 200, 255, 205), width=2)
    d.text((x0 + px, ty + py), TAG, font=f_tag, fill=(190, 226, 255))

    # 竖排两行标题
    stroke = max(3, int(h * 0.0075))
    y = int(h * 0.185)
    for line in LINES:
        for dx in range(-stroke, stroke + 1, 2):
            for dy in range(-stroke, stroke + 1, 2):
                d.text((x0 + dx, y + dy), line, font=f_title, fill=(7, 14, 30))
        d.text((x0, y), line, font=f_title, fill=(255, 255, 255))
        y += int(h * 0.198)

    # 副标题
    d.text((x0 + 3, y + int(h * 0.012)), SUB, font=f_sub, fill=(184, 214, 255))

    # 右下署名
    cw = d.textlength(CAST, font=f_cast)
    d.text((w - cw - int(w * 0.04), h - int(h * 0.062)), CAST,
           font=f_cast, fill=(148, 176, 212))

    path = ROOT / out_name
    im.save(path, quality=93, subsampling=0)
    print(out_name, im.size, f'{path.stat().st_size/1024:.0f}KB')
    return path


cover((1920, 1200), '七秒工坊-封面-16x10.jpg')
cover((1920, 1080), '七秒工坊-封面-16x9.jpg')
cover((1146, 717), '七秒工坊-封面-B站上传.jpg')
