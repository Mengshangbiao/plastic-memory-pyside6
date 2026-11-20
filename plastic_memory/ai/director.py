"""Asset catalogs, director-plan validation, compilation, and insertion."""

from copy import deepcopy
from pathlib import Path
import json
import re

from plastic_memory.constants import NARRATOR
from plastic_memory.ai.config import PAINTER_PRESETS
from plastic_memory.core.stage import _stage_image, default_event_props
from plastic_memory.runtime.appearance import APPEAR_LABELS


def build_asset_catalog(model, assets):
    """扫描工程素材，生成导演/画师共用的目录。

    命名约定（决定差分能不能自动归组）：
      角色.png / 角色_表情.png / 角色_半身.png / 角色_半身_表情.png
    """
    names = [c["name"] for c in (model.characters if model else [])]
    colors = {c["name"]: c.get("color") or "#969CA4"
              for c in (model.characters if model else [])}
    files = assets.list("char") if assets else []
    groups = {}
    for fn in files:
        stem = Path(fn).stem
        base, kind, expr = stem, "full", ""
        if stem.endswith("_半身"):
            base, kind = stem[:-3], "bust"
        elif "_半身_" in stem:
            base, _, expr = stem.partition("_半身_")
            kind = "bust"
        elif "_" in stem:
            base, expr = stem.split("_", 1)
        if not base:
            continue
        g = groups.setdefault(base, {"full": "", "bust": "",
                                     "exprs": {}, "bust_exprs": {}})
        if kind == "bust":
            if expr:
                g["bust_exprs"][expr] = fn
            else:
                g["bust"] = fn
        elif expr:
            g["exprs"][expr] = fn
        else:
            g["full"] = fn
    order = list(dict.fromkeys(names + sorted(groups)))
    catalog = {"chars": [], "bgs": [], "items": [], "bgms": [],
               "click": [], "sfx": []}
    for name in order:
        g = groups.get(name)
        if g is None and name not in names:
            continue
        g = g or {"full": "", "bust": "", "exprs": {}, "bust_exprs": {}}
        catalog["chars"].append({
            "name": name, "color": colors.get(name) or "#969CA4",
            "full": g["full"], "bust": g["bust"],
            "exprs": dict(g["exprs"]), "bust_exprs": dict(g["bust_exprs"]),
        })
    for fn in (assets.list("bg") if assets else []):
        catalog["bgs"].append({"name": fn, "tags": []})
    for fn in (assets.list("item") if assets else []):
        catalog["items"].append({"name": fn, "tags": []})
    for fn in (assets.list("bgm") if assets else []):
        catalog["bgms"].append({"name": fn, "mood": []})
    catalog["click"] = assets.list("click") if assets else []
    catalog["sfx"] = assets.list("sfx") if assets else []
    return catalog


def catalog_char(catalog, name):
    for c in catalog.get("chars", []):
        if c.get("name") == name:
            return c
    return None


def catalog_has(catalog, cat, name):
    """目录里是否真有这个素材；cat 可为 char/bg/item/bgm/click/sfx。"""
    if not name:
        return False
    if cat == "char":
        for c in catalog.get("chars", []):
            if name in (c.get("full"), c.get("bust")):
                return True
            if name in (c.get("exprs") or {}).values():
                return True
            if name in (c.get("bust_exprs") or {}).values():
                return True
        return False
    key = {"bg": "bgs", "item": "items", "bgm": "bgms"}.get(cat)
    if key:
        return any(x.get("name") == name for x in catalog.get(key, []))
    return name in (catalog.get(cat) or [])


def resolve_character_asset(catalog, name, expr="", rig="full"):
    """按角色名 + 表情 + 全身/半身找文件；找不到返回空串。"""
    c = catalog_char(catalog, name)
    if not c:
        return ""
    if rig == "bust":
        if expr and (c.get("bust_exprs") or {}).get(expr):
            return c["bust_exprs"][expr]
        if c.get("bust"):
            return c["bust"]
        rig = "full"
    if expr and (c.get("exprs") or {}).get(expr):
        return c["exprs"][expr]
    return c.get("full") or c.get("bust") or ""


def character_has_bust(catalog, name):
    c = catalog_char(catalog, name)
    return bool(c and (c.get("bust") or c.get("bust_exprs")))


def split_director_text(text, limit=80):
    """把过长的 beat 文本按标点拆成多段，避免对话框塞爆。"""
    text = (text or "").strip()
    if len(text) <= limit:
        return [text] if text else []
    parts, rest = [], text
    while len(rest) > limit:
        cut = max((rest.rfind(p, 0, limit) for p in "。！？!?；;…"),
                  default=-1)
        if cut < limit // 2:
            cut = max((rest.rfind(p, 0, limit) for p in "，,、 "), default=-1)
        if cut < limit // 2:
            cut = limit - 1
        parts.append(rest[:cut + 1].strip())
        rest = rest[cut + 1:].strip()
    if rest:
        parts.append(rest)
    return [p for p in parts if p]


