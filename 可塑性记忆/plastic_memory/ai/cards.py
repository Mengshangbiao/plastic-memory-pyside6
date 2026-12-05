"""Character cards: the appearance and motive fields shared by writer, director, painter.

A card is stored on the project's own ``characters`` list, so it travels with
``project.json`` and survives re-opening the project.  Old projects only carry
``{"name", "color"}`` — everything here tolerates missing or malformed fields.
"""

import re
import unicodedata

# 角色卡固定字段；顺序即编辑界面的显示顺序
CARD_FIELDS = ("role", "appearance", "want", "fear", "bottom_line", "style")

# 配音设定：voice_id 是内置预设音色的稳定 id，两个旋钮是语速／音调（-50…+50）。
# 单独列一组，是为了让「设定内容」和「怎么念」在数据上分得开。
VOICE_FIELDS = ("voice_id", "voice_rate", "voice_pitch")

DEFAULT_EXPRESSIONS = ("平静", "微笑", "惊讶", "难过", "生气")

# 故事线.md 里的中文字段名 → 角色卡字段
_SUB_KEYS = {
    "身份": "role", "职业": "role",
    "外观": "appearance", "形象": "appearance", "长相": "appearance", "穿着": "appearance",
    "想要": "want", "目标": "want", "欲望": "want",
    "怕": "fear", "害怕": "fear", "恐惧": "fear",
    "底线": "bottom_line", "不肯让": "bottom_line", "坚持": "bottom_line",
    "表情": "expressions", "表情表": "expressions",
    "画风": "style", "风格": "style",
}

_SPLIT_RE = re.compile(r"[、,，/／|｜;；]+")


def blank_card(name, color=""):
    """新建一张空卡（字段齐全，便于界面直接绑定）。"""
    card = {"name": str(name or "").strip(), "color": color}
    for field in CARD_FIELDS:
        card[field] = ""
    card["expressions"] = list(DEFAULT_EXPRESSIONS)
    card["aliases"] = []
    card["voice_id"] = ""
    card["voice_rate"] = 0
    card["voice_pitch"] = 0
    return card


def _as_int(value, default=0):
    """把工程里可能存成字符串/浮点的数值读成整数。"""
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def card_from_entry(entry):
    """把工程 ``characters`` 里的一条记录读成卡片；缺字段补空值。"""
    entry = dict(entry or {})
    card = blank_card(entry.get("name", ""), entry.get("color", ""))
    for field in CARD_FIELDS:
        card[field] = str(entry.get(field) or "").strip()
    card["voice_id"] = str(entry.get("voice_id") or "").strip()
    card["voice_rate"] = _as_int(entry.get("voice_rate"))
    card["voice_pitch"] = _as_int(entry.get("voice_pitch"))
    exprs = entry.get("expressions")
    if isinstance(exprs, (list, tuple)):
        parsed = [str(x).strip() for x in exprs if str(x).strip()]
    else:
        parsed = _split_expressions(str(exprs or ""))
    card["expressions"] = parsed
    card["aliases"] = card_aliases(entry)
    return card


def card_to_entry(card, base=None):
    """把卡片写回工程记录；保留 ``base`` 里的其它键（旧版本不认识的字段）。"""
    entry = dict(base or {})
    entry["name"] = str(card.get("name") or entry.get("name") or "").strip()
    color = str(card.get("color") or entry.get("color") or "").strip()
    if color:
        entry["color"] = color
    for field in CARD_FIELDS:
        entry[field] = str(card.get(field) or "").strip()
    # 配音设定只在卡片认识这些键时才写，旧调用方传进来的裸 dict 不会被清掉；
    # 默认值（空 id / 0）不落盘，老工程不会平白多出三个键。
    if "voice_id" in card:
        voice_id = str(card.get("voice_id") or "").strip()
        if voice_id:
            entry["voice_id"] = voice_id
        else:
            entry.pop("voice_id", None)
    for field in VOICE_FIELDS[1:]:
        if field not in card:
            continue
        value = _as_int(card.get(field))
        if value:
            entry[field] = value
        else:
            entry.pop(field, None)
    entry["expressions"] = [str(x).strip() for x in (card.get("expressions") or [])
                            if str(x).strip()]
    aliases = [str(x).strip() for x in card_aliases(card) if str(x).strip() != entry["name"]]
    if aliases:
        entry["aliases"] = aliases
    else:
        entry.pop("aliases", None)
    return entry


