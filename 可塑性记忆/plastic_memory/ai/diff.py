"""Difference sprites: one neutral base sheet, then expression variants.

Two-stage flow:

* stage 1 builds **one** neutral standing sheet — text-to-image when there is
  nothing to start from, image-to-image when the user already has a reference.
  The user confirms that sheet before anything else happens.
* stage 2 derives every expression from the confirmed sheet with image-to-image,
  describing only the face and hands — never the appearance. Text that repeats
  the appearance fights the reference image, and the character quietly changes
  hair colour or outfit between shots.
* Both stages lock the framing: reference crop, camera, subject scale and screen
  position stay put, so a 差分 never changes size between expressions.

Naming follows the convention the asset catalog already understands:
``角色_表情.png`` / ``角色_半身_表情.png`` — which is what lets the director pick
``expr:<表情>`` without any further wiring.
"""

MAX_DIFFS = 12

# 中性基准：这两段是「先出站立无表情参考图」的全部要求。
NEUTRAL_FACE = "中性表情：不笑、闭口、双眼自然睁开、不做任何表情"
NEUTRAL_BASE = "纯白背景，无文字，无水印"


def neutral_pose(bust=False):
    """基准图的姿态要求。全身图少了「双脚完整」就会被裁成膝盖以上。"""
    if bust:
        return f"半身像，胸口以上，肩线完整，双臂自然下垂，{NEUTRAL_FACE}"
    return f"站立，全身入镜，双脚完整，正面略侧，双臂自然下垂，{NEUTRAL_FACE}"

# 锁取景：有参考图时必须追加，否则每张差分的人物大小、位置都会漂。
FRAMING_LOCK = ("保持参考图的构图、裁切、机位、人物占比与画面位置不变；"
                "正锁定机位、固定视点与焦距；"
                "所有表情与手势变化都在原画幅内完成，不扩大取景、不重新构图")

# 差分只准动脸和手，其余一切保持参考图原样。
IDENTITY_LOCK = "保持原发色、发型、瞳色、服装与画风不变，不换装、不改变年龄与体型"

# 图生图重绘基准图时用：允许改姿态，但仍锁构图。
BASE_LOCK = ("保持参考图的构图、裁切与机位不变；"
             "正锁定机位、固定视点与焦距")

# 千问图像 3.0 支持 negative_prompt；通道不支持时会被忽略。
DIFF_NEGATIVE = ("换装、换发色、换发型、特写、半身裁切、多个人物、"
                 "坐姿、跪姿、躺姿、跳跃、奔跑、文字、水印、签名")

DEFAULT_EXPRESSIONS = ("平静", "微笑", "惊讶", "难过", "生气", "害羞")

_BAD_CHARS = '\\/:*?"<>|'


def safe_stem(text, fallback="AI素材"):
    """文件名安全的短名；与 workers 的同名实现保持同一规则。"""
    cleaned = "".join(ch for ch in str(text or "") if ch not in _BAD_CHARS).strip(" .")
    return cleaned[:40] or fallback