DIRECTOR_FRAMES = {
    "bg_full": {"cat": "bg", "layer": "bg", "x": 800, "y": 450,
                "w": 1600, "h": 900, "rig": "bg"},
    "char_center": {"cat": "char", "layer": "char", "x": 800, "y": 470,
                    "w": 400, "h": 700, "rig": "full"},
    "char_left": {"cat": "char", "layer": "char", "x": 470, "y": 470,
                  "w": 400, "h": 700, "rig": "full"},
    "char_right": {"cat": "char", "layer": "char", "x": 1130, "y": 470,
                   "w": 400, "h": 700, "rig": "full"},
    "char_two": {"cat": "char", "layer": "char", "x": 520, "y": 470,
                 "w": 380, "h": 660, "rig": "full"},
    "char_two_right": {"cat": "char", "layer": "char", "x": 1080, "y": 470,
                       "w": 380, "h": 660, "rig": "full"},
    "char_close": {"cat": "char", "layer": "char", "x": 800, "y": 430,
                   "w": 760, "h": 760, "rig": "bust"},
    "item_center": {"cat": "item", "layer": "item", "x": 800, "y": 450,
                    "w": 240, "h": 240, "rig": "item"},
}

DIRECTOR_MOTIONS = {
    "push_in": {"kind": "变化", "scale": 1.08, "dur": 800},
    "pull_out": {"kind": "变化", "scale": 0.92, "dur": 900},
    "step_left": {"kind": "变化", "dx": -80, "dur": 500},
    "step_right": {"kind": "变化", "dx": 80, "dur": 500},
    "fade_out": {"kind": "隐藏", "to_op": 0.0, "dur": 400},
}


def _need_asset(needs, cat, brief, where):
    item = {"cat": cat, "brief": (brief or "").strip(), "for": where}
    if not item["brief"]:
        return
    if not any(n.get("cat") == cat and n.get("brief") == item["brief"]
               for n in needs):
        needs.append(item)


def prepare_director_assets(plan, catalog, bindings):
    """Resolve exact generated filenames on a copy before ordinary validation.

    Pending references stay intact on the original plan. A copied plan omits
    pending visuals so a user can preview it or explicitly insert without them.
    """
    prepared = deepcopy(plan)
    definitions = {}
    warnings = []
    raw_needs = prepared.pop("needs_assets", [])
    for entry in raw_needs if isinstance(raw_needs, list) else []:
        if not isinstance(entry, dict):
            continue
        need_id = str(entry.get("id") or "").strip()
        kind = str(entry.get("kind") or "").strip()
        brief = str(entry.get("brief") or "").strip()
        if not need_id:
            # Preserve legacy, unlinked requests for the missing-material notice.
            prepared.setdefault("needs_assets", []).append(entry)
            continue
        if (not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", need_id)
                or kind not in PAINTER_PRESETS or not brief):
            warnings.append(f"缺件 {need_id} 的类别或描述无效。")
            continue
        if need_id in definitions:
            warnings.append(f"缺件编号 {need_id} 重复，采用第一项。")
            continue
        definitions[need_id] = {
            "id": need_id, "kind": kind, "brief": brief,
            "name": str(entry.get("name") or brief[:16]).strip() or need_id,
            "uses": [],
        }

    def resolve(value, kind, where):
        need_id = value.removeprefix("need:").strip()
        entry = definitions.get(need_id)
        if not entry or entry["kind"] != kind:
            warnings.append(f"{where}：缺件 {need_id or '（无编号）'} 未定义或类别不匹配")
            return ""
        entry["uses"].append(where)
        filename = bindings.get(need_id, "")
        return filename if catalog_has(catalog, PAINTER_PRESETS[kind]["cat"], filename) else ""

    for scene_index, scene in enumerate(prepared.get("scenes") or [], 1):
        if not isinstance(scene, dict):
            continue
        where = f"{scene.get('id') or f'S{scene_index}'}「{scene.get('label') or '未命名'}」"
        bg = scene.get("bg")
        if isinstance(bg, str) and bg.startswith("need:"):
            scene["bg"] = resolve(bg, "bg", where + "背景")
        for beat_index, beat in enumerate(scene.get("beats") or [], 1):
            if not isinstance(beat, dict) or not str(beat.get("text") or "").strip():
                continue
            shots = []
            for shot_index, shot in enumerate(beat.get("shots") or [], 1):
                if not isinstance(shot, dict):
                    continue
                asset = shot.get("asset")
                if isinstance(asset, str) and asset.startswith("need:"):
                    frame = DIRECTOR_FRAMES.get(str(shot.get("frame") or ""), {})
                    kind = {"full": "char_full", "bust": "char_bust"}.get(
                        frame.get("rig"), frame.get("cat"))
                    spot = f"{where}第 {beat_index} 段第 {shot_index} 镜"
                    filename = resolve(asset, kind, spot)
                    if not filename:
                        continue
                    # An explicit generated file must win over catalog fallback
                    # by character name, expression, or default costume.
                    shot.pop("char", None)
                    shot["asset"] = filename
                shots.append(shot)
            beat["shots"] = shots
    jobs = [entry for entry in definitions.values() if entry["uses"]]
    return prepared, jobs, warnings


