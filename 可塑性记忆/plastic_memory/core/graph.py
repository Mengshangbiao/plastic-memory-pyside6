"""Graph data, connection rules, story decisions, and validation."""

import hashlib
import json
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from plastic_memory.ai.cards import renamed_asset
from plastic_memory.constants import APP_VERSION, NARRATOR, NODE_META, SPEAKER_COLORS
from plastic_memory.core.stage import default_event_props


OUT_TARGETS: Dict[str, Tuple[str, ...]] = {
    # 设计文档 4.3.1 连线规则表：出边目标白名单
    "开幕":     ("事件", "乱数选择"),
    "事件":     ("事件", "选项", "结局", "乱数选择"),
    "选项":     ("事件", "结局", "乱数选择"),
    "乱数选择": ("事件", "结局"),
    "结局":     (),
}


def _rename_stage(stage: Optional[Dict[str, Any]], old: str, new: str,
                  counts: Dict[str, int]) -> None:
    """一个舞台里所有引用这个名字的图片 / 差分替换，就地改名。

    Args:
        stage: 舞台数据字典
        old: 旧角色名
        new: 新角色名
        counts: 改名计数器（原地修改）
    """
    for img in (stage or {}).get("images") or []:
        got = renamed_asset(img.get("asset"), old, new)
        if got:
            img["asset"] = got
            counts["images"] += 1
        got = renamed_asset(img.get("diff_replace"), old, new)
        if got:
            img["diff_replace"] = got
            counts["images"] += 1
        for mo in img.get("motions") or []:
            if mo.get("kind") != "差分":
                continue
            got = renamed_asset(mo.get("replace"), old, new)
            if got:
                mo["replace"] = got
                counts["motions"] += 1


