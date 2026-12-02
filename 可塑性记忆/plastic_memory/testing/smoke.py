"""Original logic self-checks, run with disposable application data."""

from pathlib import Path
import json
import random

from plastic_memory.ai.client import (
    NODES_SYSTEM,
    OUTLINE_SYSTEM,
    generate_images,
    image_request_payload,
    parse_ai_nodes,
    parse_director_plan,
    parse_image_submit,
    parse_image_task,
)
from plastic_memory.ai.config import AI_ROLE_ORDER, ai_role_cfg
from plastic_memory.ai.director import (
    build_asset_catalog,
    catalog_char,
    catalog_has,
    compile_director_plan,
    director_system_prompt,
    insert_director_plan,
    validate_director_plan,
)
from plastic_memory.constants import NARRATOR
from plastic_memory.core.graph import (
    GraphModel,
    advance_target,
    asset_refs,
    choice_group,
    choice_visible,
    node_tag,
    out_targets,
    resolve_bgm,
    sibling_options,
    validate_game,
)
from plastic_memory.core.stage import _stage_image
from plastic_memory.runtime.stage import Typer
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.project_io import export_playable_package, project_name_error
from plastic_memory.services.storage import save_json
from plastic_memory.testing.fixtures import isolated_data


def _run_smoke():
    """无界面逻辑自检：连线规则 + 序列化回路 + 游玩决策。"""
    m = GraphModel()
    m.add_node("开幕", 0, 0, node_id="s", label="开幕")
    e1 = m.add_node("事件", 1, 0)
    e2 = m.add_node("事件", 2, 0)
    o1 = m.add_node("选项", 3, 0)
    o2 = m.add_node("选项", 6, 6)
    r1 = m.add_node("乱数选择", 4, 0)
    d1 = m.add_node("结局", 5, 0)

    def expect(ok, msg, desc):
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {desc}" + ("" if ok else f" —— {msg}"))
        return ok

    results = [
        expect(*m.connect("s", e1), "开幕→事件 应允许"),
        expect(not m.can_connect("s", o1)[0], "", "开幕→选项 应拒绝"),
        expect(not m.can_connect("s", e2)[0], "", "开幕第二条出线 应拒绝"),
        expect(*m.connect(e1, e2), "事件→事件 应允许"),
        expect(not m.can_connect(e1, e2)[0], "", "事件→同一目标重复 应拒绝"),
        expect(not m.can_connect(e1, r1)[0], "", "事件第二条普通出线 应拒绝（除选项外只能一根）"),
        expect(*m.connect(e1, o1), "事件→选项 应允许"),
        expect(*m.connect(e1, o2), "事件→第二个选项 应允许"),
        expect(*m.connect(o1, d1), "选项→结局 应允许"),
        expect(*m.connect(e2, r1), "事件→乱数 应允许"),
        expect(*m.connect(r1, e2), "乱数→事件 应允许"),
        expect(m.can_connect(r1, d1)[0], "", "乱数→结局 应允许"),
        expect(not m.can_connect(d1, e1)[0], "", "结局→出线 应拒绝"),
        expect(not m.can_connect(e1, "s")[0], "", "连入开幕 应拒绝"),
    ]
    data = m.to_dict()
    m2 = GraphModel()
    m2.load_dict(json.loads(json.dumps(data)))
    ok_rt = len(m2.nodes) == len(m.nodes) and len(m2.edges) == len(m.edges)
    results.append(expect(ok_rt, "", "序列化回路（存→读）节点与连线数一致"))
    m.add_character("小樱")
    m.nodes[e1]["segments"] = [
        {"char": NARRATOR, "text": "夜色渐深。", "bgm": "continue",
         "text_speed": None, "font_size": 34, "voice": "",
         "stage": {"images": [_stage_image("char", "小樱.png", 800, 450, 400, 700,
                                           1.0, "char")]}},
        {"char": "小樱", "text": "「你还在吗？」", "bgm": "雨声.mp3"},
    ]
    m.nodes[e1]["segments"][0]["stage"]["images"][0]["motions"] = [
        {"kind": "变化", "dur": 800, "sfx": "风.wav", "to": {"x": 900, "y": 450, "w": 400, "h": 700}},
        {"kind": "差分", "dur": 500, "sfx": "", "replace": "小樱_笑.png", "cat": "char"},
        {"kind": "隐藏", "dur": 600, "sfx": "", "to_op": 0.0},
    ]
    m.nodes[o1]["choice_text"] = "要跟上去吗？"
    m.nodes[o1]["require"] = ["O02"]
    m.nodes[o1]["btn_text"] = "悄悄跟上去"
    m.nodes[e1]["event_props"] = {"bg": "夜街.png", "blur": True,
                                  "click": "嘀嗒.wav", "bgm": "夜雨.mp3"}
    m.nodes["s"]["open_stage"] = {
        "images": [dict(_stage_image("bg", "标题.png", 800, 450, 1600, 900, 1.0, "bg"),
                        start_button=True)]}
    m.skin = {"dialog": "night", "choice": "img:框.png"}
    m3 = GraphModel()
    m3.load_dict(json.loads(json.dumps(m.to_dict())))
    results.append(expect(len(m3.characters) == 1 and m3.characters[0]["name"] == "小樱",
                          "", "人物表序列化回路"))
    results.append(expect(m3.nodes[e1]["segments"] == m.nodes[e1]["segments"],
                          "", "剧情段落+演出+属性 序列化回路"))
    results.append(expect(m3.nodes[o1].get("choice_text") == "要跟上去吗？"
                          and m3.nodes[o1].get("require") == ["O02"]
                          and m3.nodes[o1].get("btn_text") == "悄悄跟上去",
                          "", "选项文本/条件/按钮文字 序列化回路"))
    results.append(expect(m3.nodes[e1].get("event_props", {}).get("bg") == "夜街.png"
                          and m3.nodes[e1]["event_props"].get("blur") is True,
                          "", "事件属性序列化回路"))
    results.append(expect((m3.nodes["s"].get("open_stage") or {}).get("images", [{}])[0]
                          .get("start_button") is True,
                          "", "开幕开始界面序列化回路"))
    results.append(expect(m3.skin == m.skin, "", "皮肤序列化回路"))
    results.append(expect(m.character_refs("小樱") == [m.nodes[e1]["label"]],
                          "", "人物引用扫描"))
    # -- 游玩决策 ------------------------------------------------------------
    results.append(expect(resolve_bgm(m, e1, 0) == "夜雨.mp3",
                          "", "BGM解析：段0延续→事件级背景音"))
    results.append(expect(resolve_bgm(m, e1, 1) == "雨声.mp3",
                          "", "BGM解析：段1显式设置优先"))
    chs, straight = choice_group(m, e1)
    results.append(expect(straight == [e2]
                          and len({node_tag(m, c) for c in chs}) == len(chs),
                          "", "同级选项组与普通出线（选项编号全局唯一）"))
    results.append(expect(set(sibling_options(m, o1)) == {o1, o2}
                          and set(sibling_options(m, o2)) == {o1, o2},
                          "", "同级选项集合（提问同步的目标组）"))
    results.append(expect(choice_visible(m, o1, {node_tag(m, o2)}) is True
                          and choice_visible(m, o1, set()) is False,
                          "", "选项出现条件（编号历史）"))
    # 同名选项不撞号（旧版 label 派生编号会让两个「第一回合」同号、
    # 出现条件永远成立的 bug 回归）
    m.nodes[o1]["label"] = "第一回合"
    m.nodes[o2]["label"] = "第一回合"
    t1, t2 = node_tag(m, o1), node_tag(m, o2)
    results.append(expect(t1 != t2,
                          "", "同名选项编号不同（新短码不撞号）"))
    m.nodes[o1]["require"] = [t1]                    # 只认第一个选项
    results.append(expect(choice_visible(m, o1, {t2}) is False
                          and choice_visible(m, o1, {t1}) is True,
                          "", "同名单号条件：选另一个不算选过本选项（旧 bug 已修）"))
    # 旧码兼容语义：同名歧义下旧码不生效（旧码本就分不清同名选项）；
    # 无歧义（唯一选项用该旧码）时按别名命中兼容
    m.nodes[o1]["require"] = ["第一回合"]
    results.append(expect(choice_visible(m, o1, {t2}) is False,
                          "", "旧码歧义保护：同名下旧 label 码不复活旧 bug"))
    m.nodes[o2]["label"] = "选项 O02"                    # 解除同名歧义
    m.nodes[o1]["require"] = ["第一回合"]                # 旧码＝o1 唯一旧码
    results.append(expect(choice_visible(m, o1, {t1}) is True
                          and choice_visible(m, o1, {t2}) is False,
                          "", "旧 label 码兼容：无歧义时命中别名即算选过"))
    m.nodes[o1]["require"] = ["O02"]                # 还原旧断言路径
    m.nodes[o1]["label"] = "选项 O01"
    nid, _ = advance_target(m, o1, random.Random(1))
    results.append(expect(nid == d1, "", "选项直通其出线"))
    rng = random.Random(7)
    picks = {advance_target(m, r1, rng)[0] for _ in range(20)}
    results.append(expect(picks == {e2}, "", "乱数选择只挑已连接事件"))
    errs, warns = validate_game(m)
    results.append(expect(len(errs) == 0, str(errs), "完整流程校验通过（可创建游戏）"))
    m4 = GraphModel()
    GraphModel.ensure_opening(m4)
    errs4, _ = validate_game(m4)
    results.append(expect(len(errs4) >= 2, "", "空画布校验应报错（开幕无出线+无结局被连）"))
    # Typer 速度映射
    results.append(expect(Typer.interval_ms(0) > Typer.interval_ms(100)
                          and Typer.interval_ms(50) > 0,
                          "", "文字速度→打字间隔映射单调"))
    # -- AI 节点解析器（parse_ai_nodes） ------------------------------------
    good = '''{"title":"测试故事","nodes":[
        {"id":"E1","type":"事件","label":"初遇","segments":[
            {"char":"小樱","text":"你好"},{"char":"旁白","text":"夜色。"}]},
        {"id":"C1","type":"选项","label":"分支","btn_text":"跟上去"},
        {"id":"END1","type":"结局","label":"暖","segments":[
            {"char":"旁白","text":"完"}]}],
        "edges":[["E1","C1"],["C1","END1"]]}'''
    plan, errs = parse_ai_nodes(good)
    ok_p = plan is not None and len(plan["nodes"]) == 3 \
        and plan["nodes"][0]["segments"][0]["char"] == "小樱" \
        and plan["nodes"][1]["btn_text"] == "跟上去" \
        and plan["edges"] == [("E1", "C1"), ("C1", "END1")]
    results.append(expect(ok_p, str(errs), "AI解析：合法JSON转方案（段落/选项/连线齐全）"))
    # 带代码围栏与前后杂字 → 宽松剥离
    fenced = '好的，以下是结果：\n```json\n' + good + '\n```'
    plan2, _ = parse_ai_nodes(fenced)
    results.append(expect(plan2 is not None and len(plan2["nodes"]) == 3,
                          "", "AI解析：剥代码围栏与杂字"))
    # 非法节点防御：坏类型/空段落/坏边/重复id
    bad = '''{"nodes":[
        {"id":"X1","type":"开幕","label":"不应出现","segments":[]},
        {"id":"E1","type":"事件","label":"空段落","segments":[]},
        {"id":"E2","type":"事件","label":"正常","segments":[{"char":"旁白","text":"有"}]},
        {"id":"E2","type":"事件","label":"重复id","segments":[{"char":"旁白","text":"也"}]},
        {"id":"END1","type":"结局","label":"结","segments":[{"text":"无人物默认旁白"}]}],
        "edges":[["E2","不存在"],["END1","E2"],["E2","END1"],["E2","END1"]]}'''
    plan3, errs3 = parse_ai_nodes(bad)
    ok_b = plan3 is not None and {n["id"] for n in plan3["nodes"]} == {"E2", "END1"} \
        and plan3["edges"] == [("END1", "E2"), ("E2", "END1")] \
        and plan3["nodes"][1]["segments"][0]["char"] == NARRATOR \
        and any("类型" in e for e in errs3) and any("没有可用段落" in e for e in errs3)
    results.append(expect(ok_b, str(errs3),
                          "AI解析：坏类型/空段落/坏边/重复id 全部防御"
                          "（语义非法连线留给插入时规则拦截）"))
    results.append(expect(parse_ai_nodes("完全不是JSON")[0] is None,
                          "", "AI解析：非JSON返回 None"))
    # 提示词契约：MD 必带修改指南模板，JSON 协议三类型
    results.append(expect("修改指南" in OUTLINE_SYSTEM and "## 事件" in OUTLINE_SYSTEM
                          and "→ 选项" in OUTLINE_SYSTEM and "## 结局" in OUTLINE_SYSTEM,
                          "", "AI提示词：梳理模板含修改指南/事件/选项/结局"))
    results.append(expect('"事件"' in NODES_SYSTEM and '"选项"' in NODES_SYSTEM
                          and '"结局"' in NODES_SYSTEM and "btn_text" in NODES_SYSTEM,
                          "", "AI提示词：节点协议含三类型与btn_text"))
    # -- 三个 AI 角色：通道/Key 分开，老配置归编剧 --------------------------
    empty_roles = {}
    results.append(expect(
        ai_role_cfg(empty_roles, "writer")["provider"] == "zhihu"
        and ai_role_cfg(empty_roles, "director")["provider"] == "deepseek"
        and ai_role_cfg(empty_roles, "painter")["provider"] == "qwen"
        and ai_role_cfg(empty_roles, "painter")["model"] == "qwen-image-3.0",
        "", "AI角色：未配置时各自落到默认通道"))
    legacy_ai = {"ai_provider": "deepseek", "ai_api_key_deepseek": "sk-legacy",
                 "ai_base_url": "https://api.deepseek.com", "ai_model": "deepseek-chat"}
    results.append(expect(
        ai_role_cfg(legacy_ai, "writer")["key"] == "sk-legacy"
        and ai_role_cfg(legacy_ai, "director")["key"] == ""
        and ai_role_cfg(legacy_ai, "painter")["key"] == "",
        "", "AI角色：老配置归编剧，导演/画师不误用旧 Key"))
    three = {"ai_roles": {
        "writer": {"provider": "zhihu", "key": "zh-w",
                   "keys": {"zhihu": "zh-w"}},
        "director": {"provider": "deepseek", "key": "sk-d",
                     "keys": {"deepseek": "sk-d"}},
        "painter": {"provider": "qwen", "key": "dash-p",
                    "keys": {"qwen": "dash-p"}},
    }}
    results.append(expect(
        [ai_role_cfg(three, r)["key"] for r in AI_ROLE_ORDER]
        == ["zh-w", "sk-d", "dash-p"],
        "", "AI角色：三把 Key 各归各、互不覆盖"))
    # -- 工程命名：合法/非法 -------------------------------------------------
    results.append(expect(
        not project_name_error("雨夜便利店")
        and not project_name_error("小樱的故事 2")
        and "不能包含" in project_name_error("坏/名字")
        and "保留名" in project_name_error("CON")
        and "不能为空" in project_name_error("   "),
        "", "工程命名：合法名放行，非法字符与保留名被拦下"))
    # -- 存档安全：原子写 / 上一版备份 / 读坏不落库 ---------------------------
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        p = td / "project.json"
        save_json(p, {"v": 1}, backup=False)
        results.append(expect(p.exists() and not (td / "project.json.tmp").exists(),
                              "", "原子写：首次保存落盘且无残留 .tmp"))
        save_json(p, {"v": 2}, backup=True)
        bak = td / "project.json.bak"
        results.append(expect(bak.exists()
                              and json.loads(bak.read_text("utf-8"))["v"] == 1,
                              "", "原子写：再次保存把上一版留在 .bak"))
        results.append(expect(json.loads(p.read_text("utf-8"))["v"] == 2,
                              "", "原子写：新内容已顶替旧文件"))

        keep = GraphModel()
        keep.add_node("事件", 0, 0)
        before = (len(keep.nodes), list(keep.edges))
        raised = False
        try:
            keep.load_dict({"nodes": [{"id": "x", "type": "不存在的类型",
                                       "x": 0, "y": 0}], "edges": []})
        except Exception:
            raised = True
        after = (len(keep.nodes), list(keep.edges))
        results.append(expect(raised and before == after, "",
                              "读坏不落库：坏数据抛错且旧模型分毫不动"))

        bad_edge = GraphModel()
        dropped = bad_edge.load_dict({
            "nodes": [{"id": "n1", "type": "结局", "x": 0, "y": 0, "label": "结局 END01"},
                      {"id": "n2", "type": "事件", "x": 0, "y": 0, "label": "事件 E01"}],
            "edges": [{"from": "n1", "to": "n2"}],      # 结局不能出线
        })
        results.append(expect(len(dropped) == 1 and len(bad_edge.edges) == 0, "",
                              "载入：不符合现行规则的旧连线被拦下并上报"))
        results.append(expect(bad_edge._type_serial.get("事件") == 1
                              and bad_edge._type_serial.get("结局") == 1, "",
                              "载入：E01/END01 的序号都能恢复（新方块不撞名）"))
        bad_edge.add_node("事件", 0, 0)
        results.append(expect(bad_edge.nodes["n3"]["label"] == "事件 E02", "",
                              "载入后新建方块序号顺延、不重名"))

        # -- 导出可玩包：目录结构 / 播放器附带 / 启动脚本编码 -----------------
        proj = td / "导出测试"
        (proj / "assets" / "bg").mkdir(parents=True)
        (proj / "assets" / "bg" / "a.png").write_bytes(b"png")
        sm = GraphModel()
        GraphModel.ensure_opening(sm)
        save_json(proj / "project.json", sm.to_dict(), backup=False)
        pack = export_playable_package(proj / "project.json", sm, td / "out")
        results.append(expect(
            (pack / "game" / "project.json").is_file()
            and (pack / "game" / "assets" / "bg" / "a.png").is_file()
            and (pack / "game" / "saves").is_dir()
            and (pack / "玩法说明.txt").is_file(),
            "", "导出：工程/素材/空存档/说明 齐全"))
        results.append(expect(not (pack / "启动游戏.bat").exists(), "",
                              "导出：没播放器时不写启动 bat"))
        fake = td / "fake"
        (fake / "_internal").mkdir(parents=True)
        (fake / "p.exe").write_bytes(b"MZ")
        pack2 = export_playable_package(proj / "project.json", sm, td / "out2",
                                        player_exe=fake / "p.exe")
        bat = pack2 / "启动游戏.bat"
        results.append(expect((pack2 / "play" / "game.exe").is_file()
                              and (pack2 / "play" / "_internal").is_dir(),
                              "", "导出：播放器与 _internal 一起进包"))
        results.append(expect(bat.exists() and bat.read_bytes().isascii()
                              and "--play" in bat.read_text("ascii"),
                              "", "导出：启动 bat 纯 ASCII 且用 --play"))
        results.append(expect(not list((td / "out").glob("*.building")), "",
                              "导出：不留 .building 半成品"))

        # -- 全图校验：可达性 / 环 / 条件引用 -----------------------------
        gv = GraphModel()
        gv.add_node("开幕", 0, 0, node_id="s", label="开幕")
        ge1 = gv.add_node("事件", 0, 0)
        go1 = gv.add_node("选项", 0, 0)
        go2 = gv.add_node("选项", 0, 0)
        gtrap = gv.add_node("事件", 0, 0)
        gfin = gv.add_node("结局", 0, 0)
        gorphan = gv.add_node("事件", 0, 0)
        gv.connect("s", ge1)
        gv.connect(ge1, go1)
        gv.connect(ge1, go2)
        gv.connect(go1, gtrap)
        gv.connect(gtrap, go1)          # 环：go1 ↔ gtrap，没有出口到结局
        gv.connect(go2, gfin)
        gv.nodes[go2]["require"] = ["Onotexist"]
        gv.nodes[go2]["choice_text"] = "继续"
        gv.nodes[go1]["choice_text"] = "留下"
        gerrs, gwarns = validate_game(gv)
        gtext = "\n".join(gwarns)
        results.append(expect(not gerrs, str(gerrs),
                              "全图校验：有活路时不误报阻断"))
        results.append(expect("绕成环且走不到任何结局" in gtext, "",
                              "全图校验：走不到结局的环被点名"))
        results.append(expect(gtext.count("从开幕走不到（孤立内容") >= 1, "",
                              "全图校验：孤立节点提醒"))
        results.append(expect("不存在的编号" in gtext, "",
                              "全图校验：选项条件引用缺号被点名"))

        gv2 = GraphModel()
        gv2.add_node("开幕", 0, 0, node_id="s", label="开幕")
        ga = gv2.add_node("事件", 0, 0)
        gb = gv2.add_node("事件", 0, 0)
        gend = gv2.add_node("结局", 0, 0)
        gv2.connect("s", ga)
        gv2.connect(gb, gend)           # 结局连了线，但不在开幕这条线上
        gerrs2, _ = validate_game(gv2)
        results.append(expect(any("走不到任何结局" in e for e in gerrs2), "",
                              "全图校验：结局不可达时阻断并说明原因"))

        # -- 素材引用检查 -------------------------------------------------
        ar = GraphModel()
        ar.add_node("开幕", 0, 0, node_id="s", label="开幕")
        an = ar.add_node("事件", 0, 0)
        ar.nodes["s"]["open_stage"] = {"images": [{"cat": "item", "asset": "框.png"}]}
        ar.nodes[an]["event_props"] = {"bg": "夜街.png", "blur": False,
                                       "click": "嘀嗒.wav", "bgm": ""}
        ar.nodes[an]["segments"] = [{
            "char": NARRATOR, "text": "雨。", "bgm": "夜雨.mp3",
            "text_speed": None, "font_size": 34, "voice": "雨声.mp3",
            "stage": {"images": [{"cat": "bg", "asset": "夜街.png"}]},
        }]
        ar.skin = {"dialog": "img:框.png", "choice": "SAKURA"}
        r1 = asset_refs(ar, "bg", "夜街.png")
        r2 = asset_refs(ar, "bgm", "夜雨.mp3")
        r3 = asset_refs(ar, "voice", "雨声.mp3")
        r4 = asset_refs(ar, "item", "框.png")
        ar.nodes[an]["segments"][0]["stage"]["images"][0]["motions"] = [
            {"kind": "变化", "dur": 300, "sfx": "风.wav", "to": {}}]
        r5 = asset_refs(ar, "sfx", "风.wav")
        results.append(expect(len(r1) == 2 and any("整段背景图" in x for x in r1)
                              and any("第1段图片" in x for x in r1), str(r1),
                              "素材引用：整段背景 + 段落舞台图 都会被扫到"))
        results.append(expect(len(r2) >= 1 and len(r3) == 1 and len(r4) == 2, "",
                              "素材引用：背景音/人物音/皮肤自定义图"))
        results.append(expect(len(r5) == 1 and "运动音效" in r5[0], str(r5),
                              "素材引用：运动同步音效也会被扫到"))
        results.append(expect(asset_refs(ar, "bg", "没这张.png") == [], "",
                              "素材引用：未使用素材返回空（可放心删）"))

    # -- 导演三件套：素材目录 / 方案校验 / 编译 ----------------------------
    with tempfile.TemporaryDirectory() as td3:
        td3 = Path(td3)
        root3 = td3 / "proj"
        for _cat in ("char", "bg", "item", "bgm", "click", "sfx"):
            (root3 / "assets" / _cat).mkdir(parents=True)
        for _fn in ("小樱.png", "小樱_笑.png", "小樱_半身.png",
                    "小樱_半身_笑.png", "绫音.png"):
            (root3 / "assets" / "char" / _fn).write_bytes(b"x")
        (root3 / "assets" / "bg" / "夜街.png").write_bytes(b"x")
        (root3 / "assets" / "item" / "伞.png").write_bytes(b"x")
        (root3 / "assets" / "bgm" / "夜雨.mp3").write_bytes(b"x")
        (root3 / "assets" / "click" / "嘀嗒.wav").write_bytes(b"x")
        dm = GraphModel()
        dm.add_character("小樱")
        dm.add_character("绫音")
        dcat = build_asset_catalog(dm, AssetManager(root3 / "project.json"))
        c = catalog_char(dcat, "小樱")
        results.append(expect(
            c and c["full"] == "小樱.png" and c["bust"] == "小樱_半身.png"
            and c["exprs"].get("笑") == "小樱_笑.png"
            and c["bust_exprs"].get("笑") == "小樱_半身_笑.png",
            "", "素材目录：全身/半身/表情/半身表情自动归组"))
        results.append(expect(
            catalog_has(dcat, "bg", "夜街.png")
            and catalog_has(dcat, "item", "伞.png")
            and catalog_has(dcat, "click", "嘀嗒.wav")
            and not catalog_has(dcat, "bg", "没有.png"),
            "", "素材目录：存在性与缺件判断"))

        good = {
            "title": "导演测试",
            "cast": [{"name": "小樱"}],
            "scenes": [
                {"id": "S1", "label": "雨夜", "bg": "夜街.png",
                 "bgm": "夜雨.mp3", "click": "嘀嗒.wav",
                 "beats": [
                     {"speaker": "旁白", "text": "雨。",
                      "shots": [{"asset": "夜街.png", "frame": "bg_full"}]},
                     {"speaker": "小樱", "expr": "笑", "text": "「你来了。」",
                      "shots": [{"char": "小樱", "frame": "char_left",
                                 "enter": "fade"}],
                      "motion": "push_in"},
                     {"speaker": "小樱", "text": "长" * 90 + "。", "shots": []},
                 ],
                 "choice": {"prompt": "走吗？", "options": [
                     {"text": "走", "goto": "S2"},
                     {"text": "留", "goto": "E1"}]}},
                {"id": "S2", "label": "离开", "bg": "continue", "ending": True,
                 "beats": [{"speaker": "旁白", "text": "她走了。", "shots": []}]},
            ],
            "endings": [{"id": "E1", "label": "留下", "text": "雨停了。"}],
        }
        fixed, derr, dwarn, dneed = validate_director_plan(good, dcat)
        results.append(expect(not derr and not dneed, str(derr) + str(dneed),
                              "导演校验：完整方案零错误、零缺件"))
        comp = compile_director_plan(good, dcat)
        dn = {n["id"]: n for n in comp["nodes"]}
        results.append(expect(
            not comp["errors"] and dn["D1"]["type"] == "事件"
            and dn["D1"]["event_props"]["bg"] == "夜街.png"
            and len([n for n in comp["nodes"] if n["type"] == "选项"]) == 2
            and len([n for n in comp["nodes"] if n["type"] == "结局"]) == 2,
            str(comp["errors"]), "导演编译：事件/选项/结局节点齐全"))
        results.append(expect(
            ("D1", "C1") in comp["edges"] and ("C1", "END2") in comp["edges"]
            and ("D1", "C2") in comp["edges"] and ("C2", "END3") in comp["edges"],
            str(comp["edges"]), "导演编译：选项分叉连线正确"))
        segs = dn["D1"]["segments"]
        results.append(expect(len(segs) == 4, str(len(segs)),
                              "导演编译：90 字台词自动拆成两段（本场共 4 段）"))
        char_img = segs[1]["stage"]["images"][0]
        results.append(expect(
            char_img["w"] == 400 and char_img["appear"] == "fade"
            and char_img["motions"]
            and abs(char_img["motions"][0]["to"]["w"] - 432) < 0.01,
            str(char_img), "导演编译：push_in 写起始尺寸 + 末状态，不吞动画"))
        results.append(expect(segs[2]["stage"]["images"] == [], "",
                              "导演编译：同一机位不重复写图（舞台继承）"))
        end_node = dn["END2"]
        results.append(expect(
            end_node["event_props"]["bg"] == "夜街.png"
            and end_node["segments"][0]["stage"]["images"][0]["asset"] == "夜街.png",
            str(end_node.get("event_props")),
            "导演编译：bg=continue 继承上一场背景，不会变黑"))
        p_import = director_system_prompt(dcat, allow_generated=False)
        p_gen = director_system_prompt(dcat, allow_generated=True)
        results.append(expect(
            "只用已导入素材" in p_import and "needs_assets 必须是空数组" in p_import
            and "小樱" in p_import and "夜街.png" in p_import,
            "", "导演提示词：只用导入素材模式含目录与禁用缺件规则"))
        results.append(expect(
            "允许画师补素材" in p_gen and "needs_assets" in p_gen
            and "need:A1" in p_gen and "char_bust" in p_gen,
            "", "导演提示词：允许生图模式含 needs_assets 协议"))
        gm = GraphModel()
        GraphModel.ensure_opening(gm)
        rep = insert_director_plan(gm, comp)
        gerr, _gwarn = validate_game(gm)
        start = next(nid for nid, n in gm.nodes.items() if n["type"] == "开幕")
        results.append(expect(
            not gerr and len(rep["id_map"]) == len(comp["nodes"])
            and not rep["skipped_edges"] and bool(out_targets(gm, start)),
            str(gerr) + str(rep["skipped_edges"]),
            "导演插入：写入画布、连好开幕、通过发布体检"))

        # -- 画师接口：请求体 / 同步出图 / 异步返回解析（mock，不联网） ------
        img_set = {"ai_roles": {"painter": {
            "provider": "qwen", "key": "sk-painter",
            "base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "model": "qwen-image-3.0"}}}
        payload = image_request_payload("qwen-image-3.0", "雨夜",
                                        "1664x928", n=2, seed=7, negative="文字")
        results.append(expect(
            payload["model"] == "qwen-image-3.0"
            and payload["prompt"] == "雨夜"
            and payload["negative_prompt"] == "文字"
            and payload["size"] == "1664x928"
            and payload["n"] == 2 and payload["seed"] == 7,
            "", "画师：请求体含模型/提示词/尺寸/张数/seed"))
        tid, direct = parse_image_submit({"output": {"task_id": "t1"}})
        st, urls, _msg = parse_image_task(
            {"output": {"task_status": "SUCCEEDED",
                        "choices": [{"message": {"content": [
                            {"image": "https://img/y.png"}]}}]}})
        fail_st, _, fail_msg = parse_image_task(
            {"output": {"task_status": "FAILED", "message": "审核拒绝"}})
        results.append(expect(
            tid == "t1" and not direct and st == "SUCCEEDED"
            and urls == ["https://img/y.png"] and fail_st == "FAILED"
            and "审核" in fail_msg,
            "", "画师：任务提交/新版完成/失败三种返回都能解析"))

        import urllib.request as _img_urllib
        _orig_open = _img_urllib.urlopen
        _img_calls = []

        class _ImgResp:
            def __init__(self, data):
                self._data = (json.dumps(data).encode("utf-8")
                              if isinstance(data, dict) else data)

            def read(self):
                return self._data

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

        def _fake_img_open(req, timeout=None):
            url = getattr(req, "full_url", str(req))
            _img_calls.append((url, getattr(req, "data", None),
                               getattr(req, "headers", {})))
            if "/images/generations" in url:
                return _ImgResp({"data": [{"url": "https://img/x.png"}]})
            return _ImgResp(b"PNGDATA")

        _img_urllib.urlopen = _fake_img_open
        try:
            blobs = generate_images(img_set, "雨夜", size="1664x928",
                                    n=1, seed=7, poll_s=0.01, timeout=5)
        finally:
            _img_urllib.urlopen = _orig_open
        submit = next((c for c in _img_calls
                       if "/images/generations" in c[0]), None)
        bodies = json.loads(submit[1].decode("utf-8")) if submit and submit[1] else {}
        headers = {str(k).lower(): v for k, v in (submit[2] or {}).items()}
        results.append(expect(
            blobs == [b"PNGDATA"] and bodies.get("model") == "qwen-image-3.0"
            and bodies.get("prompt") == "雨夜"
            and bodies.get("seed") == 7
            and "authorization" in headers
            and "x-dashscope-async" not in headers,
            str(_img_calls[:2]), "画师：同步出图→下载全链路（mock）"))
        try:
            generate_images({"ai_roles": {"painter": {"provider": "qwen",
                                                       "key": ""}}}, "x")
            no_key = False
        except RuntimeError as exc:
            no_key = "画师 Key" in str(exc)
        results.append(expect(no_key, "", "画师：未填 Key 时给出人话指引"))

        bad = {
            "scenes": [
                {"id": "S1", "label": "开场", "bg": "没有.png",
                 "beats": [{"speaker": "绫音", "text": "我没有半身图。",
                            "shots": [{"char": "绫音",
                                       "frame": "char_close"}]}],
                 "choice": {"prompt": "？", "options": [
                     {"text": "走", "goto": "S2"},
                     {"text": "坏", "goto": "不存在"}]}},
                {"id": "S2", "label": "结束", "ending": True,
                 "beats": [{"speaker": "旁白", "text": "完。", "shots": []}]},
            ],
        }
        _, berr, bwarn, bneed = validate_director_plan(bad, dcat)
        btext = "\n".join(bwarn)
        results.append(expect(
            any("goto=不存在" in e for e in berr) and "不在素材库" in btext
            and "半身" in btext and any(n["cat"] == "bg" for n in bneed),
            btext, "导演校验：坏 goto 阻止插入，坏素材/缺半身仍能降级并上报"))
        bad["scenes"][0]["choice"] = None
        bcomp = compile_director_plan(bad, dcat)
        bimg = bcomp["nodes"][0]["segments"][0]["stage"]["images"][0]
        results.append(expect(bimg["w"] == 400 and bimg["x"] == 800, str(bimg),
                              "导演编译：缺半身时特写降级为中景"))

        no_end = {"scenes": [{"id": "S1", "beats": [
            {"speaker": "旁白", "text": "只有开场。", "shots": []}]}]}
        _, nerr, _, _ = validate_director_plan(no_end, dcat)
        results.append(expect(any("没有结局" in e for e in nerr), str(nerr),
                              "导演校验：没有结局直接阻断"))
        raw = "```json\n{\"scenes\": [{\"id\": \"S1\"}]}\n```"
        parsed, perr = parse_director_plan(raw)
        results.append(expect(parsed is not None and not perr, str(perr),
                              "导演解析：能剥 Markdown 代码围栏"))

    print(f"\nsmoke: {'ALL PASS' if all(results) else 'FAILED'} ({sum(results)}/{len(results)})")
    return 0 if all(results) else 1


def run_smoke():
    """Run the original checks using disposable application data."""
    with isolated_data():
        return _run_smoke()