def validate_director_plan(plan, catalog):
    """校验并尽量修复导演方案。

    返回 (fixed_plan, errors, warnings, needs_assets)。
    errors 非空＝无法编译；warnings 里的修复已经写进 fixed_plan。
    """
    warnings, errors, needs = [], [], []
    if not isinstance(plan, dict):
        return {}, ["方案不是 JSON 对象"], warnings, needs
    p = json.loads(json.dumps(plan))
    scenes = p.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        return p, ["方案里没有场（scenes 为空）"], warnings, needs
    for n in p.get("needs_assets") or []:
        if isinstance(n, dict):
            _need_asset(needs, str(n.get("cat") or ""),
                        str(n.get("brief") or ""), str(n.get("for") or ""))

    # 场 id / 结局 id 先定下来，后面 goto 才能校验
    scene_ids, ending_ids = [], []
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            errors.append(f"第 {i + 1} 个场不是对象，已跳过")
            continue
        sid = str(sc.get("id") or f"S{i + 1}").strip() or f"S{i + 1}"
        if sid in scene_ids:
            sid = f"{sid}_{i + 1}"
            warnings.append(f"场 id 重复，已改成 {sid}")
        sc["id"] = sid
        scene_ids.append(sid)
    for i, e in enumerate(p.get("endings") or []):
        if not isinstance(e, dict):
            continue
        eid = str(e.get("id") or f"E{i + 1}").strip() or f"E{i + 1}"
        e["id"] = eid
        if eid not in ending_ids:
            ending_ids.append(eid)
    for sc in scenes:
        if isinstance(sc, dict) and sc.get("ending"):
            if sc["id"] not in ending_ids:
                ending_ids.append(sc["id"])

    # 人物表：AI 常漏 cast，按说话人补
    cast = []
    for c in p.get("cast") or []:
        name = str(c.get("name") if isinstance(c, dict) else c).strip()
        if name and name != NARRATOR and name not in cast:
            cast.append(name)

    def _catalog_speaker(name):
        return catalog_char(catalog, name) is not None

    prev_bg = ""
    for sc in scenes:
        if not isinstance(sc, dict):
            continue
        label = str(sc.get("label") or sc["id"]).strip() or sc["id"]
        sc["label"] = label
        sc["ending"] = bool(sc.get("ending"))
        beats = sc.get("beats")
        if not isinstance(beats, list) or not beats:
            errors.append(f"{label} 没有 beat（空场）")
            sc["beats"] = []
            continue
        for b in beats:
            if not isinstance(b, dict):
                continue
            speaker = str(b.get("speaker") or NARRATOR).strip() or NARRATOR
            if speaker != NARRATOR and speaker not in cast:
                if _catalog_speaker(speaker):
                    cast.append(speaker)
                else:
                    warnings.append(f"{label}：说话人「{speaker}」不在人物表，已改为旁白")
                    speaker = NARRATOR
            b["speaker"] = speaker
        # 背景 / 音乐 / 点击音（背景没有跨事件继承，continue 编译成上一场的文件）
        bg = str(sc.get("bg") or "").strip()
        if bg == "continue":
            bg = prev_bg
        if bg and not catalog_has(catalog, "bg", bg):
            warnings.append(f"{label}：背景「{bg}」不在素材库，已清空")
            _need_asset(needs, "bg", bg, sc["id"])
            bg = ""
        sc["bg"] = bg
        if bg:
            prev_bg = bg
        for key, cat, special in (("bgm", "bgm", ("continue", "none")),
                                  ("click", "click", ("",))):
            val = str(sc.get(key) or "").strip()
            if val and val not in special and not catalog_has(catalog, cat, val):
                warnings.append(f"{label}：{key}「{val}」不在素材库，已清空")
                _need_asset(needs, cat, val, sc["id"])
                val = ""
            sc[key] = val

    # 选项先校验 goto（依赖上面的 id 表）
    valid_targets = set(scene_ids) | set(ending_ids)
    for sc in scenes:
        if not isinstance(sc, dict):
            continue
        if sc.get("ending"):
            sc["choice"] = None
            continue
        ch = sc.get("choice")
        if not isinstance(ch, dict):
            sc["choice"] = None
            continue
        prompt = str(ch.get("prompt") or "").strip()
        opts = []
        for o in ch.get("options") or []:
            if not isinstance(o, dict):
                continue
            text = str(o.get("text") or "").strip()
            goto = str(o.get("goto") or "").strip()
            if not text:
                continue
            if goto not in valid_targets:
                warnings.append(f"{sc['label']}：选项「{text}」指向不存在的 {goto}，已删除")
                continue
            opts.append({"text": text, "goto": goto})
        if len(opts) < 2:
            warnings.append(f"{sc['label']}：有效选项不足 2 个，这一场改成直线")
            sc["choice"] = None
        else:
            if len(opts) > 4:
                warnings.append(f"{sc['label']}：选项超过 4 个，只保留前 4 个")
                opts = opts[:4]
            sc["choice"] = {"prompt": prompt or "要怎么做？", "options": opts}

    # 镜头素材解析与修复
    for sc in scenes:
        if not isinstance(sc, dict):
            continue
        for b in sc.get("beats") or []:
            if not isinstance(b, dict):
                continue
            text = str(b.get("text") or "").strip()
            if not text:
                warnings.append(f"{sc['label']}：跳过一条空台词")
                b["text"] = ""
                continue
            b["text"] = text
            speaker = b["speaker"]
            expr = str(b.get("expr") or "").strip()
            if expr and speaker != NARRATOR and not (catalog_char(catalog, speaker) or {}).get("exprs", {}).get(expr):
                warnings.append(f"{sc['label']}：{speaker} 没有表情「{expr}」，用默认立绘")
                b["expr"] = ""
            shots = []
            for sh in b.get("shots") or []:
                if not isinstance(sh, dict):
                    continue
                frame = str(sh.get("frame") or "").strip()
                if frame not in DIRECTOR_FRAMES:
                    guess = ("bg_full" if frame == "bg" else
                             "item_center" if frame == "item" else "char_center")
                    warnings.append(f"{sc['label']}：未知镜头 {frame}，按 {guess} 处理")
                    frame = guess
                char = str(sh.get("char") or "").strip()
                asset = str(sh.get("asset") or "").strip()
                cat = DIRECTOR_FRAMES[frame]["cat"]
                if char:
                    if cat != "char":
                        warnings.append(f"{sc['label']}：{frame} 不是角色镜头，已改中景")
                        frame, cat = "char_center", "char"
                    rig = DIRECTOR_FRAMES[frame]["rig"]
                    got = resolve_character_asset(catalog, char, expr, rig)
                    if not got:
                        warnings.append(f"{sc['label']}：找不到角色 {char} 的立绘，镜头已删")
                        _need_asset(needs, "char", f"{char} 的立绘", sc["id"])
                        continue
                    if rig == "bust" and not character_has_bust(catalog, char):
                        warnings.append(f"{sc['label']}：{char} 没有半身图，特写降级为中景")
                        frame = "char_center"
                    sh["char"] = char
                    sh["asset"] = got
                elif asset:
                    if catalog_has(catalog, cat, asset):
                        pass  # Prefer the category of the explicitly requested frame.
                    elif catalog_has(catalog, "char", asset) or catalog_char(catalog, asset):
                        cat = "char"
                        if not catalog_has(catalog, "char", asset):
                            # AI 用角色名填了 asset
                            char = asset
                            asset = resolve_character_asset(catalog, char, expr, "full")
                            sh["char"] = char
                        if DIRECTOR_FRAMES[frame]["cat"] != "char":
                            warnings.append(f"{sc['label']}：{frame} 不是角色镜头，已改中景")
                            frame = "char_center"
                        sh["asset"] = asset
                    elif catalog_has(catalog, "bg", asset):
                        cat = "bg"
                        if frame != "bg_full":
                            frame = "bg_full"
                    elif catalog_has(catalog, "item", asset):
                        cat = "item"
                        if frame != "item_center":
                            frame = "item_center"
                    else:
                        warnings.append(f"{sc['label']}：素材 {asset} 不在库，镜头已删")
                        _need_asset(needs, cat, asset, sc["id"])
                        continue
                else:
                    continue
                sh["frame"] = frame
                enter = str(sh.get("enter") or "none").strip()
                sh["enter"] = enter if enter in APPEAR_LABELS else "none"
                shots.append(sh)
            char_shots = [s for s in shots if DIRECTOR_FRAMES[s["frame"]]["cat"] == "char"]
            if len(char_shots) > 2:
                warnings.append(f"{sc['label']}：一格里超过 2 个角色，已取前两个")
                keep = {id(s) for s in char_shots[:2]}
                shots = [s for s in shots if DIRECTOR_FRAMES[s["frame"]]["cat"] != "char"
                         or id(s) in keep]
            motion = str(b.get("motion") or "").strip()
            if motion and motion not in DIRECTOR_MOTIONS and not motion.startswith("expr:"):
                warnings.append(f"{sc['label']}：未知运镜 {motion}，已忽略")
                motion = ""
            if motion.startswith("expr:"):
                expr_name = motion.split(":", 1)[1].strip()
                if not any(DIRECTOR_FRAMES[s["frame"]]["cat"] == "char" for s in shots):
                    warnings.append(f"{sc['label']}：没有角色却要换表情，已忽略")
                    motion = ""
                elif speaker == NARRATOR or not (catalog_char(catalog, speaker) or {}).get("exprs", {}).get(expr_name):
                    warnings.append(f"{sc['label']}：没有 {speaker} 的表情「{expr_name}」，已忽略")
                    motion = ""
            b["motion"] = motion
            b["shots"] = shots
        sc["beats"] = [b for b in (sc.get("beats") or [])
                       if isinstance(b, dict) and b.get("text")]
        if not sc["beats"]:
            errors.append(f"{sc['label']} 没有有效台词")

    # 线性顺序：没选项的场接下一场；最后一场必须是结局
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict) or sc.get("ending"):
            continue
        if sc.get("choice"):
            continue
        if i + 1 >= len(scenes):
            errors.append(f"{sc['label']} 没有选项也没有下一场，剧情断在这里")
    if not any(isinstance(sc, dict) and sc.get("ending") for sc in scenes) \
            and not (p.get("endings") or []):
        errors.append("方案里没有任何结局（ending 场或 endings 列表都没有）")

    # 分支可达性：每一场都要能走到某个结局
    scene_map = {sc["id"]: sc for sc in scenes if isinstance(sc, dict)}
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            continue
        outs = []
        if sc.get("choice"):
            outs = [o["goto"] for o in sc["choice"]["options"]]
        elif not sc.get("ending") and i + 1 < len(scenes):
            nxt = scenes[i + 1]
            if isinstance(nxt, dict):
                outs = [nxt["id"]]
        seen, stack, ok = set(), list(outs), False
        while stack:
            nid = stack.pop()
            if nid in ending_ids:
                ok = True
                break
            if nid in seen or nid not in scene_map:
                continue
            seen.add(nid)
            nsc = scene_map[nid]
            if nsc.get("ending"):
                ok = True
                break
            if nsc.get("choice"):
                stack.extend(o["goto"] for o in nsc["choice"]["options"])
            else:
                idx = scene_ids.index(nid)
                if idx + 1 < len(scenes) and isinstance(scenes[idx + 1], dict):
                    stack.append(scenes[idx + 1]["id"])
        if not ok and (sc.get("choice") or not sc.get("ending")):
            warnings.append(f"{sc['label']} 走不到任何结局，玩家会卡在这一支")

    p["cast"] = [{"name": n} for n in cast]
    p["needs_assets"] = needs
    for e in p.get("endings") or []:
        if isinstance(e, dict):
            e["label"] = str(e.get("label") or e["id"]).strip() or e["id"]
            e["text"] = str(e.get("text") or "").strip()
    return p, errors, warnings, needs