class GraphModel:
    """节点 / 连线的纯数据模型 + 规则引擎 + 序列化。

    Attributes:
        nodes: 节点字典，id -> {type, x, y, label, segments, ...}
        edges: 连线列表，[(src_id, dst_id)]
        characters: 角色列表，[{name, color, aliases?}]
        skin: 公用素材皮肤配置
        on_change: 数据变更回调列表
    """

    def __init__(self) -> None:
        self.nodes: Dict[str, Dict[str, Any]] = {}
        self.edges: List[Tuple[str, str]] = []
        self.characters: List[Dict[str, Any]] = []
        self.skin: Dict[str, str] = {"dialog": "SAKURA", "choice": "SAKURA"}
        self._seq: int = 0
        self._type_serial: Dict[str, int] = {}
        self.on_change: List[Callable[[], None]] = []

    # -- 基础 -------------------------------------------------------------
    def auto_id(self) -> str:
        """生成唯一节点 ID"""
        self._seq += 1
        return f"n{self._seq}"

    def _next_serial(self, ntype: str) -> int:
        """获取节点类型的下一个序号"""
        n = self._type_serial.get(ntype, 0) + 1
        self._type_serial[ntype] = n
        return n

    def add_node(self, ntype: str, x: float, y: float,
                 node_id: Optional[str] = None,
                 label: Optional[str] = None) -> str:
        """添加新节点并返回节点 ID。

        Args:
            ntype: 节点类型（开幕/事件/选项/结局/乱数选择）
            x: X 坐标
            y: Y 坐标
            node_id: 指定 ID（None=自动生成）
            label: 节点标签（None=自动生成）

        Returns:
            节点 ID
        """
        nid = node_id or self.auto_id()
        meta = NODE_META[ntype]
        if label is None:
            sn = self._next_serial(ntype)
            label = "开幕" if ntype == "开幕" else f"{ntype} {meta['prefix']}{sn:02d}"
        rec = {"type": ntype, "x": float(x), "y": float(y), "label": label,
               "segments": []}
        if ntype in ("事件", "结局"):
            rec["event_props"] = default_event_props()
        if ntype == "选项":
            rec["choice_text"] = ""
            rec["require"] = []              # 出现条件：需先选过的选项编号列表
            rec["btn_text"] = ""             # 选项按钮显示文字（空＝显示编号）
        if ntype == "开幕":
            rec["open_stage"] = {"images": []}   # 开始界面的图片布局
        self.nodes[nid] = rec
        self._changed()
        return nid

    def remove_node(self, nid: str) -> bool:
        """删除节点及其关联连线。

        Args:
            nid: 节点 ID

        Returns:
            True=删除成功，False=开幕节点不可删除
        """
        if self.nodes.get(nid, {}).get("type") == "开幕":
            return False                                   # 开幕不可删除
        self.edges = [e for e in self.edges if nid not in e]
        self.nodes.pop(nid, None)
        self._changed()
        return True

    def remove_canvas_selection(self, node_ids: List[str],
                                edges: List[Tuple[str, str]]) -> Tuple[int, int]:
        """批量删除选中的节点和连线。

        Args:
            node_ids: 要删除的节点 ID 列表
            edges: 要删除的连线列表

        Returns:
            (删除的节点数, 删除的连线数)
        """
        removed_nodes = {nid for nid in node_ids
                         if nid in self.nodes and self.nodes[nid]["type"] != "开幕"}
        selected_edges = set(edges)
        remaining_edges = [(a, b) for a, b in self.edges
                           if (a, b) not in selected_edges
                           and a not in removed_nodes and b not in removed_nodes]
        removed_edges = len(self.edges) - len(remaining_edges)
        if removed_nodes or removed_edges:
            self.edges = remaining_edges
            for nid in removed_nodes:
                del self.nodes[nid]
            self._changed()
        return len(removed_nodes), removed_edges

    # -- 人物表（设计文档 4.8） ----------------------------------------------
    def add_character(self, name: str) -> Optional[str]:
        """添加角色到人物表。

        Args:
            name: 角色名

        Returns:
            成功返回角色名，失败返回 None（空名/旁白/重名）
        """
        name = (name or "").strip()
        if not name or name == NARRATOR:
            return None
        if any(c["name"] == name for c in self.characters):
            return None
        color = SPEAKER_COLORS[len(self.characters) % len(SPEAKER_COLORS)]
        self.characters.append({"name": name, "color": color})
        self._changed()
        return name

    def remove_character(self, name: str) -> None:
        """从人物表移除角色（不影响已有台词）。"""
        self.characters = [c for c in self.characters if c["name"] != name]
        self._changed()

    def character_color(self, name: str) -> str:
        """获取角色的显示颜色。

        Args:
            name: 角色名

        Returns:
            十六进制颜色代码（如 "#FF5722"）
        """
        if name == NARRATOR:
            return "#969CA4"
        for c in self.characters:
            if c["name"] == name:
                return c["color"]
        return "#969CA4"          # 已删除的人物退回灰色，段落文字仍保留

    def character_refs(self, name: str) -> List[str]:
        """查找使用该角色的所有节点标签。

        Args:
            name: 角色名

        Returns:
            节点标签列表
        """
        refs = []
        for nid, n in self.nodes.items():
            for seg in n.get("segments", []):
                if seg.get("char") == name:
                    refs.append(n["label"])
                    break
        return refs

    def rename_character(self, old: str, new: str) -> Optional[Dict[str, int]]:
        """人物改名：人物表、台词说话人、舞台图片与差分替换一起改。

        舞台是按文件名找图的（``角色_表情.png``），只改卡片不改文件，立绘和
        差分就全成了孤儿——所以这里一处改名、处处跟着走，并把旧名字记成别名，
        故事线里再写旧名字也认得回这个人。

        Args:
            old: 旧角色名
            new: 新角色名

        Returns:
            成功返回改名统计 {characters, segments, images, motions}，
            失败返回 None（空名/相同/旁白/新名已占用）
        """
        old = (old or "").strip()
        new = (new or "").strip()
        if not old or not new or old == new:
            return None
        if old == NARRATOR or new == NARRATOR:
            return None
        if any(c.get("name") == new for c in self.characters):
            return None
        counts = {"characters": 0, "segments": 0, "images": 0, "motions": 0}
        for c in self.characters:
            if c.get("name") != old:
                continue
            c["name"] = new
            aliases = [a for a in (c.get("aliases") or []) if isinstance(a, str) and a]
            if old not in aliases:
                aliases.append(old)
            c["aliases"] = aliases
            counts["characters"] += 1
        for n in self.nodes.values():
            if n.get("type") == "开幕":
                _rename_stage(n.get("open_stage") or {}, old, new, counts)
            for seg in n.get("segments") or []:
                if seg.get("char") == old:
                    seg["char"] = new
                    counts["segments"] += 1
                _rename_stage(seg.get("stage") or {}, old, new, counts)
        self._changed()
        return counts

    # -- 规则引擎（设计文档 4.3.1 / 5.1-A5） -------------------------------
    def can_connect(self, src_id: str, dst_id: str) -> Tuple[bool, str]:
        """检查两个节点是否可以连线。

        Args:
            src_id: 源节点 ID
            dst_id: 目标节点 ID

        Returns:
            (是否可连接, 不可连接的原因)
        """
        if src_id == dst_id:
            return False, "不能连到自己。"
        s = self.nodes.get(src_id); d = self.nodes.get(dst_id)
        if not s or not d:
            return False, "目标不存在。"
        st, dt = s["type"], d["type"]
        if dt == "开幕":
            return False, "开幕是唯一起点，只能连出，不能被连入。"
        if dt not in OUT_TARGETS[st]:
            return False, f"{st}无法连向{dt}。"
        if st == "开幕" and self.out_degree(src_id) >= 1:
            return False, "开幕只能连出一条线。"
        if st == "事件" and dt != "选项":
            # 用户规则：事件除选项外只能连一根线（分支全部走选项）
            if any(e[0] == src_id and self.nodes[e[1]]["type"] != "选项" for e in self.edges):
                return False, "事件除了连向选项，只能有一条普通出线。"
        if (src_id, dst_id) in self.edges:
            return False, "这两个方块已经连过了。"
        return True, ""

    def out_degree(self, nid: str) -> int:
        """获取节点的出度（出边数量）。"""
        return sum(1 for e in self.edges if e[0] == nid)

    def connect(self, src_id, dst_id):
        ok, msg = self.can_connect(src_id, dst_id)
        if ok:
            self.edges.append((src_id, dst_id))
            self._changed()
        return ok, msg

    def disconnect(self, src_id, dst_id):
        if (src_id, dst_id) in self.edges:
            self.edges.remove((src_id, dst_id))
            self._changed()
            return True
        return False

    def _changed(self):
        for cb in self.on_change:
            cb()

    # -- 序列化（设计文档 7.3 要点式结构） ---------------------------------
    def to_dict(self):
        nodes = []
        for nid, n in self.nodes.items():
            rec = {"id": nid, "type": n["type"], "x": n["x"], "y": n["y"],
                   "label": n["label"], "segments": json.loads(json.dumps(n.get("segments", [])))}
            if n["type"] in ("事件", "结局"):
                rec["event_props"] = {**default_event_props(),
                                      **dict(n.get("event_props") or {})}
            if n["type"] == "选项":
                rec["choice_text"] = n.get("choice_text", "")
                rec["require"] = list(n.get("require") or [])
                rec["btn_text"] = n.get("btn_text", "")
            if n["type"] == "开幕":
                rec["open_stage"] = json.loads(json.dumps(n.get("open_stage") or {"images": []}))
            nodes.append(rec)
        return {
            "meta": {"app": "可塑性记忆", "version": APP_VERSION},
            "skin": dict(self.skin),
            "characters": [dict(c) for c in self.characters],
            "nodes": nodes,
            "edges": [{"from": a, "to": b} for a, b in self.edges],
        }

    def load_dict(self, data):
        """载入工程：先在全新的模型上完整解析，全部成功才替换当前数据。

        失败会抛异常而 self 保持原样——不会留下「读了一半」的半截模型。
        返回载入时被现行连线规则拦下的边 [(from, to), ...]，供老工程升级提示。
        """
        fresh = GraphModel()
        dropped = fresh._load_dict_inplace(data)
        self.nodes = fresh.nodes
        self.edges = fresh.edges
        self.characters = fresh.characters
        self.skin = fresh.skin
        self._seq = fresh._seq
        self._type_serial = fresh._type_serial
        self._changed()
        return dropped

    def _load_dict_inplace(self, data):
        if not isinstance(data, dict):
            raise ValueError("工程文件顶层不是 JSON 对象")
        self.nodes.clear(); self.edges.clear(); self._type_serial.clear(); self._seq = 0
        self.characters = [dict(c) for c in data.get("characters", [])]
        sk = data.get("skin") or {}
        self.skin = {"dialog": sk.get("dialog", "SAKURA"), "choice": sk.get("choice", "SAKURA")}
        for nd in data.get("nodes", []):
            nid = nd["id"]
            self._seq = max(self._seq, int(nid[1:]) if nid[1:].isdigit() else 0)
            rec = {"type": nd["type"], "x": float(nd["x"]),
                   "y": float(nd["y"]), "label": nd.get("label", nd["type"]),
                   "segments": [dict(s) for s in nd.get("segments", [])]}
            if nd["type"] in ("事件", "结局"):
                rec["event_props"] = {**default_event_props(),
                                      **dict(nd.get("event_props") or {})}
            if nd["type"] == "选项":
                rec["choice_text"] = nd.get("choice_text", "")
                rec["require"] = list(nd.get("require") or [])
                rec["btn_text"] = nd.get("btn_text", "")
            if nd["type"] == "开幕":
                rec["open_stage"] = json.loads(json.dumps(nd.get("open_stage") or {"images": []}))
            self.nodes[nid] = rec
            m = NODE_META[nd["type"]]
            if nd["type"] != "开幕":
                # 从 label 尾部（如 E01 / END01 / R01）恢复类型序号，避免新方块撞名
                tail = str(rec["label"]).rsplit(" ", 1)[-1]
                body = tail[len(m["prefix"]):]
                sn = int(body) if tail.startswith(m["prefix"]) and body.isdigit() else 0
                self._type_serial[nd["type"]] = max(self._type_serial.get(nd["type"], 0), sn)
        dropped = []
        for ed in data.get("edges", []):
            a, b = ed["from"], ed["to"]
            if a in self.nodes and b in self.nodes:
                ok, _ = self.can_connect(a, b)
                if ok:
                    self.edges.append((a, b))
                else:
                    dropped.append((a, b))
        self._changed()
        return dropped

    @staticmethod
    def ensure_opening(model):
        if not any(n["type"] == "开幕" for n in model.nodes.values()):
            model.add_node("开幕", 0, 0, node_id="start", label="开幕")


