"""Source locations and deterministic routing for director plans."""

from collections import Counter
import re
import unicodedata


def _key(text):
    return unicodedata.normalize("NFKC", str(text or "")).strip().rstrip("!！?？。")


def parse_story_source(text):
    """Index structured outlines without imposing that format on free prose."""
    blocks = []
    current = None
    for line_no, line in enumerate(str(text or "").splitlines(), 1):
        match = re.match(r"^\s*#{2,3}\s*(事件|结局)\s*[:：]\s*(.+?)\s*$", line)
        if match:
            current = {"source_id": f"L{line_no}", "line": line_no,
                       "title": match[2], "ending": match[1] == "结局",
                       "options": [], "change": False}
            blocks.append(current)
        elif re.match(r"^\s*#{1,3}\s", line):
            current = None
        elif current is not None:
            option = re.match(r"^\s*→\s*选项\s*[:：]\s*([^｜|]+)", line)
            if option:
                current["options"].append({"text": option[1].strip(), "line": line_no})
            if re.match(r"^\s*→\s*变化\s*[:：]\s*\S", line):
                current["change"] = True
    return blocks


def source_diagnostics(plan, text):
    """Compare source branch intent with the model response; never invent edges."""
    errors, warnings = [], []
    records = [s for s in (plan.get("scenes") or []) if isinstance(s, dict)]
    records += [e for e in (plan.get("endings") or []) if isinstance(e, dict)]
    for block in parse_story_source(text):
        where = f"原文第 {block['line']} 行「{block['title']}」"
        matches = [s for s in records if s.get("source_id") == block["source_id"]]
        if not matches:
            matches = [s for s in records if _key(s.get("label")) == _key(block["title"])]
        if len(matches) != 1:
            errors.append(f"{where}：{'缺少对应场景' if not matches else '重复生成场景/结局'}；"
                          f"请保留一个 source_id={block['source_id']} 的场景")
            continue
        scene = matches[0]
        scene["source_id"] = block["source_id"]
        scene["source_line"] = block["line"]
        if block["ending"] and not (scene.get("ending") or scene in (plan.get("endings") or [])):
            errors.append(f"{where}：原文是结局，请设置 ending=true")
        expected = Counter(_key(o["text"]) for o in block["options"])
        choice = scene.get("choice") or {}
        options = choice.get("options") if isinstance(choice, dict) else []
        if not isinstance(options, list):
            options = []
        actual = Counter(_key(o.get("text")) for o in options if isinstance(o, dict))
        for option in block["options"]:
            key = _key(option["text"])
            if actual[key] < expected[key]:
                errors.append(f"原文第 {option['line']} 行「{block['title']}」：遗漏选项"
                              f"「{option['text']}」；请补 choice.options 及其 goto")
                expected[key] = 0
        if not block["ending"] and not block["change"]:
            warnings.append(f"{where}：未写「→ 变化：」，建议补充本场变化（不阻止插入）")
    return errors, warnings


def scene_location(scene):
    label = f"「{scene.get('label') or scene.get('id') or '未命名'}」({scene.get('id', '?')})"
    line = scene.get("source_line")
    return f"原文第 {line} 行 {label}" if line else label


def resolve_director_topology(plan):
    """Normalize and validate routes once for both reachability and compilation."""
    errors = []
    scenes = [s for s in plan.get("scenes", []) if isinstance(s, dict)]
    endings = [e for e in plan.get("endings", []) if isinstance(e, dict)]
    records = scenes + endings
    ids = [s["id"] for s in records]
    duplicates = [sid for sid, n in Counter(ids).items() if n > 1]
    for sid in duplicates:
        errors.append(f"节点编号 {sid} 重复；场景和 endings 必须共用唯一编号，结局只保留一份")
    end_ids = {s["id"] for s in scenes if s.get("ending")} | {e["id"] for e in endings}
    labels = [_key(s.get("label")) for s in records if s["id"] in end_ids]
    for label, count in Counter(labels).items():
        if label and count > 1:
            errors.append(f"结局「{label}」重复；请合并为一个有正文的结局并修正引用")
    for end in endings:
        if not str(end.get("text") or "").strip():
            errors.append(f"{scene_location(end)}：结局 text 为空，请补收尾正文")
    if not end_ids:
        errors.append("方案没有结局；请设置 ending=true 并写 beats，或提供有 text 的 endings")
    valid = set(ids)
    routes = {e["id"]: [] for e in endings}
    branched = any(s.get("choice") is not None or s.get("random_targets") is not None for s in scenes)
    for index, scene in enumerate(scenes):
        where = scene_location(scene)
        choice = scene.get("choice")
        has_choice = choice is not None
        has_next = scene.get("next") is not None
        has_random = scene.get("random_targets") is not None
        if sum((bool(scene.get("ending")), has_choice, has_next, has_random)) > 1:
            errors.append(f"{where}：ending、choice、next、random_targets 只能选择一种走向")
        targets = []
        if scene.get("ending"):
            pass
        elif has_choice:
            if not isinstance(choice, dict) or not isinstance(choice.get("options"), list):
                errors.append(f"{where}：choice.options 必须是选项列表")
            else:
                options = choice["options"]
                if not 2 <= len(options) <= 4:
                    errors.append(f"{where}：choice.options 需要 2–4 个有效选项，不能改成直线")
                choice["prompt"] = str(choice.get("prompt") or "要怎么做？").strip()
                for option in options:
                    if not isinstance(option, dict):
                        errors.append(f"{where}：选项必须包含 text 和 goto")
                        continue
                    option["text"] = str(option.get("text") or "").strip()
                    option["goto"] = str(option.get("goto") or "").strip()
                    if not option["text"]:
                        errors.append(f"{where}：选项 text 为空，请填写按钮文字")
                    if option["goto"] not in valid:
                        errors.append(f"{where}：选项「{option['text']}」goto={option['goto'] or '（空）'}"
                                      " 不存在，请填写现有场景或结局 id")
                    targets.append(option["goto"])
        elif has_random:
            targets = scene["random_targets"]
            if (not isinstance(targets, list) or len(targets) < 2
                    or any(not isinstance(t, str) for t in targets)):
                errors.append(f"{where}：random_targets 需要至少两个场景或结局 id")
                targets = []
            elif len(set(targets)) != len(targets):
                errors.append(f"{where}：random_targets 有重复目标，请去重")
        elif has_next:
            targets = [str(scene["next"]).strip()]
        elif not branched and index + 1 < len(scenes):
            targets = [scenes[index + 1]["id"]]
        else:
            errors.append(f"{where}：缺少后续走向；请填写 next、choice 或 random_targets，"
                          "如果此处收尾请设置 ending=true")
        for target in targets:
            if target not in valid and not has_choice:
                errors.append(f"{where}：走向目标 {target or '（空）'} 不存在，请填写现有场景或结局 id")
        routes[scene["id"]] = targets
    if not errors and scenes:
        def reachable(start):
            seen, todo = set(), [start]
            while todo:
                nid = todo.pop()
                if nid not in seen:
                    seen.add(nid)
                    todo.extend(routes.get(nid, []))
            return seen
        reached = reachable(scenes[0]["id"])
        for scene in records:
            sid = scene["id"]
            if sid not in reached:
                errors.append(f"{scene_location(scene)}：从第一场无法到达，请补入线或删除多余场景")
            elif not (reachable(sid) & end_ids):
                errors.append(f"{scene_location(scene)}：走不到任何结局，请修正后续走向")
    return routes, errors