def _director_frame_img(shot, frame):
    lay = DIRECTOR_FRAMES[frame]
    img = _stage_image(lay["cat"], shot["asset"], lay["x"], lay["y"],
                       lay["w"], lay["h"], 1.0, lay["layer"])
    img["appear"] = shot.get("enter") or "none"
    return img


def _apply_director_motion(img, motion, catalog, speaker, warnings, rig="full"):
    if not motion:
        return
    if motion.startswith("expr:"):
        expr = motion.split(":", 1)[1].strip()
        asset = resolve_character_asset(catalog, speaker, expr, rig)
        if not asset:
            return
        img.setdefault("motions", []).append(
            {"kind": "差分", "dur": 260, "sfx": "",
             "replace": asset, "cat": "char"})
        return
    meta = DIRECTOR_MOTIONS.get(motion)
    if not meta:
        return
    st = {"x": img["x"], "y": img["y"], "w": img["w"], "h": img["h"]}
    if meta["kind"] == "变化":
        if "scale" in meta:
            st["w"] *= meta["scale"]
            st["h"] *= meta["scale"]
        if "dx" in meta:
            st["x"] += meta["dx"]
        img["motions"].append({"kind": "变化", "dur": meta["dur"], "sfx": "", "to": st})
        img.update(st)
    elif meta["kind"] == "隐藏":
        img["motions"].append({"kind": "隐藏", "dur": meta["dur"], "sfx": "",
                               "to_op": meta["to_op"]})