def out_targets(model, nid):
    return [b for a, b in model.edges if a == nid]


def in_degree(model, nid):
    return sum(1 for e in model.edges if e[1] == nid)


def node_tag(model, nid):
    """以完整节点 ID 生成稳定编号，避免短哈希碰撞或同名选项混淆。"""
    n = model.nodes[nid]
    prefix = NODE_META[n["type"]]["prefix"] if n["type"] in NODE_META else "X"
    return f"{prefix}:{nid}"


def node_tag_aliases(model, nid):
    """当前编号、旧 16 位哈希及旧名称编号；旧编号须先检查归属是否唯一。"""
    n = model.nodes[nid]
    prefix = NODE_META.get(n["type"], {}).get("prefix", "X")
    old_hash = hashlib.blake2b(str(nid).encode("utf-8"), digest_size=2).hexdigest()
    tags = {node_tag(model, nid), f"{prefix}{old_hash}"}
    legacy = n["label"].replace(n["type"], "").strip() or n["label"]
    if legacy:
        tags.add(legacy)
    return tags


def choice_tag_index(model):
    """编号到选项 ID 集合的索引；保留旧编号的歧义，当前完整编号优先。"""
    options = [nid for nid, n in model.nodes.items() if n["type"] == "选项"]
    tags = {}
    for nid in options:
        for tag in node_tag_aliases(model, nid):
            tags.setdefault(tag, set()).add(nid)
    for nid in options:
        tags[node_tag(model, nid)] = {nid}
    return tags