def card_aliases(card):
    """同一个人的其它写法（故事线里简写过的名字），读不到就给空列表。"""
    raw = (card or {}).get("aliases")
    if isinstance(raw, (list, tuple)):
        return [str(x).strip() for x in raw if str(x).strip()]
    return [x.strip() for x in _SPLIT_RE.split(str(raw or "")) if x.strip()]


def card_has_content(card):
    """有没有写过设定（只有名字不算）。"""
    if any(str(card.get(f) or "").strip() for f in CARD_FIELDS):
        return True
    return any(str(x).strip() for x in (card.get("expressions") or []))


def card_summary(card):
    """给界面看的多行摘要；没设定时给一句人话。"""
    lines = []
    role = str(card.get("role") or "").strip()
    appearance = str(card.get("appearance") or "").strip()
    if role:
        lines.append(f"身份：{role}")
    if appearance:
        lines.append(f"外观：{appearance}")
    want = str(card.get("want") or "").strip()
    fear = str(card.get("fear") or "").strip()
    line = str(card.get("bottom_line") or "").strip()
    if want or fear or line:
        lines.append(f"想要：{want or '—'}｜怕：{fear or '—'}｜底线：{line or '—'}")
    exprs = [str(x).strip() for x in (card.get("expressions") or []) if str(x).strip()]
    if exprs:
        lines.append("表情：" + " / ".join(exprs))
    style = str(card.get("style") or "").strip()
    if style:
        lines.append(f"画风：{style}")
    aliases = [a for a in card_aliases(card) if a != str(card.get("name") or "").strip()]
    if aliases:
        lines.append("别名：" + " / ".join(aliases))
    return "\n".join(lines) or "（还没有设定：补上外观、想要什么、怕什么，画师才有依据）"


def card_brief(card, expression="", extra=""):
    """拼成画师要的描述：外观在前，表情在中，额外要求在后。"""
    bits = []
    appearance = str(card.get("appearance") or "").strip()
    if appearance:
        bits.append(appearance)
    expression = str(expression or "").strip()
    if expression:
        bits.append(f"表情：{expression}")
    role = str(card.get("role") or "").strip()
    if role:
        bits.append(f"气质：{role}")
    style = str(card.get("style") or "").strip()
    if style:
        bits.append(f"画风：{style}")
    extra = str(extra or "").strip()
    if extra and extra not in bits:
        bits.append(extra)
    return "；".join(bits)


# -- 故事线.md 同步 ---------------------------------------------------------

def _split_expressions(text):
    out = []
    for part in _SPLIT_RE.split(text or ""):
        part = part.strip()
        if part and part not in out:
            out.append(part)
    return out


def _split_kv(body):
    """``外观：xxx`` → ("appearance", "xxx")；不是已知字段返回 ("", "")。"""
    for sep in ("：", ":"):
        if sep in body:
            key, value = body.split(sep, 1)
            field = _SUB_KEYS.get(key.strip())
            if field:
                return field, value.strip()
            return "", ""
    return "", ""


def _apply_field(card, field, value):
    if field == "expressions":
        card["expressions"] = _split_expressions(value)
        card["_expressions_stated"] = True       # 故事线里真写了表情，合并时以它为准
        return
    chunks = [c.strip() for c in re.split(r"[；;]", value) if c.strip()]
    if len(chunks) <= 1:
        old = str(card.get(field) or "").strip()
        card[field] = f"{old} {value.strip()}".strip() if old else value.strip()
        return
    head_done = False
    for chunk in chunks:
        sub_field, sub_value = _split_kv(chunk)
        if sub_field:
            _apply_field(card, sub_field, sub_value)
            head_done = True
            continue
        if not head_done:
            card[field] = chunk
            head_done = True
        else:
            card[field] = f"{card.get(field)}；{chunk}".strip("；")


def _split_name(body):
    for sep in ("｜", "|"):
        if sep in body:
            name, rest = body.split(sep, 1)
            rest = rest.strip()
            field, value = _split_kv(rest)
            if field in ("role",) and value:
                return name.strip(), value
            if field and value:
                return name.strip(), ""
            return name.strip(), rest
    for sep in ("：", ":"):
        if sep in body:
            name, rest = body.split(sep, 1)
            return name.strip(), rest.strip()
    return body.strip(), ""


