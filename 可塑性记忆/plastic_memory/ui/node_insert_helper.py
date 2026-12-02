"""节点插入工具：从AI生成的plan插入到画布。"""

import json
from plastic_memory.constants import NARRATOR
from plastic_memory.core.flow_layout import appended_flow_positions


def insert_plan_to_canvas(editor, plan):
    """把AI生成的节点方案插入画布。

    Args:
        editor: EditorPage实例
        plan: AI生成的节点方案字典

    Returns:
        dict: 包含id_map、warnings等信息的结果
    """
    model = editor.model
    scene = editor.scene

    id_map = {}
    chars = []

    # 收集所有人物
    for n in plan["nodes"]:
        for s in n.get("segments", []):
            c = s["char"]
            if c != NARRATOR and c not in chars:
                chars.append(c)

    # 计算节点位置
    positions = appended_flow_positions(
        model.nodes,
        (n["id"] for n in plan["nodes"]),
        plan["edges"],
        width=scene.layout_width()
    )

    # 创建节点
    for n in plan["nodes"]:
        x, y = positions[n["id"]]
        nid = model.add_node(n["type"], x, y, label=n["label"])
        rec = model.nodes[nid]

        # 复制段落数据
        if n.get("segments"):
            rec["segments"] = json.loads(json.dumps(n["segments"]))

        # 复制事件属性
        if n["type"] in ("事件", "结局") and n.get("event_props"):
            rec["event_props"] = dict(n["event_props"])

        # 复制选项属性
        if n["type"] == "选项":
            if n.get("choice_text"):
                rec["choice_text"] = n["choice_text"]
            if n.get("btn_text"):
                rec["btn_text"] = n["btn_text"]

        id_map[n["id"]] = nid

    # 创建连线
    skipped = []
    for a, b in plan["edges"]:
        ok, msg = model.connect(id_map[a], id_map[b])
        if not ok:
            skipped.append(f"{a}→{b}（{msg}）")

    # 添加人物到模型
    for c in chars:
        model.add_character(c)

    # 刷新画布
    scene._sync_all()
    scene.reveal_layout_start(id_map.values())
    editor.mark_dirty()

    return {
        "id_map": id_map,
        "skipped": skipped,
        "characters": chars,
    }