def normalize_expressions(values, limit=MAX_DIFFS):
    """去空、去重、保序、截断；接受 list/tuple/str。"""
    if isinstance(values, str):
        values = values.split("、")
    out, seen = [], set()
    for raw in values or ():
        name = str(raw or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(name)
        if len(out) >= limit:
            break
    return out


def expressions_from_card(card):
    """角色卡里的表情名；卡片缺表情时给一组通用表情。"""
    values = card.get("expressions") if isinstance(card, dict) else None
    return normalize_expressions(values) or list(DEFAULT_EXPRESSIONS)


def diff_asset_name(character, expression, bust=False):
    """差分入库名：角色_表情 / 角色_半身_表情（catalog 认得这个约定）。"""
    name = safe_stem(character, "角色")
    expr = safe_stem(expression, "")
    if not expr:
        return f"{name}_半身" if bust else name
    return f"{name}_{'半身_' if bust else ''}{expr}"


def style_bit(style):
    """画风片段；空风格表示「沿用原图风格」，此时一个字都不写。"""
    style = str(style or "").strip()
    return f"画风：{style}" if style else ""


def base_prompt(category, brief, style="日系赛璐璐", engine="text"):
    """stage 1：站立无表情基准图。

    engine="text" 时描述写全（没有参考图，外观只能靠文字）；
    engine="image" 时只写要改的地方，并就着参考图锁构图。
    """
    brief = (brief or "").strip()
    bust = category == "char_bust"
    head = "日系视觉小说角色半身像" if bust else "日系视觉小说角色全身立绘"
    bits = [head]
    if engine == "image":
        if brief:
            bits.append(brief)
        bits.append("改成站立、双臂自然下垂、中性表情（不笑、闭口、双眼自然睁开）")
        if bust:
            bits.append("保持半身取景，胸口以上，肩线完整")
        bits.append(BASE_LOCK)
        bits.append(NEUTRAL_BASE)
    else:
        if brief:
            bits.append(brief)
        bits.append(neutral_pose(bust))
        bits.append(NEUTRAL_BASE)
    bits.append(style_bit(style))
    return "；".join(bit for bit in bits if bit) + "。"


def diff_prompt(expression, extra="", style="日系赛璐璐", bust=False):
    """stage 2：只描述表情与手势，其余全部交给参考图。"""
    expression = str(expression or "").strip() or "平静"
    bits = [f"表情：{expression}"]
    if expression in ("开心", "微笑", "笑", "大笑", "害羞"):
        bits.append("眉眼与嘴角随之变化，双眼自然睁开")
    elif expression in ("生气", "愤怒", "不悦", "炸毛"):
        bits.append("眉毛压低、眼神变锐利，嘴形收紧")
    elif expression in ("难过", "伤心", "哭", "委屈"):
        bits.append("眉毛内侧上扬、眼神下垂，嘴角压低")
    elif expression in ("惊讶", "吃惊", "震惊"):
        bits.append("眉毛抬高、双眼睁大，嘴微张")
    elif expression in ("平静", "无表情", "冷静"):
        bits.append("表情收敛，不笑，闭口，双眼自然睁开")
    extra = str(extra or "").strip()
    if extra:
        bits.append(f"另外：{extra}")
    if bust:
        bits.append("半身像，胸口以上，肩线完整，头部与肩部比例与参考图一致")
    bits.append(FRAMING_LOCK)
    bits.append(IDENTITY_LOCK)
    bits.append(NEUTRAL_BASE)
    bits.append(style_bit(style))
    return "；".join(bit for bit in bits if bit) + "。"


def refine_prompt(instruction, style="", bust=False):
    """在**已经生成的那张差分**上继续修。

    与 diff_prompt 的区别：reference 是那张结果图本身，所以不再指定表情——
    用户这句话就是全部要求；身份与构图仍然锁住，免得改眉毛改成换衣服。
    """
    bits = [str(instruction or "").strip() or "保持原样不动"]
    if bust:
        bits.append("半身像，胸口以上，肩线完整")
    bits.append(FRAMING_LOCK)
    bits.append(IDENTITY_LOCK)
    bits.append(NEUTRAL_BASE)
    bits.append(style_bit(style))
    return "；".join(bit for bit in bits if bit) + "。"


def plan_diffs(character, expressions, extra="", style="日系赛璐璐", bust=False):
    """把表情列表编成一组差分任务（纯数据，方便单测与重试）。

    extra 可以是字符串（所有表情共用）或 {表情: 补充描述}——后者用于
    「某一两张单独加描述重绘」。
    """
    jobs = []
    for expression in normalize_expressions(expressions):
        own = extra.get(expression, "") if isinstance(extra, dict) else extra
        jobs.append({
            "expression": expression,
            "name": diff_asset_name(character, expression, bust),
            "prompt": diff_prompt(expression, own, style, bust),
        })
    return jobs