def compile_director_plan(plan, catalog, model=None):
    """把导演方案编译成节点/连线段（不碰界面、不联网）。

    返回 {"title","nodes","edges","warnings","errors","needs_assets"}。
    nodes 的结构与 _insert_plan 兼容，并额外带 event_props / choice_text /
    btn_text，后续插入时直接写进 GraphModel。
    """
    fixed, errors, warnings, needs = validate_director_plan(plan, catalog)
    if errors:
        return {"title": fixed.get("title", ""), "nodes": [], "edges": [],
                "warnings": warnings, "errors": errors, "needs_assets": needs}
    scenes = [sc for sc in fixed["scenes"] if isinstance(sc, dict)]
    scene_ids = [sc["id"] for sc in scenes]
    end_meta = {e["id"]: e for e in fixed.get("endings") or []
                if isinstance(e, dict)}
    nodes, edges = [], []
    id_map = {}
    for i, sc in enumerate(scenes):
        sid = sc["id"]
        is_end = bool(sc.get("ending"))
        nid = f"END{i + 1}" if is_end else f"D{i + 1}"
        id_map[sid] = nid
        x = 120 + i * 420
        y = 0
        node = {"id": nid, "type": "结局" if is_end else "事件",
                "label": sc["label"], "x": x, "y": y,
                "segments": [], "event_props": {
                    "bg": sc.get("bg") or "",
                    "blur": False,
                    "click": sc.get("click") or "",
                    "bgm": sc.get("bgm") or ("" if i == 0 else "continue"),
                }}
        carry = {}
        carry_frame = {}
        first_beat = True
        for b in sc.get("beats") or []:
            changed = []
            if first_beat and node["event_props"]["bg"]:
                bg_img = _stage_image("bg", node["event_props"]["bg"],
                                      800, 450, 1600, 900, 1.0, "bg")
                bg_img["appear"] = "none"
                carry["bg/" + node["event_props"]["bg"]] = bg_img
                carry_frame["bg/" + node["event_props"]["bg"]] = "bg_full"
                changed.append(bg_img)
            for sh in b.get("shots") or []:
                frame = sh["frame"]
                key = DIRECTOR_FRAMES[frame]["cat"] + "/" + sh["asset"]
                old = carry.get(key)
                new_img = None
                if old is not None:
                    lay = DIRECTOR_FRAMES[frame]
                    if carry_frame.get(key) != frame:
                        new_img = dict(old)
                        new_img.update({"x": lay["x"], "y": lay["y"],
                                        "w": lay["w"], "h": lay["h"]})
                        new_img["appear"] = "none"
                        carry[key] = new_img
                        carry_frame[key] = frame
                else:
                    new_img = _director_frame_img(sh, frame)
                    new_img["_frame"] = frame
                    carry[key] = new_img
                    carry_frame[key] = frame
                if new_img is not None:
                    new_img["motions"] = []
                    new_img["_frame"] = frame
                    changed.append(new_img)
            # 运镜作用在最后一个角色镜头上
            motion = b.get("motion") or ""
            if motion:
                target = next((im for im in reversed(changed)
                               if im.get("layer") == "char"), None)
                if target is None:
                    target = next((im for im in reversed(list(carry.values()))
                                   if im.get("layer") == "char"), None)
                if target is not None:
                    start = {k: target[k] for k in ("x", "y", "w", "h")}
                    start["opacity"] = target.get("opacity", 1.0)
                    n_before = len(target.get("motions") or [])
                    rig = DIRECTOR_FRAMES.get(
                        carry_frame.get("char/" + target.get("asset", "")),
                        {}).get("rig", "full")
                    _apply_director_motion(target, motion, catalog,
                                           b.get("speaker") or NARRATOR,
                                           warnings, rig)
                    # 舞台条目写「运动开始时的状态 + 本条运动」，末状态留在 carry 里
                    stage_target = dict(target)
                    stage_target.update(start)
                    stage_target["motions"] = [
                        dict(mo) for mo in (target.get("motions") or [])[n_before:]]
                    changed = [im for im in changed if im is not target]
                    changed.append(stage_target)
            # 同一对象只写一次；_frame 只是编译期标记，不落库
            uniq, seen_ids = [], set()
            for im in changed:
                if id(im) in seen_ids:
                    continue
                seen_ids.add(id(im))
                clean = {k: v for k, v in im.items() if not k.startswith("_")}
                clean["motions"] = [dict(mo) for mo in (im.get("motions") or [])]
                uniq.append(clean)
            stage = {"images": uniq}
            texts = split_director_text(b.get("text") or "")
            for ti, txt in enumerate(texts):
                node["segments"].append({
                    "char": b.get("speaker") or NARRATOR,
                    "text": txt,
                    "bgm": "continue",
                    "text_speed": None,
                    "font_size": 34,
                    "voice": "",
                    "stage": stage if ti == 0 else {"images": []},
                })
            first_beat = False
        nodes.append(node)
    # 额外结局（endings 列表里那些不是 ending 场的）
    end_nodes = {}
    for eid, meta in end_meta.items():
        if any(sc["id"] == eid for sc in scenes):
            continue
        nid = f"END{len(nodes) + 1}"
        end_nodes[eid] = nid
        nodes.append({"id": nid, "type": "结局", "label": meta["label"],
                      "x": 120 + len(scenes) * 420, "y": 0,
                      "segments": [{"char": NARRATOR, "text": meta["text"],
                                    "bgm": "continue", "text_speed": None,
                                    "font_size": 34, "voice": "",
                                    "stage": {"images": []}}] if meta["text"] else [],
                      "event_props": default_event_props()})
    target_map = dict(id_map)
    target_map.update(end_nodes)
    # 选项节点 + 连线
    option_no = 0
    for i, sc in enumerate(scenes):
        nid = id_map[sc["id"]]
        if sc.get("choice"):
            prompt = sc["choice"]["prompt"]
            opts = sc["choice"]["options"]
            for j, opt in enumerate(opts):
                option_no += 1
                onid = f"C{option_no}"
                nodes.append({"id": onid, "type": "选项",
                              "label": f"选项 · {opt['text']}",
                              "x": 120 + i * 420 + 200,
                              "y": (j - (len(opts) - 1) / 2) * 150,
                              "segments": [], "choice_text": prompt,
                              "btn_text": opt["text"], "require": []})
                edges.append((nid, onid))
                tgt = target_map.get(opt["goto"])
                if tgt:
                    edges.append((onid, tgt))
        elif not sc.get("ending") and i + 1 < len(scenes):
            edges.append((nid, id_map[scenes[i + 1]["id"]]))
    fixed["needs_assets"] = needs
    return {"title": fixed.get("title", ""), "nodes": nodes, "edges": edges,
            "warnings": warnings, "errors": [], "needs_assets": needs}