def choice_group(model, nid):
    """事件 nid 的同级选项组：出边目标里的全部选项，按编号排序。"""
    outs = out_targets(model, nid)
    chs = [b for b in outs if model.nodes[b]["type"] == "选项"]
    chs.sort(key=lambda b: model.nodes[b]["label"])
    straight = [b for b in outs if model.nodes[b]["type"] != "选项"]
    return chs, straight


def choice_visible(model, nid, history):
    """全部条件对应的选项都选过才出现；有歧义的旧编号不能用来解锁。"""
    req = model.nodes[nid].get("require") or []
    if not req:
        return True
    tags = choice_tag_index(model)
    return all(_req_met(model, r, history, tags) for r in req)


def _req_met(model, req_tag, history, tags=None):
    """条件与历史中的旧编号都必须唯一指向同一个选项。"""
    tags = choice_tag_index(model) if tags is None else tags
    owners = tags.get(req_tag, set())
    if len(owners) != 1:
        return False
    nid = next(iter(owners))
    return any(tag in history and tags.get(tag) == {nid}
               for tag in node_tag_aliases(model, nid))


def sibling_options(model, nid):
    """与 nid 同级的选项集合（含自己）：从同一事件连出的全部选项。

    提问文本（choice_text）按此组共用，保存时同步整组——改一处即可。
    """
    parents = {a for a, b in model.edges if b == nid}
    sibs = {nid}
    for p in parents:
        for s, t in model.edges:
            if s == p and model.nodes[t]["type"] == "选项":
                sibs.add(t)
    return sorted(sibs)