def parse_cast_md(md):
    """从故事线.md 的「## 人物」块解析角色卡列表；格式不标准时尽量读。"""
    lines = (md or "").splitlines()
    start = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("## ") and "人物" in stripped[3:]:
            start = i + 1
            break
    if start is None:
        return []

    cards = []
    current = None
    for raw in lines[start:]:
        stripped = raw.strip()
        if stripped.startswith("## "):
            break
        if not stripped or stripped.startswith("#"):
            continue
        if not stripped.startswith(("-", "*")):
            continue
        body = stripped.lstrip("-*").strip()
        field, value = _split_kv(body)
        if field and current is not None:
            _apply_field(current, field, value)
            continue
        indented = raw[:1] in (" ", "\t")
        if indented and current is not None and "：" not in body.split("｜")[0]:
            # 缩进的续写行：接在上一个字段后面
            target = "appearance" if card_has_appearance(current) else "role"
            current[target] = f"{current[target]} {body}".strip()
            continue
        name, rest = _split_name(body)
        if not name or name == "人物":
            continue
        current = blank_card(name)
        current["role"] = rest
        # 故事线里不写声音：把声音字段摘掉，同步时就不会用空值覆盖已选的音色
        for field in VOICE_FIELDS:
            current.pop(field, None)
        cards.append(current)
    return cards


def card_has_appearance(card):
    return bool(str(card.get("appearance") or "").strip())


# -- 认人：同一个人的不同写法 ------------------------------------------------

def normalize_name(name):
    """比对用：全半角、空白、引号书名号都归一化，大小写不敏感。"""
    text = unicodedata.normalize("NFKC", str(name or ""))
    for ch in (" ", "\u3000", "\t", "\"", "'", "\u201c", "\u201d", "\u2018", "\u2019",
               "\u300a", "\u300b", "\u3008", "\u3009"):
        text = text.replace(ch, "")
    return text.casefold()


def name_variants(name):
    """一个名字可能对应的写法：全名 + 括号里的别名 + 括号外的本体。

    「大肥鱼（旧AI）」→ 全名、「旧AI」、「大肥鱼」。故事线经常把括号里的
    短名字当称呼用，必须认成同一个人，否则重修剧情会给同一个人再建一张空卡，
    旧卡连同已经画好的立绘、差分一起变成孤儿。
    """
    text = str(name or "").strip()
    out = [text]
    for open_ch, close_ch in (("(", ")"), ("（", "）")):
        if open_ch in text and close_ch in text:
            inner = text.split(open_ch, 1)[1].rsplit(close_ch, 1)[0].strip()
            outer = text.split(open_ch, 1)[0].strip()
            out.extend(x for x in (inner, outer) if x)
            break
    return list(dict.fromkeys(x for x in out if x))


def renamed_asset(filename, old, new):
    """改名后这张图该叫什么；不是「旧名字的图」就返回 None。

    舞台和导演都是按文件名找人的（``角色.png`` / ``角色_表情.png`` /
    ``角色_半身_表情.png``），所以改名时文件名必须跟着走，否则图全部变孤儿。
    只认「同名」和「同名 + 下划线」两种，避免 ``大肥鱼`` 改掉 ``大大肥鱼``。
    """
    name = str(filename or "")
    old = str(old or "").strip()
    new = str(new or "").strip()
    if not name or not old or not new or old == new:
        return None
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    tail = ""
    if stem == old:
        tail = ""
    elif stem.startswith(old + "_"):
        tail = stem[len(old):]
    else:
        return None
    return new + tail + ("." + ext if ext else "")


def match_character_name(name, characters):
    """在已有角色里找同一个人的名字；拿不准就返回空串。

    保守匹配，按优先级：完全同名 → 归一化同名 → 括号内外/别名互通。
    故意不做「互相包含」——「大肥鱼」是「大大肥鱼」的子串，一包含就认错人。
    命中多于一个候选时视为有歧义，宁可不合并也不乱并卡。
    """
    target = normalize_name(name)
    if not target:
        return ""
    for entry in characters or []:
        other = str((entry or {}).get("name") or "")
        if normalize_name(other) == target:
            return other

    wanted = {normalize_name(v) for v in name_variants(name)}
    hits = []
    for entry in characters or []:
        other = str((entry or {}).get("name") or "")
        if not other:
            continue
        pool = {normalize_name(v) for v in name_variants(other)}
        pool |= {normalize_name(v) for v in card_aliases(entry)}
        pool.discard("")
        if pool & wanted:
            hits.append(other)
    return hits[0] if len(hits) == 1 else ""