def catalog_prompt_lines(catalog):
    """把素材目录压成给导演看的短表（只列名字，不带路径）。"""
    chars = []
    for c in catalog.get("chars", []):
        if not (c.get("full") or c.get("bust")):
            continue
        exprs = "、".join(sorted(c.get("exprs") or {})) or "无"
        bust_exprs = "、".join(sorted(c.get("bust_exprs") or {})) or "无"
        chars.append(
            f"- {c['name']}：全身 {c['full'] or '缺'}；半身 {c['bust'] or '缺'}；"
            f"表情 {exprs}；半身表情 {bust_exprs}")
    bgs = "、".join(x.get("name", "") for x in catalog.get("bgs", [])) or "（无）"
    items = "、".join(x.get("name", "") for x in catalog.get("items", [])) or "（无）"
    bgms = "、".join(x.get("name", "") for x in catalog.get("bgms", [])) or "（无）"
    click = "、".join(catalog.get("click") or []) or "（无）"
    sfx = "、".join(catalog.get("sfx") or []) or "（无）"
    return "\n".join(chars), bgs, items, bgms, click, sfx


def director_system_prompt(catalog, allow_generated=False):
    """导演提示词：素材目录作唯一上下文，输出受约束 JSON。"""
    chars, bgs, items, bgms, click, sfx = catalog_prompt_lines(catalog)
    if allow_generated:
        asset_rule = (
            "【素材来源：允许画师补素材】\n"
            "已有图片用素材目录里的文件名；缺图用编号引用。"
            "例如场景 bg 写 \"need:A1\"，镜头 asset 写 \"need:A2\"。"
            "每个编号在 needs_assets 中定义一次，例如 "
            '{"id":"A1","kind":"bg","name":"雨夜小巷","brief":"积水反光的狭窄小巷，冷蓝夜色"}。'
            "kind 只能是 bg、char_full、char_bust、item，必须与引用位置相符。"
            "场景背景及 bg_full 用 bg，char_close 用 char_bust，其余角色镜头用 char_full，"
            "item_center 用 item。角色素材 name 写角色名，半身图追加「_半身」，"
            "表情差分可再追加「_表情名」。brief 写明外观、服装、表情和构图。"
            "每个缺件都必须在场景背景或至少一个镜头中引用。同一图片跨场复用时使用同一编号。"
            "需要全新角色时，把该角色加入 cast，保留其说话人和镜头。音乐和音效只选目录已有素材。")
    else:
        asset_rule = (
            "【素材来源：只用已导入素材】\n"
            "只能使用下面目录里真实存在的文件名。剧情需要但目录没有的东西，"
            "改写剧情绕开它；不要写 needs_assets，needs_assets 必须是空数组。")
    return f"""你是视觉小说《可塑性记忆》的导演。你只输出 JSON，不写解释、不写 Markdown。

{asset_rule}

【素材目录】
角色：
{chars or "（暂无角色立绘）"}
背景：{bgs}
道具：{items}
背景音乐：{bgms}
点击音：{click}
音效：{sfx}

【镜头语言（只能用这些）】
frame: bg_full | empty | char_center | char_left | char_right | char_two | char_two_right | char_close | item_center
enter: none | fade | fly_left | fly_right | fly_up | fly_down | zoom | shake | bounce
motion: push_in | pull_out | step_left | step_right | fade_out | expr:<表情>

【硬约束】
1. 每个 beat 只有一个 speaker；旁白写动作与环境，说话人必须在 cast 里。只用已导入素材时，cast 也必须来自素材目录。
2. 每个 beat 文本 ≤ 60 字；一场 6–12 个 beat。
3. 一个 beat 最多 2 个镜头；同屏最多 2 个角色；特写 char_close 必须用半身图。
4. BGM 只在场景开头切换，其余场景写 "continue"；背景没有继承，换场请写具体背景文件名。
5. 选项只出现在场景末尾，2–4 个；每个 goto 必须指向存在的场景 id 或结局 id。
6. 至少一个结局；所有分支都必须能走到结局；不能有断头的场。
7. 一场 = 一个场景 id；场按顺序推进，没选项的场会接到下一场。
8. 不要生成开幕；不要生成坐标/透明度/旋转，坐标由 frame 决定。

【输出协议（严格 JSON）】
{{
  "title": "故事标题",
  "cast": [{{"name": "角色名"}}],
  "scenes": [
    {{
      "id": "S1",
      "label": "场标题",
      "bg": "背景文件名或 continue",
      "bgm": "音乐文件名 / continue / none",
      "click": "点击音文件名或空",
      "ending": false,
      "beats": [
        {{"speaker": "旁白", "text": "环境描写。", "shots": []}},
        {{"speaker": "小樱", "expr": "笑", "text": "「你来了。」",
          "shots": [{{"char": "小樱", "frame": "char_left", "enter": "fade"}}],
          "motion": "push_in"}}
      ],
      "choice": null
    }}
  ],
  "endings": [{{"id": "E1", "label": "结局标题", "text": "收尾文字。"}}],
  "needs_assets": []
}}

只输出 JSON 本身。"""


