"""AI prompts, HTTP clients, and response parsing."""

from pathlib import Path
import json

from plastic_memory.ai.config import (
    AI_ROLES,
    ai_provider_conf,
    ai_role_cfg,
    ai_role_provider_conf,
)
from plastic_memory.constants import NARRATOR


OUTLINE_SYSTEM = """你是视觉小说的剧情整理师。用户会给你一段自由文本（灵感、草稿或设定），
请把它梳理成一份 Markdown 故事线，必须严格按下面的模板输出：

# 故事线：{故事标题}

## 修改指南（怎么改这份文件）
（告诉用户：① 新增事件＝复制一个「## 事件」块并改标题与段落；② 修改台词＝直接改
「段落」行里引号内的文字；③ 增删选项＝增删「→ 选项：」行；④ 标记结局＝用「## 结局」；
⑤ 调整走向＝移动「→ 选项：」行到别的事件下。指南要写得让不懂程序的人也能照做。）

## 人物
- 人物名：一句话身份（每位一行）

## 事件：{事件标题}
1. （人物名）「台词……」
2. （旁白）叙述文字……
→ 选项：{选项按钮文字}

## 结局：{结局标题}
1. （旁白）收尾文字……

要求：
· 事件块可以有多个，按故事推进顺序排列；选项行可省略（线性剧情）或多条（分支）。
· 梳理时保持用户原意与顺序，可补全明显缺失的衔接句，但不虚构用户没写的大情节。
· 每个事件 2-6 段为宜；台词精炼。整体是"可以直接照着做游戏"的骨架。"""


def story_revision_prompt(draft, recent_requests, request):
    """Carry the working draft and recent instructions through all text channels."""
    return json.dumps({
        "任务": "按本轮要求修订当前故事线，只改请求涉及的内容。"
                "本轮要求优先于旧要求。输出完整 Markdown，保留未改动的角色、台词和分支。",
        "当前故事线": draft,
        "之前的要求": recent_requests[-4:],
        "本轮要求": request,
    }, ensure_ascii=False)


OUTLINE_REVISION_SYSTEM = OUTLINE_SYSTEM + (
    "\n这是在修订一份已经存在的故事线。用户本轮明确要求的改动，包括已定的人物、"
    "事件、台词和结局，优先于以上初稿约束。保留无关内容，输出完整的新版 Markdown，"
    "不要只给修改建议或列出差异。")

NODES_SYSTEM = """你是视觉小说节点生成器。用户会给你一份 Markdown 故事线（用户可能已修改过），
请把它转换成严格 JSON，只输出 JSON 本身（不要任何解释、不要 Markdown 代码围栏）。

协议：
{"title": "故事标题",
 "nodes": [
   {"id": "E1", "type": "事件", "label": "事件标题",
    "segments": [{"char": "人物名", "text": "台词"}]},
   {"id": "C1", "type": "选项", "label": "分支", "btn_text": "选项按钮文字"},
   {"id": "END1", "type": "结局", "label": "结局标题",
    "segments": [{"char": "旁白", "text": "收尾文字"}]}
 ],
 "edges": [["E1", "C1"], ["C1", "END1"], ["E1", "E2"]]}

规则：
· type 只能是「事件」「选项」「结局」三种；不要生成开幕（已存在）。
· 事件与结局必须有 segments（照抄故事线里的段落，char 写人物名，旁白写"旁白"）。
· 选项节点没有 segments，btn_text 用故事线「→ 选项：」后面的文字。
· edges 表达走向：事件→它的选项、选项→后续事件或结局、事件→下一事件（无选项时）。
· id 用 E1/E2/C1/C2/END1 这种短代号，全局唯一。
· 忠实于故事线内容，不要自行添加新情节。"""


def ai_outline_md_path(project_path):
    """故事线 MD 的存放位置：工程目录内（跟随工程走）。"""
    return Path(project_path).parent / "故事线.md"