def merge_cast_into_model(model, cards):
    """把解析出的卡片写进工程的 characters 列表。

    返回 ``(added, updated, merged)``：新增的角色名、有变化的角色名，以及
    ``{故事线里的写法: 实际落到的角色名}``——重修剧情时同一个人换个写法，
    这里会并回原来那张卡，而不是再建一张名字不同的空卡。
    """
    added, updated, merged = [], [], {}
    # 先并掉上一次留下的「只有名字」的重复条目，否则下面按名字找会命中空卡
    for alias, main in dedupe_characters(model):
        merged.setdefault(alias, main)
    for card in cards:
        name = str(card.get("name") or "").strip()
        if not name:
            continue
        target = match_character_name(name, model.characters)
        existing = None
        if target:
            existing = next((c for c in model.characters
                             if str(c.get("name") or "") == target), None)
        if existing is None:
            if model.add_character(name) is None:
                continue
            existing = next(c for c in model.characters if c["name"] == name)
            existing.update(card_to_entry(card, existing))
            added.append(name)
            continue
        before = dict(existing)
        entry = _merge_entry(existing, card, name)
        if str(existing.get("name") or "") != name:
            merged[name] = existing["name"]
        existing.update(entry)
        real_name = str(existing.get("name") or name)
        if existing != before and real_name not in updated:
            updated.append(real_name)
    if added or updated:
        model._changed()
    return added, updated, merged


def dedupe_characters(model, dry_run=False):
    """把「只出现过名字」的空卡并回同一个人名下，返回 ``[(别名, 主名)]``。

    重修剧情后常留下这种东西：剧情里写惯了简称，于是工程里多出一个没有设定
    的「旧AI」，而真正画好立绘的那张叫「大肥鱼（旧AI）」。空卡没有设定可丢，
    但会让人以为人物被抛弃了；这里把它并成主名的一个别名再删掉。
    正被剧情引用的名字不动——删了会让那些方块失去说话人。
    """
    pairs = []
    refs_of = getattr(model, "character_refs", None)
    chars = list(model.characters)
    for entry in chars:
        name = str(entry.get("name") or "").strip()
        if not name or card_has_settings(entry):
            continue
        if callable(refs_of) and refs_of(name):
            continue
        others = [c for c in chars if c is not entry]
        target = match_character_name(name, others)
        if not target:
            continue
        pairs.append((name, target))
        if dry_run:
            continue
        main = next(c for c in others if str(c.get("name") or "") == target)
        aliases = list(card_aliases(main))
        if name not in aliases:
            aliases.append(name)
        main["aliases"] = aliases
    if pairs and not dry_run:
        drop = {alias for alias, _ in pairs}
        model.characters[:] = [c for c in chars
                               if str(c.get("name") or "").strip() not in drop]
        model._changed()
    return pairs


def card_has_settings(card):
    """有没有真写过设定（只提了一句名字的条目不算）。"""
    return any(str((card or {}).get(f) or "").strip() for f in CARD_FIELDS)


def _merge_entry(existing, card, name):
    """算出一张已有卡片更新后的样子：不抹掉原有设定。"""
    entry = card_to_entry(card, existing)
    aliases = list(card_aliases(existing))
    if str(existing.get("name") or "") != name:
        # 读进来的写法只是简称：主名不动（立绘按主名命名），把简称记成别名
        entry["name"] = existing["name"]
        if name not in aliases:
            aliases.append(name)
    if not card_has_settings(card):
        # 故事线里只是顺口提了个名字：只补别名，原有设定一个字都不动
        out = {"name": entry["name"]}
        if aliases:
            out["aliases"] = aliases
        return out
    if aliases:
        entry["aliases"] = aliases
    for field in CARD_FIELDS:
        if str(card.get(field) or "").strip():
            continue
        old = str(existing.get(field) or "").strip()
        if old:
            entry[field] = old          # 新写的留空 = 没提到，不是要求清空
    if not card.get("_expressions_stated"):
        old_exprs = [str(x).strip() for x in (existing.get("expressions") or []) if str(x).strip()]
        if old_exprs:
            entry["expressions"] = old_exprs      # 没写表情 = 沿用原来的
    return entry