def resolve_bgm(model, nid, seg_index):
    """段落背景音解析：段落显式设置优先，默认延续，兜底用事件级背景音。

    返回 "keep"（延续当前）/ "none"（无音乐）/ BGM 文件名。
    """
    segs = model.nodes[nid].get("segments", [])
    for i in range(seg_index, -1, -1):
        v = segs[i].get("bgm", "continue")
        if v != "continue":
            return v if v else "none"
    ep = model.nodes[nid].get("event_props") or {}
    v = ep.get("bgm", "")
    return v if v else "keep"


def advance_target(model, nid, rng):
    """从 nid 前进一步：选项直通其出线；乱数随机挑一个已连接事件。

    返回 (下一节点 id 或 "__choices__" 或 None, 备注)。
    """
    outs = out_targets(model, nid)
    t = model.nodes[nid]["type"]
    if t == "选项":
        return (outs[0] if outs else None), ""
    if t == "乱数选择":
        evs = random_targets(model, nid)
        if not evs:
            return None, "乱数选择没有连到任何事件或结局"
        return rng.choice(evs), ""
    if t == "事件":
        chs, straight = choice_group(model, nid)
        if chs:
            return "__choices__", ""
        return (straight[0] if straight else None), ""
    return None, ""


def random_targets(model, nid):
    """The same random destinations are used by the editor and the player."""
    return [b for b in out_targets(model, nid)
            if model.nodes[b]["type"] in OUT_TARGETS["乱数选择"]]


def reachable_from(model, start):
    """从 start 沿出边能走到的全部节点（含 start 自己）。"""
    seen = set()
    stack = [start]
    while stack:
        nid = stack.pop()
        if nid in seen:
            continue
        seen.add(nid)
        stack.extend(out_targets(model, nid))
    return seen


def nodes_reaching(model, targets):
    """反向可达：所有能沿出边走到 targets 之一（含 targets 自己）的节点。"""
    rev = {}
    for a, b in model.edges:
        rev.setdefault(b, []).append(a)
    seen = set(targets)
    stack = list(targets)
    while stack:
        nid = stack.pop()
        for prev in rev.get(nid, ()):
            if prev not in seen:
                seen.add(prev)
                stack.append(prev)
    return seen


def _in_cycle(nid, edges, allowed):
    """只看 allowed 子图：nid 能否沿出边走回自己。"""
    seen = set()
    stack = list(edges.get(nid, ()))
    while stack:
        cur = stack.pop()
        if cur == nid:
            return True
        if cur in seen or cur not in allowed:
            continue
        seen.add(cur)
        stack.extend(edges.get(cur, ()))
    return False