def insert_director_plan(model, compiled, connect_opening=True):
    """把 compile_director_plan 的结果写进 GraphModel，返回插入报告。

    报告 = {"id_map", "skipped_edges", "warnings", "first_node"}。
    不会自己保存工程；调用方负责刷新画布与标脏。
    """
    nodes = compiled.get("nodes") or []
    edges = compiled.get("edges") or []
    if compiled.get("errors") or not nodes:
        return {"id_map": {}, "skipped_edges": [],
                "warnings": list(compiled.get("errors") or ["没有可插入的节点"]),
                "first_node": None}
    ids = {n["id"] for n in nodes}
    indeg = {nid: 0 for nid in ids}
    for a, b in edges:
        if a in indeg and b in indeg:
            indeg[b] += 1
    level = {nid: 0 for nid in ids}
    frontier = [nid for nid in ids if indeg[nid] == 0]
    seen = set(frontier)
    while frontier:
        nxt = []
        for nid in frontier:
            for a, b in edges:
                if a == nid and b not in seen:
                    level[b] = level[a] + 1
                    seen.add(b)
                    nxt.append(b)
        frontier = nxt
    by_level = {}
    for n in nodes:
        by_level.setdefault(level.get(n["id"], 0), []).append(n)
    xs = [n["x"] for n in model.nodes.values()] or [0]
    x0 = max(xs) + 380
    id_map = {}
    for lv in sorted(by_level):
        group = by_level[lv]
        for i, n in enumerate(group):
            x = x0 + lv * 340
            y = 450 + (i - (len(group) - 1) / 2) * (260 if len(group) > 1 else 0)
            y = max(80.0, min(900.0, y))
            nid = model.add_node(n["type"], x, y, label=n["label"])
            rec = model.nodes[nid]
            if n.get("segments"):
                rec["segments"] = json.loads(json.dumps(n["segments"]))
            if n["type"] in ("事件", "结局") and n.get("event_props"):
                rec["event_props"] = dict(n["event_props"])
            if n["type"] == "选项":
                rec["choice_text"] = n.get("choice_text", "")
                rec["btn_text"] = n.get("btn_text", "")
                rec["require"] = list(n.get("require") or [])
            id_map[n["id"]] = nid
    skipped = []
    for a, b in edges:
        if a not in id_map or b not in id_map:
            skipped.append((a, b))
            continue
        ok, msg = model.connect(id_map[a], id_map[b])
        if not ok:
            skipped.append((a, b, msg))
    warnings = list(compiled.get("warnings") or [])
    first = next((n["id"] for n in nodes if n["type"] in ("事件", "结局")), None)
    if connect_opening and first:
        starts = [nid for nid, n in model.nodes.items() if n["type"] == "开幕"]
        if starts:
            start = starts[0]
            if not model.out_degree(start):
                if id_map.get(first) is not None:
                    ok, msg = model.connect(start, id_map[first])
                    if not ok:
                        warnings.append(f"没能把开幕接到第一场：{msg}")
            elif model.out_degree(start) and not any(
                    model.nodes[b]["type"] == "事件"
                    for a, b in model.edges if a == start):
                warnings.append("开幕原来连的不是事件，未自动改线。")
    return {"id_map": id_map, "skipped_edges": skipped,
            "warnings": warnings, "first_node": id_map.get(first)}