def _ai_cfg(settings, role="writer"):
    """返回 (provider, base, key, model)：按 AI 角色取，全部已兜底。"""
    cfg = ai_role_cfg(settings, role)
    return cfg["provider"], cfg["base"], cfg["key"], cfg["model"]


ZHIHU_THINK_ZH = "\n\n（补充要求：你的思考过程也请全部使用简体中文。）"


def ai_chat(settings, user_text, system_text, timeout=180, role="writer",
            max_tokens=4096, temperature=1.1, json_mode=False):
    """调用 OpenAI 兼容 /chat/completions，返回 (回答文本, 思考过程)。

    role：writer / director / painter 三个 AI 角色各用自己的通道与 Key。
    知乎直答通道：补 X-Request-Timestamp 头，body 只发 model/messages/stream
    三个官方保证的字段；DeepSeek / 自定义通道：保留 temperature / max_tokens，
    json_mode=True 时加 response_format（只对非知乎通道生效）。
    纯标准库 urllib 实现：不新增依赖、试玩包体积不变。错误都翻译成人话抛出。
    """
    import time
    import urllib.request
    import urllib.error
    role = role if role in AI_ROLES else "writer"
    if AI_ROLES[role]["kind"] != "text":
        raise RuntimeError(f"{AI_ROLES[role]['label']}不是文本通道，请走图像接口。")
    provider, base, key, model = _ai_cfg(settings, role)
    conf = ai_provider_conf(provider)
    if not key:
        where = conf["console"]
        raise RuntimeError(
            f"还没有填 API Key：主菜单 → 设置 → AI 工作台 → {AI_ROLES[role]['label']}，"
            f"填上{conf['label']}的 Key。"
            + (f"\n（去这里申请：{where}）" if where else ""))

    sys_text = system_text
    payload = {"model": model,
               "messages": [{"role": "system", "content": sys_text},
                            {"role": "user", "content": user_text}],
               "stream": False}
    headers = {"Content-Type": "application/json",
               "Authorization": f"Bearer {key}"}
    if conf["timestamp_header"]:
        # 知乎直答要求秒级 Unix 时间戳头
        headers["X-Request-Timestamp"] = str(int(time.time()))
        payload["messages"][0]["content"] = sys_text + ZHIHU_THINK_ZH
    if conf["extra_body"]:
        payload["temperature"] = temperature
        payload["max_tokens"] = int(max_tokens)
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(base + "/chat/completions", data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        msg = data["choices"][0]["message"]
        content = msg["content"]
        # reasoning_content 与 content 并列，是额外字段；没有也不能崩
        reasoning = ""
        if isinstance(msg, dict):
            reasoning = str(msg.get("reasoning_content") or "").strip()
        return content, reasoning
    except urllib.error.HTTPError as e:
        raise RuntimeError(_ai_http_hint(e, provider))
    except urllib.error.URLError as e:
        raise RuntimeError(f"连不上服务器：{e.reason}（检查网络或 API 地址）")
    except (KeyError, IndexError, TypeError, json.JSONDecodeError):
        raise RuntimeError("服务返回格式异常（换模型名试试）")


def painter_prompt(category, brief, style="日系赛璐璐"):
    brief = (brief or "").strip()
    if category == "bg":
        return ("日系视觉小说背景，无人物，无文字，无水印，16:9 横图；"
                f"画风：{style}；{brief}。画面下方留出放对话框的空间。")
    if category == "char_bust":
        return ("日系视觉小说角色半身像，胸口以上，肩线完整，纯白背景，"
                f"无文字，无水印；画风：{style}；{brief}。")
    if category == "item":
        return ("日系视觉小说道具图，单个物体居中，纯白背景，无文字，无水印；"
                f"画风：{style}；{brief}。")
    return ("日系视觉小说角色全身立绘，站姿，正面略侧，双脚完整，纯白背景，"
            f"无文字，无水印；画风：{style}；{brief}。")


def image_request_payload(model, prompt, size, n=1, seed=None, negative="",
                          prompt_extend=True):
    payload = {"model": model, "prompt": prompt,
               "size": str(size).replace("*", "x"),
               "n": max(1, min(6, int(n))),
               "prompt_extend": bool(prompt_extend),
               "watermark": False}
    if seed is not None:
        payload["seed"] = int(seed)
    if negative and "3.0" in str(model):
        # negative_prompt 目前只有 qwen-image-3.0 系列支持
        payload["negative_prompt"] = negative
    return payload


def _image_urls(payload):
    urls = []
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        for r in payload["data"]:
            if isinstance(r, dict) and r.get("url"):
                urls.append(str(r["url"]))
    output = payload.get("output") if isinstance(payload, dict) else None
    output = output if isinstance(output, dict) else payload if isinstance(payload, dict) else {}
    for r in output.get("results") or []:
        if isinstance(r, dict) and r.get("url"):
            urls.append(str(r["url"]))
        elif isinstance(r, str):
            urls.append(r)
    # DashScope 异步新版：output.choices[].message.content[].image
    for ch in output.get("choices") or []:
        msg = ch.get("message") if isinstance(ch, dict) else None
        for c in (msg or {}).get("content") or []:
            if isinstance(c, dict) and c.get("image"):
                urls.append(str(c["image"]))
    return urls


def parse_image_submit(data):
    """返回 (task_id, 直接结果 urls)。兼容同步/异步两种返回。"""
    out = data.get("output") if isinstance(data.get("output"), dict) else data
    tid = str((out or {}).get("task_id") or data.get("task_id") or "").strip()
    return tid, _image_urls(data)


def parse_image_task(data):
    """返回 (状态, urls, 错误消息)。状态统一大写。"""
    out = data.get("output") if isinstance(data.get("output"), dict) else data
    out = out or {}
    status = str(out.get("task_status") or out.get("status") or "").upper()
    msg = str(out.get("message") or out.get("code") or "").strip()
    return status, _image_urls(data), msg


def generate_images(settings, prompt, size="1664x928", n=1, seed=None,
                    negative="", timeout=180, poll_s=1.5, model=None, references=()):
    """调用画师后端出图，返回 [图片字节, ...]。纯 urllib，可被 mock 测试。"""
    import time
    import urllib.request
    import urllib.error
    cfg = ai_role_cfg(settings, "painter")
    conf = ai_role_provider_conf("painter", cfg["provider"])
    if not cfg["key"]:
        raise RuntimeError(
            "还没有填画师 Key：主菜单 → 设置 → AI 工作台 → 画师 AI，"
            f"填上{conf['label']}的 Key。" +
            (f"\n（去这里申请：{conf['console']}）" if conf["console"] else ""))
    base = (cfg["base"] or conf["base"]).rstrip("/")
    if not base:
        raise RuntimeError("画师接口地址是空的，请到设置里填写。")
    model_name = model or cfg["model"] or conf["model"]
    if references and not painter_supports_references(settings, model_name):
        raise RuntimeError("当前画师通道或模型不支持参考图。请切换到千问图像 3.0 或 2.1。")
    mode = conf.get("api_mode", "openai_image")
    headers = {"Content-Type": "application/json",
               "Authorization": f"Bearer {cfg['key']}"}
    if mode == "dashscope_async":
        params = {"size": str(size).replace("x", "*"),
                  "n": max(1, min(6, int(n))),
                  "prompt_extend": True, "watermark": False}
        if seed is not None:
            params["seed"] = int(seed)
        if negative and "3.0" in str(model_name):
            params["negative_prompt"] = negative
        payload = {"model": model_name,
                   "input": {"messages": [{"role": "user", "content": [
                       {"text": prompt}]}]},
                   "parameters": params}
        headers["X-DashScope-Async"] = "enable"
    else:
        payload = image_request_payload(model_name, prompt, size, n, seed,
                                        negative)
        if references:
            from plastic_memory.ai.history import REFERENCE_LIMIT, reference_data_url
            if len(references) > REFERENCE_LIMIT:
                raise RuntimeError(f"一轮最多使用 {REFERENCE_LIMIT} 张参考图。")
            images = [reference_data_url(path) for path in references]
            payload["image"] = images[0] if len(images) == 1 else images
    submit_url = base + conf.get("submit_path", "/images/generations")
    req = urllib.request.Request(
        submit_url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "ignore")[:300]
        except Exception:
            detail = ""
        raise RuntimeError(
            f"画师接口提交失败（{exc.code}）：{detail or '没有返回内容'}\n"
            f"检查 Key / 模型名 / 地址：{conf['console']}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"连不上画师接口：{exc.reason}（检查网络或 API 地址）")
    task_id, direct_urls = parse_image_submit(data)
    if not task_id and not direct_urls:
        raise RuntimeError("画师接口没有返回 task_id，也没有图片地址。")
    urls = direct_urls
    if task_id:
        task_url = base + conf.get("task_path", "/tasks/{task_id}").format(
            task_id=task_id)
        task_request = urllib.request.Request(
            task_url, headers={"Authorization": headers["Authorization"]})
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(max(0.2, float(poll_s)))
            try:
                with urllib.request.urlopen(task_request, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                raise RuntimeError(f"查询画师任务失败（{exc.code}），稍后再试。")
            status, urls, msg = parse_image_task(data)
            if status in ("SUCCEEDED", "SUCCESS", "COMPLETED"):
                break
            if status in ("FAILED", "CANCELED", "CANCELLED", "ERROR"):
                raise RuntimeError(f"画师任务失败：{msg or status}")
            urls = []
        else:
            raise RuntimeError("画师任务超时，稍后再试（生成的图可能已经扣费）。")
    if not urls:
        raise RuntimeError("画师任务完成了，但没有图片地址。")
    blobs = []
    for url in urls:
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                blobs.append(resp.read())
        except Exception as exc:
            raise RuntimeError(f"图片下载失败：{exc}")
    return blobs


def painter_supports_references(settings, model=None):
    cfg = ai_role_cfg(settings, "painter")
    return cfg["provider"] == "qwen" and (model or cfg["model"]).startswith(
        ("qwen-image-3.0", "qwen-image-2.1"))


def _ai_http_hint(err, provider):
    """把 HTTP 错误翻译成人话；知乎通道额外识别 30001 业务码。

    注意：日志与提示里不出现 Key 原值。
    """
    conf = ai_provider_conf(provider)
    where = conf["console"]
    go = f"\n（去这里检查：{where}）" if where else ""
    detail = ""
    try:
        detail = err.read().decode("utf-8", "ignore")[:400]
    except Exception:
        detail = ""

    # 知乎直答：频率超限 / 并发超限 / 当日额度耗尽，三种情况同码 30001，
    # 不能直接断言「额度用完」，要让用户自己查额度再决定。
    if "30001" in detail:
        return ("知乎直答暂时没有响应（错误码 30001）。这一个码对应三种可能：\n"
                "· 请求太频繁，等十几秒再试；\n"
                "· 同时发起的请求太多，等上一次跑完；\n"
                "· 今天的免费额度（每日 100 次）可能已经用完，北京时间 0 点重置。\n"
                f"建议先到开放平台查一下剩余额度再决定要不要重试。{go}")

    code = getattr(err, "code", 0)
    hint = {401: f"API Key 不对或没有权限（401）{go}",
            403: f"API Key 不对或没有权限（403）{go}",
            404: ("接口地址不对（404）：检查「API 地址」与「模型名」。\n"
                  f"{conf['label']}的正确地址是 {conf['base']}"),
            429: "请求太频繁或额度不足（429）：稍等再试",
            500: "服务端出错（500）：稍后再试",
            502: "服务端网关异常（502）：稍后再试",
            503: "服务暂时不可用（503）：稍后再试",
            }.get(code)
    return hint or f"服务返回错误 {code}"


NODE_TYPES_AI = {"事件", "选项", "结局"}


def parse_ai_nodes(raw):
    """把 AI 回复解析成节点方案。返回 (plan|None, 错误列表)。

    plan = {"title": str, "nodes": [...], "edges": [...]}（已去重/规范化）。
    防御 AI 幻觉：剥代码围栏、宽松找 JSON、逐项校验。
    """
    errs = []
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")                     # 剥 ```json ... ``` 围栏
        if text[:4].lower() in ("json",):
            text = text[4:]
        text = text.strip()
    if text.startswith("{") and text.endswith("}"):
        pass
    else:
        i, j = text.find("{"), text.rfind("}")
        if i >= 0 and j > i:
            text = text[i:j + 1]                   # 宽松截取最外层花括号
    try:
        data = json.loads(text)
    except Exception:
        return None, ["AI 返回的不是合法 JSON（可重试一次）"]

    nodes_raw = data.get("nodes")
    if not isinstance(nodes_raw, list) or not nodes_raw:
        return None, ["返回里没有节点（nodes 为空）"]
    seen, nodes = set(), []
    for n in nodes_raw:
        if not isinstance(n, dict):
            errs.append("跳过一个格式不对的节点"); continue
        nid = str(n.get("id") or "").strip()
        ntype = str(n.get("type") or "").strip()
        label = str(n.get("label") or "").strip() or nid
        if nid in seen:
            errs.append(f"跳过重复节点 {nid}"); continue
        if ntype not in NODE_TYPES_AI:
            errs.append(f"跳过节点 {nid}：类型「{ntype}」不合法"); continue
        segs = []
        if ntype in ("事件", "结局"):
            for s in (n.get("segments") or []):
                if not isinstance(s, dict):
                    continue
                t = str(s.get("text") or "").strip()
                if not t:
                    continue
                c = str(s.get("char") or "").strip() or NARRATOR
                segs.append({"char": c, "text": t})
            if not segs:
                errs.append(f"节点 {nid} 没有可用段落，已跳过"); continue
        rec = {"id": nid, "type": ntype, "label": label, "segments": segs}
        if ntype == "选项":
            rec["btn_text"] = str(n.get("btn_text") or "").strip()
        nodes.append(rec)
        seen.add(nid)
    if not nodes:
        return None, errs or ["没有可用节点"]

    edges, eseen = [], set()
    for e in (data.get("edges") or []):
        if not (isinstance(e, (list, tuple)) and len(e) == 2):
            continue
        a, b = str(e[0]).strip(), str(e[1]).strip()
        if a not in seen or b not in seen:
            errs.append(f"跳过连线 {a}→{b}：端点不存在"); continue
        if a == b or (a, b) in eseen:
            continue
        eseen.add((a, b))
        edges.append((a, b))
    return {"title": str(data.get("title") or "").strip(),
            "nodes": nodes, "edges": edges}, errs


def parse_director_plan(raw):
    """把 AI 回复解析成导演方案 dict；只做 JSON 层校验，语义交给 validate。"""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text[:4].lower() == "json":
            text = text[4:]
        text = text.strip()
    if not (text.startswith("{") and text.endswith("}")):
        i, j = text.find("{"), text.rfind("}")
        if i >= 0 and j > i:
            text = text[i:j + 1]
    try:
        data = json.loads(text)
    except Exception:
        return None, ["AI 返回的不是合法 JSON（可重试一次）"]
    if not isinstance(data, dict):
        return None, ["导演方案顶层不是 JSON 对象"]
    if not isinstance(data.get("scenes"), list) or not data["scenes"]:
        return None, ["导演方案里没有场（scenes 为空）"]
    return data, []