def validate_game(model):
    """创建游戏前的体检：错误必须清零才可玩，警告仅提示。"""
    errors, warnings = [], []
    starts = [nid for nid, n in model.nodes.items() if n["type"] == "开幕"]
    if not starts:
        errors.append("缺少开幕方块。")
    elif not out_targets(model, starts[0]):
        errors.append("开幕还没有连线，先从开幕拉一条线。")
    ends = [nid for nid, n in model.nodes.items() if n["type"] == "结局"]
    if not any(in_degree(model, e) > 0 for e in ends):
        errors.append("没有任何结局被连接，连好至少一个结局才能创建游戏。")
    for nid, n in model.nodes.items():
        t, outs = n["type"], out_targets(model, nid)
        if t == "事件":
            chs, straight = choice_group(model, nid)
            if chs and straight:
                warnings.append(f"{n['label']} 同时连了选项与普通方块，游玩时只走选项。")
            if not outs:
                warnings.append(f"{n['label']} 是死路（没有出线）。")
            elif not n.get("segments"):
                warnings.append(f"{n['label']} 还没有写剧情文本。")
        elif t == "选项":
            if not (n.get("choice_text") or "").strip():
                warnings.append(f"{n['label']} 没有选项文本。")
            if not outs:
                warnings.append(f"{n['label']} 选了之后没有去处。")
        elif t == "乱数选择" and not outs:
            errors.append(f"{n['label']} 没有连接任何事件或结局。")
        elif t == "结局":
            if not in_degree(model, nid):
                warnings.append(f"{n['label']} 没有被连接。")
            elif not n.get("segments"):
                warnings.append(f"{n['label']} 还没有写结局文本。")

    # 全图：从开幕可达性 / 走不到结局的环 / 选项条件引用（警告为主；
    # 唯一新增阻断：结局虽然连了线，却不在开幕这条线上）
    if starts:
        start = starts[0]
        reach = reachable_from(model, start)
        ends_set = set(ends)
        to_end = nodes_reaching(model, ends_set) if ends_set else set()
        if ends and not (reach & ends_set):
            errors.append("从开幕出发走不到任何结局（结局连了线，但不在开幕这条线上）。")
        for nid, n in model.nodes.items():
            if nid not in reach:
                warnings.append(f"{n['label']} 从开幕走不到（孤立内容，玩家看不到）。")
        no_end = [nid for nid in reach
                  if model.nodes[nid]["type"] != "结局" and nid not in to_end]
        edges = {}
        for a, b in model.edges:
            edges.setdefault(a, []).append(b)
        allowed = set(no_end)
        cyc = [nid for nid in no_end if _in_cycle(nid, edges, allowed)]
        if cyc:
            names = "、".join(model.nodes[n]["label"] for n in cyc[:3])
            more = f" 等 {len(cyc)} 个方块" if len(cyc) > 3 else ""
            warnings.append(f"{names}{more} 绕成环且走不到任何结局，"
                            "玩家会卡在环里出不来。")
        tags = choice_tag_index(model)
        for nid, n in model.nodes.items():
            if n["type"] != "选项":
                continue
            for tag in n.get("require") or []:
                owners = tags.get(tag, set())
                if not owners:
                    warnings.append(
                        f"{n['label']} 的出现条件引用了不存在的编号 {tag}，"
                        "这个选项永远不会出现。")
                elif len(owners) > 1:
                    warnings.append(
                        f"{n['label']} 的出现条件使用了有歧义的旧编号 {tag}，"
                        "请重新选择具体选项。")
                elif (dep := next(iter(owners))) not in reach:
                    warnings.append(
                        f"{n['label']} 的出现条件依赖「{model.nodes[dep]['label']}」，"
                        "但它从开幕走不到。")
    return errors, warnings


def asset_refs(model, cat, name):
    """扫描工程里所有引用 (素材类别, 文件名) 的位置，返回可读清单。

    用于删除素材前的引用检查：命中越多，说明删掉后越会缺图/缺音。
    """
    if not model or not name:
        return []
    refs = []

    def note(label, where):
        refs.append(f"{label} · {where}")

    for nid, n in model.nodes.items():
        label = n.get("label") or nid
        t = n.get("type")
        if t in ("事件", "结局"):
            ep = n.get("event_props") or {}
            if cat == "bg" and ep.get("bg") == name:
                note(label, "整段背景图")
            if cat == "click" and ep.get("click") == name:
                note(label, "整段点击音")
            if cat == "bgm" and ep.get("bgm") == name:
                note(label, "整段背景音")
        stages = []
        if t == "开幕":
            stages.append(("开始界面", n.get("open_stage") or {}))
        for i, seg in enumerate(n.get("segments") or [], 1):
            if cat == "bgm" and seg.get("bgm") == name:
                note(label, f"第{i}段背景音")
            if cat == "voice" and seg.get("voice") == name:
                note(label, f"第{i}段人物音")
            stages.append((f"第{i}段", seg.get("stage") or {}))
        for where, stage in stages:
            for img in stage.get("images") or []:
                if img.get("cat") == cat and img.get("asset") == name:
                    note(label, f"{where}图片")
                for mo in img.get("motions") or []:
                    if cat in ("sfx", "click") and mo.get("sfx") == name:
                        note(label, f"{where}运动音效")
                    if (mo.get("kind") == "差分"
                            and mo.get("replace") == name
                            and (mo.get("cat") or img.get("cat")) == cat):
                        note(label, f"{where}差分替换")
    if cat == "item" and model.skin:
        for slot, key in (("dialog", "对话框"), ("choice", "选项按钮")):
            if model.skin.get(slot) == f"img:{name}":
                refs.append(f"公用素材 · {key}皮肤")
    return list(dict.fromkeys(refs))
