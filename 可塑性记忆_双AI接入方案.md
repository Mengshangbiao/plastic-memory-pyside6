# 《可塑性记忆》双 AI 接入方案：画师 + 导演

> 版本：2026-11-15 · 目标版本 0.7 · 截稿 2026-12-07
> 适用代码：`可塑性记忆.py`（V0.6，约 1.27 万行，PySide6 单文件）
> 现有 AI：知乎直答 / DeepSeek（文本），`ai_chat` + `AiStoryWorker` + `parse_ai_nodes`
> 本轮定稿：画师 = 千问（百炼），导演 = DeepSeek；不做本地大模型

---

## 0. 结论先行

**做两个 AI，但不要让它们直接“画像素”或“写坐标”。**

| 角色 | 负责 | 不负责 | 后端 |
|---|---|---|---|
| **导演 AI** | 分场、分镜、台词节奏、选角、选素材、给演出意图 | 不生成坐标、不生成动画曲线、不发明素材 | DeepSeek（可切回知乎直答） |
| **画师 AI** | 按规格生成背景 / 立绘 / 半身 / 道具，并入库 | 不决定剧情、不决定镜头 | 千问 `qwen-image` + `qwen-image-edit`（百炼） |

三个关键取舍：

1. **导演只说“镜头语言”，编译器负责翻译成坐标。**
   导演输出 `frame: "char_left"`、`motion: "push_in"`，而不是 `x=470,y=470,w=400,h=700`。
   依据：Ren'Py 的 `show / at / transform / with` 就是把演出抽象成语义层，坐标属于舞台层；这也是视觉小说工业管线的分工。

2. **素材目录（Catalog）是两个 AI 之间唯一的合同。**
   导演只能从目录里选；目录里没有的，写进 `needs_assets` 交给画师。画师产出入库后目录自动变大。
   依据：检索增强生成（RAG）的“只依据给定上下文回答”，以及工具调用里的“只允许调用已注册函数”。

3. **两个 AI 都不直接改工程，必须经过预览和确认。**
   和你现在“AI 生成 MD → 人改 → 再生成节点”的思路一致：AI 给方案，人保留最终决定权。

### 0.5 当前进度（2026-11-15）

- **已实现**：设置页拆成「编剧 / 导演 / 画师」三个页签，各自独立的通道、地址、模型、Key；旧 `ai_provider / ai_api_key_*` 自动归入编剧，不丢 Key；`ai_chat` 支持 `role`、`json_mode`、`max_tokens`。截图：[docs/AI三角色设置.png](docs/AI三角色设置.png)
- **已实现（纯函数，不联网）**：`build_asset_catalog` 素材目录；`parse_director_plan` / `validate_director_plan` / `compile_director_plan` 导演方案三件套；`--smoke` 82 条断言覆盖归组、坏素材修复、坏 goto、缺半身降级、文本拆分、舞台继承、运动起始/末状态、分支连线、编译结果插入后过发布体检。
- **已实现（导演闭环）**：`director_system_prompt`（素材目录注入 + 封闭镜头语言 + 两种素材来源规则）、`insert_director_plan`、`DirectorWorker`、`DirectorDialog`（读故事线、方案树预览、插入画布）；编辑器顶栏新增「AI 导演」。素材来源选项：`只用已导入素材` / `允许画师生成缺失素材`，落在 `settings.json` 的 `director_asset_mode`。截图：[docs/AI导演对话框.png](docs/AI导演对话框.png)
- **已实现（画师闭环）**：千问 OpenAI 兼容接口 `POST /compatible-mode/v1/images/generations` 同步出图 → 下载 → 入 assets → 立绘/道具 rembg 抠图 → 刷新素材架；`PainterDialog` 四类预设、seed、张数、画风；导演缺件的「让画师补素材」会把 brief 带进画师页。截图：[docs/AI画师对话框.png](docs/AI画师对话框.png)
- **待实现**：needs_assets 补完后的自动回填（现在提示重新生成导演方案）、逐场勾选插入、角色一致性参考图。

### 0.6 三个角色的配置（已落地）

`settings.json` 新增 `ai_roles`，每个角色一条配置：

```json
{
  "ai_roles": {
    "writer":   {"provider": "zhihu",    "base": "https://developer.zhihu.com/v1",
                 "model": "zhida-thinking-1p5", "key": "…",
                 "keys": {"zhihu": "…", "deepseek": "…"}},
    "director": {"provider": "deepseek", "base": "https://api.deepseek.com",
                 "model": "deepseek-chat", "key": "…",
                 "keys": {"deepseek": "…"}},
    "painter":  {"provider": "qwen",     "base": "https://dashscope.aliyuncs.com/api/v1",
                 "model": "qwen-image", "key": "…",
                 "keys": {"qwen": "…"}}
  },
  "ai_provider": "zhihu",
  "ai_base_url": "https://developer.zhihu.com/v1",
  "ai_model": "zhida-thinking-1p5",
  "ai_api_key": "…"
}
```

规则：

- 每个角色有自己的 `provider / base / model / key / keys`，切换角色、切换通道互不覆盖。
- 编剧角色同时回写旧的 `ai_provider / ai_base_url / ai_model / ai_api_key / ai_api_key_*`，旧脚本、旧测试、旧工程继续可用。
- 老 `settings.json` 没有 `ai_roles` 时：编剧按旧字段迁移；导演默认 DeepSeek、画师默认千问，Key 留空，强制分开填。
- `ai_chat(settings, ..., role="writer"|"director", json_mode=..., max_tokens=...)`；画师不走 `ai_chat`，走 `ImageBackend`。

### 0.7 导演三件套的纯函数契约（已落地）

```python
catalog = build_asset_catalog(model, assets)
# {"chars":[{name,color,full,bust,exprs,bust_exprs}], "bgs":[…],
#  "items":[…], "bgms":[…], "click":[…], "sfx":[…]}

plan, json_errors = parse_director_plan(ai_reply)

fixed, errors, warnings, needs = validate_director_plan(plan, catalog)
# 能修的已经写进 fixed：清坏素材、删坏 goto、特写降级、空台词剔除、
# 说话人回旁白、超过 2 个角色截断；errors 非空才是不能编译。

compiled = compile_director_plan(plan, catalog)
# {"title","nodes","edges","warnings","errors","needs_assets"}
# nodes 与 _insert_plan 兼容，并带 event_props / choice_text / btn_text；
# edges 是 [(节点id, 节点id)]；后续 insert 时写进 GraphModel 即可。
```

编译规则：

- 一场 = 一个事件（或结局）；beat = 段落；选项 = 事件右侧的选项节点。
- 舞台只写「本段新上场/机位变化/带运动」的图；同机位不重复写，靠引擎继承。
- 运动条目保存的是**起始状态 + 运动末状态**，不会把动画吞掉。
- 90 字台词按标点自动拆段；拆出来的后续段落 stage 为空。

### 0.8 导演对话框（已落地）

- 入口：编辑器顶栏「AI 导演」。读 `故事线.md`，或直接贴文本。
- 素材来源是显式二选一，落在 `settings.json` 的 `director_asset_mode`：
  - `imported`：只用已导入素材；提示词要求导演改写剧情避开缺件，`needs_assets` 必须为空。
  - `generate`：允许画师补素材；缺件写成 `needs_assets`（cat/brief/for），画师接口接上后即可开画。
- 生成：`DirectorWorker` 在后台线程跑 DeepSeek JSON 模式（`role="director"`、8192、0.7），不卡界面；关闭对话框时若仍在跑会被拦住。
- 预览：场 / beat / 选项 / 结局树，附警告与缺件清单；没有阻断错误时才允许「插入到画布」。
- 插入：`insert_director_plan` 写节点、写 `event_props/choice_text/btn_text`、自动排版、自动连开幕；失败连线会回报，不静默丢。
- 截图：[docs/AI导演对话框.png](docs/AI导演对话框.png)

### 0.9 画师对话框（已落地）

- 入口：编辑器顶栏「AI 画师」，或导演缺件清单的「让画师补素材」（自动带入类别与 brief）。
- 四类预设：背景 `1664x928`、人物全身/半身 `928x1664`、道具 `1024x1024`；切类别自动换尺寸与抠图默认值。
- 参数：素材名、画风、张数（1–4）、seed（可复现）、透明（立绘/道具默认开）。
- 生成：`PainterWorker` 后台同步调用千问 → 下载 → 写入 `assets/<类别>/` → `rembg isnet-anime` 抠图 → 刷新素材架；失败/未抠图都有提示，不会静默。
- 截图：[docs/AI画师对话框.png](docs/AI画师对话框.png)

时间上：**先导演，后画师**。导演复用现有文本通道（DeepSeek 开发、知乎可切），是 40%「AI 场景价值」的主要增量；画师可以先接一个云端后端 + 预生成缓存，保证演示不翻车。

---

## 1. 现状与缺口（接入点）

| 现有件 | 位置 | 这次怎么用 |
|---|---|---|
| `AI_PROVIDERS` / `ai_provider_conf` | 2383 / 2427 | 导演沿用；画师另建 `IMAGE_PROVIDERS` |
| `ai_chat` | 2535 | 导演调用入口；知乎通道只发三字段的限制不变 |
| `AiStoryWorker` / `_start_ai_worker` | 2700 / ~2760 | 复用线程模型；新增 `DirectorWorker` / `PainterWorker` |
| `parse_ai_nodes` | 2627 | 保留；新增 `parse_director_plan`（更严格的 schema 校验） |
| `AiStoryDialog` | 3119 | 改造成「AI 工作台」三个页签：编剧 / 导演 / 画师 |
| `AssetManager` | 2171 | 画师产出入库；新增 `assets/ai_manifest.json` |
| `MattingWorker` | 2255 | 立绘生成后复用 rembg（isnet-anime 已随包） |
| `ImportDialog` | 2820 | 画师入库后刷新；沿用引用检查 |
| `StageAnimator` / stage dict | 3582 | 导演编译的目标格式 |
| `APPEAR_MODES` | 4016 | 导演的 `enter` 枚举直接映射，不新造动画 |
| `EditorPage.open_ai_story` | 7639 | 入口改成打开 AI 工作台 |

现有缺口：

- 没有素材目录的结构化视图（只有文件名列表），AI 无法“知道自己有什么”。
- `parse_ai_nodes` 只校验节点，不校验演出；AI 生成的节点没有舞台。
- 没有“镜头 / 景别 / 站位”的概念，演出全靠人手拖。
- 没有生成式素材的后端抽象，也没有生成记录（prompt/seed 不可追溯）。

---

## 2. 总体架构

```
                    ┌──────────────────────────────┐
                    │        AI 工作台（UI）        │
                    │  编剧页 │ 导演页 │ 画师页     │
                    └───────┬───────────┬──────────┘
                            │           │
              ┌─────────────▼──┐   ┌────▼─────────────┐
              │ DirectorWorker │   │  PainterWorker   │
              │ (QThread)      │   │  (QThread)       │
              └───────┬────────┘   └────┬─────────────┘
                      │                 │
              ┌───────▼────────┐  ┌─────▼──────────────┐
              │ ai_chat(知乎)   │  │ ImageBackend        │
              │ Director Prompt │  │ 千问 Qwen 图像      │
              └───────┬────────┘  └─────┬──────────────┘
                      │                 │
              ┌───────▼────────┐  ┌─────▼──────────────┐
              │ Plan JSON       │  │ PNG + manifest      │
              │ 校验 / 修复     │  │ rembg 抠图 / 入库    │
              └───────┬────────┘  └─────┬──────────────┘
                      │                 │
              ┌───────▼─────────────────▼──────────────┐
              │        AssetCatalog（唯一合同）         │
              │  chars / bgs / items / bgms / sfx       │
              └───────┬─────────────────────────────────┘
                      │
              ┌───────▼─────────────────────────────────┐
              │ compile_director_plan（纯函数）          │
              │ Plan → GraphModel 节点 / 段落 / stage    │
              └───────┬─────────────────────────────────┘
                      │
              ┌───────▼──────────────┐
              │ 预览 → 勾选 → 插入画布 │
              └──────────────────────┘
```

状态机（工作台内部）：

```
Idle → Directing → PlanReady → (NeedsAssets?) → Painting → CatalogUpdated
     → Assembling → Preview → Inserted
```

---

## 3. 数据契约

### 3.1 素材目录 AssetCatalog

从 `AssetManager` + `characters` + 命名约定生成，**只列真实存在的文件**：

```json
{
  "chars": [
    {"name": "小樱", "full": "小樱.png", "bust": "小樱_半身.png",
     "exprs": {"平静": "小樱.png", "笑": "小樱_笑.png", "惊讶": "小樱_惊.png"},
     "color": "#FF7AC6"}
  ],
  "bgs":   [{"name": "夜街.png", "tags": ["夜", "雨", "街道"]}],
  "items": [{"name": "伞.png", "tags": ["道具"]}],
  "bgms":  [{"name": "夜雨.mp3", "mood": ["安静", "忧郁"]}],
  "click": ["嘀嗒.wav"],
  "sfx":   ["风.wav"]
}
```

生成规则：

- 文件名即 ID，不做二次编码（和你现在 assets 目录一致）。
- 角色差分按 `角色_表情.png` 归组；`_半身` 单独识别。
- 背景/道具的 `tags` 可以先从文件名分词得到，后续在素材管理里补标签（可选）。

### 3.2 导演方案 DirectorPlan

```json
{
  "version": 1,
  "title": "雨夜便利店",
  "cast": [{"name": "小樱", "exprs": ["平静", "笑"]}],
  "scenes": [
    {
      "id": "S1",
      "label": "雨夜相遇",
      "bg": "夜街.png",
      "bgm": "夜雨.mp3",
      "click": "嘀嗒.wav",
      "ending": false,
      "beats": [
        {"speaker": "旁白", "text": "雨把路灯揉成一团。", "shots": []},
        {"speaker": "小樱", "expr": "平静", "text": "「你还在等吗？」",
         "shots": [
           {"asset": "夜街.png", "frame": "bg_full"},
           {"asset": "小樱.png", "frame": "char_left", "enter": "fade"}
         ],
         "motion": "push_in"}
      ],
      "choice": null
    },
    {
      "id": "S2",
      "label": "要跟上去吗",
      "bg": "continue",
      "bgm": "continue",
      "beats": [
        {"speaker": "旁白", "text": "她转身走进雨里。", "shots": []}
      ],
      "choice": {
        "prompt": "要跟上去吗？",
        "options": [
          {"text": "悄悄跟上去", "goto": "S3"},
          {"text": "向她道别", "goto": "E1"}
        ]
      }
    }
  ],
  "endings": [
    {"id": "E1", "label": "回环之末", "text": "雨声盖住了道别。"}
  ],
  "needs_assets": [
    {"cat": "bg", "brief": "雨夜便利店外景，霓虹倒影，无人", "for": "S3"}
  ]
}
```

设计要点：

- **没有坐标**：`frame` 是枚举，编译器查表。
- **没有动画曲线**：`motion` 是预设名，编译器展开成 `变化/隐藏/差分`。
- **没有新素材**：`asset` 必须出现在 Catalog；缺失只进 `needs_assets`。
- **选项提问只有一份**：和你现有模型一致（同级选项共享 `choice_text`，各自只存 `btn_text`）。

### 3.3 编译器映射表

| Plan 字段 | 落到现有结构 | 说明 |
|---|---|---|
| scene | `事件` 节点（`event_props` = bg/click/bgm） | 一场 = 一个事件方块 |
| beat | `segments[i]` | 一段文字 + 一次舞台状态 |
| `speaker` | `seg.char` | 旁白用内建 `NARRATOR` |
| `text` | `seg.text` | 超过 80 字按标点自动拆段 |
| `expr` | 查 `chars.exprs` 得资源名 | 找不到 → 该 beat 记错误，进 `needs_assets` |
| `shots[].asset/frame` | `stage.images` 的 `cat/asset/x/y/w/h/layer` | 坐标由 frame 表给出 |
| `shots[].enter` | `img.appear` | 直接复用 `APPEAR_MODES` |
| `motion` | `img.motions` | 预设展开成 `变化/隐藏/差分` |
| scene.choice | 多个 `选项` 节点 | 共享 `choice_text`，`btn_text` 各自 |
| `ending:true` | `结局` 节点 | 文本 = 所有 beat 文本拼接 |
| `goto` | 边 | 编译完统一连线 |

**frame 表**（1600×900，坐标是中心点，可微调）：

| frame | 需要素材 | x | y | w | h | layer |
|---|---|---|---|---|---|---|
| `bg_full` | bg | 800 | 450 | 1600 | 900 | bg |
| `empty` | — | — | — | — | — | — |
| `char_center` | 全身 | 800 | 470 | 400 | 700 | char |
| `char_left` | 全身 | 470 | 470 | 400 | 700 | char |
| `char_right` | 全身 | 1130 | 470 | 400 | 700 | char |
| `char_two` | 全身×2 | 520/1080 | 470 | 380 | 660 | char |
| `char_close` | 半身 | 800 | 430 | 760 | 760 | char |
| `item_center` | 道具 | 800 | 450 | 240 | 240 | item |

> `char_close` 必须用「半身」素材，不能拿全身图放大——那只会变成更大的全身，不是特写。这一条要写进画师的素材规格。

**motion 表**：

| 预设 | 展开 |
|---|---|
| `push_in` | 变化：w/h ×1.08，中心不变，800ms |
| `pull_out` | 变化：w/h ×0.92，900ms |
| `step_left` / `step_right` | 变化：x ∓80，500ms |
| `fade_out` | 隐藏：`to_op=0`，400ms |
| `expr:<表情>` | 差分：`replace` 对应差分图，260ms |

### 3.4 生成记录 ai_manifest.json

每张 AI 素材一条，便于复现、排查、答辩：

```json
{
  "char/小樱_笑.png": {
    "provider": "qwen",
    "model": "qwen-image-edit",
    "prompt": "只把表情改成微笑，保持发型、服装、构图、光线不变",
    "negative": "多手，文字，水印",
    "seed": 20261120,
    "ref": "char/小樱_半身.png",
    "size": [928, 1664],
    "created": "2026-11-20T14:32:11",
    "matte": "rembg:isnet-anime"
  }
}
```

### 3.5 导演动作表（定稿）

下面三张图是用当前 `StageAnimator` / `RuntimeImage` 在 1600×900 舞台上**真实渲染**的，不是示意图：

- [01_构图.png](docs/导演动作表/01_构图.png)
- [02_入场.png](docs/导演动作表/02_入场.png)
- [03_运镜.png](docs/导演动作表/03_运镜.png)

#### A. 构图 `frame`（8 种）

| id | 中文 | 素材 | 坐标（中心 x,y,w,h） | 用途 |
|---|---|---|---|---|
| `bg_full` | 全景背景 | bg | 800,450,1600,900 | 每场开头/换景 |
| `empty` | 空舞台 | — | — | 只留背景，写环境 |
| `char_center` | 单人正中 | 全身 | 800,470,400,700 | 对话主镜头 |
| `char_left` | 左侧站位 | 全身 | 470,470,400,700 | 双人/让位 |
| `char_right` | 右侧站位 | 全身 | 1130,470,400,700 | 双人/让位 |
| `char_two` | 双人对置 | 全身×2 | 520/1080,470,380,660 | 对话/对峙 |
| `char_close` | 半身特写 | **半身** | 800,430,760,760 | 情绪强调 |
| `item_center` | 道具特写 | item | 800,450,240,240 | 线索/物件 |

> `char_close` 必须用半身素材；用全身图放大只会得到“更大的全身”，不是特写。

#### B. 入场 `enter`（直接复用 `APPEAR_MODES`）

| id | 中文 | 时长 | 观感/用途 |
|---|---|---|---|
| `none` | 立即出现 | 0 | 硬切，适合快节奏 |
| `fade` | 透明浮现 | 360ms | 柔和，默认 |
| `fly_left` | 左飞入 | 420ms | 从左侧滑入 |
| `fly_right` | 右飞入 | 420ms | 从右侧滑入 |
| `fly_up` | 下方升入 | 420ms | 由下往上 |
| `fly_down` | 上方降入 | 420ms | 由上往下 |
| `zoom` | 缩放弹出 | 380ms | 由小变大，适合强调 |
| `shake` | 抖动出现 | 520ms | 惊吓/冲突 |
| `bounce` | 回弹落下 | 620ms | 轻快/喜剧 |

#### C. 运镜 `motion`（6 种预设，编译器展开成 变化/隐藏/差分）

| id | 展开 | 时长 | 观感 |
|---|---|---|---|
| `push_in` | 变化：w/h ×1.08 | 800ms | 推近，情绪升温 |
| `pull_out` | 变化：w/h ×0.92 | 900ms | 拉远，收束/孤独 |
| `step_left` | 变化：x −80 | 500ms | 让位/靠近 |
| `step_right` | 变化：x +80 | 500ms | 让位/靠近 |
| `fade_out` | 隐藏：透明度→0 | 400ms | 退场 |
| `expr:<表情>` | 差分：换 `角色_表情.png` | 260ms | 情绪切换 |

#### D. 声音与文本（不属于“图片动作”，但导演要会点）

| 动作 | 粒度 | 说明 |
|---|---|---|
| BGM 切换 | 场 | `名字` / `continue` / `none` |
| 点击音 | 事件 | 进入事件播一次 |
| 人物音 | 段 | 导演不选文件，留空给作者补 |
| 运动同步音效 | 运动 | 脚步/翻页/风声 |
| 文字速度/字号 | 段 | 情绪段可放慢、放大 |
| 选项 | 场末 | 提问共用，按钮文字各自 |

#### E. 这一版导演**不做**的

- 旋转（`rot` 支持，但不进枚举，避免模型乱转）
- 每张图单独模糊（模糊是事件级 `event_props.blur`）
- 段落级自定义对话框（MVP 用全局皮肤）
- 循环/往返运动（`loop` 存在，但导演不用）
- 黑幕转场（没有段落级 veil；用 `fade_out` + 换场表达）

---

## 4. 导演 AI

### 4.1 三阶段，而不是一次生成

参考影视流程「分场 → 分镜 → 拍摄」，也参考 L4D 的 AI Director 只负责节奏与投放、不负责建模：

1. **分场**：地点、出场人物、时间/天气、BGM 情绪、这场戏的功能（铺垫/转折/选择/结局）。
2. **分镜**：每个 beat 谁说话、说什么、用什么景别、谁在场、进出场方式、有没有运镜/差分。
3. **落地**：编译器做确定性的格式转换与校验（纯函数）。

一次调用也能做，但三阶段的好处是：

- 每步 prompt 小、输出稳定，单步失败可以只重跑这一步。
- 分场结果可以给人先确认，避免“分镜很精致但整场方向错了”。
- 省 token：分场输出短，分镜只针对确认过的场。

**MVP 可以只做两次调用（分场 + 分镜）**，甚至一次；但代码结构按三阶段留口。

### 4.2 导演 Prompt 的骨架

```
你是《可塑性记忆》的视觉小说导演。你只输出 JSON，不写解释。

【素材目录】只能使用下列文件名，不得发明新文件：
（Catalog 精简表：角色+表情、背景、道具、BGM、点击音、音效）

【镜头语言】
frame: bg_full | empty | char_center | char_left | char_right | char_two | char_close | item_center
enter: none | fade | fly_left | fly_right | fly_up | fly_down | zoom | shake | bounce
motion: push_in | pull_out | step_left | step_right | fade_out | expr:<表情>

【硬约束】
1. 每个 beat 只有一个 speaker；旁白写动作与环境。
2. 每个 beat 文本 ≤ 60 字；一场 6–12 个 beat。
3. 一个 beat 最多 2 个镜头；同屏最多 2 个角色。
4. BGM 只在场景开头切换，其余写 "continue"。
5. 选项只出现在场景末尾，2–4 个；每个 goto 必须指向存在的场景或结局。
6. 至少要有一个结局；所有分支必须能走到结局。
7. 素材目录里没有的，不要用；写进 needs_assets，格式：
   {"cat":"bg|char|item|bgm|sfx","brief":"具体描述","for":"场景 id"}
```

关键点：

- 告诉模型“素材目录是封闭集合”，比事后过滤更有效。
- 把 `frame/enter/motion` 写成封闭枚举，模型只能在里面挑。
- 明确“一个 beat 一个说话人”，因为它直接决定播放器一段一句的实现。

### 4.3 校验与修复（不信任模型）

`validate_director_plan(plan, catalog)` 返回 `(errors, warnings, repaired)`：

| 检查 | 处理 |
|---|---|
| JSON 不合法 / 缺字段 | 直接失败，最多重试 1 次 |
| 引用不存在的素材 | 从 shots 里删掉，记 warning；角色缺失则进 needs_assets |
| speaker 不在 cast / 旁白 | 改成旁白，记 warning |
| 文本超长 | 按标点拆成多个 beat（编译器做） |
| frame 与素材不匹配（半身缺失） | 降级到 `char_center`，记 warning |
| goto 指向不存在 | 该选项删除；若剩 <2 个选项，整组选择降级为直线 |
| 没有任何结局 | 阻断，提示补结局 |
| 分支走不到结局 | 阻断，列出场景 id |

修复策略：**一次自动修复 + 一次提示词回喂**。第二次仍失败就把原始错误显示给人，不要无限重试烧额度。

### 4.4 分支配平与图结构

你的图规则比通用剧本严格，编译时要主动“配平”：

- 事件连选项可以多条；事件连非选项只能一条 → 一场带选择的戏，必须编译成「事件 → 多个选项」。
- 选项可以连事件/结局；不要生成“选项直接连选项”。
- 乱数选择暂不生成（导演用不到；以后可加“随机事件”扩展）。
- 所有分支最终要汇合到结局或另一个场景，不能悬空。

排版：复用现在 AI 插入的层级 BFS（按入度分层，x 每层 +340），选项节点放在事件右侧，结局放最右。

### 4.5 预览与插入

- 左树：场 → beat → 台词/镜头摘要；每场一个勾选框。
- 右预览：选中 beat 的舞台缩略图（直接用 `StageEditor` 的只读预览能力，或复用一个轻量 `StagePreview`）。
- 按钮：「只插入勾选的场」「重新导演本场」「把缺失素材交给画师」。
- 插入后：`scene._sync_all()`、`mark_dirty()`，并给一条可撤销记录（已有撤销栈，自动生效）。

### 4.6 成本与额度

- **导演走 DeepSeek**：`deepseek-chat` 开 JSON 模式（要求 prompt 里出现 “json” 字样），`max_tokens` 提到 8192，`temperature` 0.7 左右。`deepseek-reasoner` 留给“故事线梳理”（需要思考过程），不要拿它跑导演 JSON。
- 一部 3 幕短篇：分场 1 次 + 分镜 2–3 次 ≈ 4 次；DeepSeek 按 token 计费，这个量级很便宜。
- 方案缓存到工程目录 `director_plan.json`，重开不重算；只对“改过的场”重跑。
- 失败重试上限 2 次，并在 UI 显示“这次用了第几次”。
- **知乎直答仍保留在 provider 列表里**：赛事材料如果要求“使用知乎开放能力”，把导演切回知乎跑一遍并录屏即可；prompt / 编译器 / 校验完全复用，不用改代码。

---

## 5. 画师 AI

### 5.1 后端：千问（Qwen-Image / Qwen-Image-Edit，百炼）

| 能力 | 模型 | 用途 |
|---|---|---|
| 文生图 | `qwen-image` 系列 | 背景、全身立绘、半身、道具 |
| 指令编辑 | `qwen-image-edit` 系列 | 同一角色改表情、换装、局部重画 |

选择理由：

- 中文提示词理解好。你的设定卡、镜头描述都是中文，不需要先翻成英文再赌模型理解。
- 支持 16:9 / 9:16 / 1:1 等尺寸，正好对应背景 1664×928、立绘 928×1664、道具 1024×1024。
- 指令编辑适合做差分：给基准图 + “只把表情改成微笑，发型、服装、构图、光线都不变”，比纯文生图稳定。
- 百炼是异步任务式 HTTP API，用现有 `urllib` 就能接，不新增依赖；轮询进度也好做。

代价与边界：

- **一致性不是模型保证，是工程保证**：参考图 + 固定 seed + 同一段设定卡 + 同一后端，四件事缺一不可。
- 审核、限流、异步超时都要处理；失败要能重试/降级。
- 没有独显就不做本地生成。演示靠**预生成缓存**，不靠现场网络。

> 这一版不做本地 ComfyUI。等你以后换机器，`ImageBackend` 里加一个 `comfy` 实现即可，上层不用改。

**接入形态（百炼 · OpenAI 兼容，同步）**：

```
POST https://dashscope.aliyuncs.com/compatible-mode/v1/images/generations
Authorization: Bearer <DASHSCOPE_API_KEY>
{
  "model": "qwen-image-3.0",
  "prompt": "日系动画背景，雨夜街道，无人，16:9",
  "size": "1664x928",
  "n": 1,
  "seed": 20261120,
  "prompt_extend": true,
  "watermark": false
}
→ {"data": [{"url": "https://..."}]}  → 立即下载（URL 24 小时有效）
```

- 注意：OpenAI 兼容模式用字母 `x` 分隔尺寸（`1664x928`），DashScope 原生异步用 `*`（`1664*928`）。代码里做了归一化。
- 同步接口足够单人创作；适配器里也保留了异步 `task_id` 轮询的解析分支，切到异步端点不用改上层。
- 图像编辑（差分）走同一个 `/images/generations`，加 `image` 字段（URL 或 Base64），prompt 写“只改表情，其他不变”；本轮先做文生图，编辑入口下一版接。


### 5.2 素材规格（和导演的 frame 表对齐）

| 类别 | 生成尺寸（千问） | 构图要求 | 后处理 |
|---|---|---|---|
| 背景 `bg` | 1664×928（近 16:9） | 无人，留出下方 1/3 给对话框 | 裁到 1600×900 |
| 全身立绘 | 928×1664 | 全身站姿，正面或 3/4，双脚可见，纯白背景 | rembg → 透明 → 按透明边界裁 → 高 700–740 |
| 半身立绘 | 928×1664 | 胸口以上，肩线完整，纯白背景 | rembg → 透明 → 高 760 |
| 道具 `item` | 1024×1024 | 单个物体，居中，纯白背景 | rembg → 透明 → 240×240 |
| 差分表情 | 928×1664 | 同服装、同发型、同构图，只改表情 | 裁到与基准同尺寸，命名 `角色_表情.png` |

命名约定（直接决定 Catalog 能不能自动归组）：

```
assets/char/小樱.png          ← 全身基准
assets/char/小樱_笑.png       ← 表情差分
assets/char/小樱_半身.png     ← 半身基准
assets/char/小樱_半身_笑.png  ← 半身表情（可选）
assets/bg/夜街.png
assets/item/伞.png
```

### 5.3 一致性策略（分三级，别一上来就追求完美）

**Level 1：设定卡 + 固定 seed（1 天）**
- 给每个角色写一段 80–120 字的「设定卡」：年龄、发型、发色、瞳色、服装、气质、画风。
- 所有生成复用同一段设定卡 + 同一 seed + 同一后端（千问）。
- 预期：服装/配色大体一致，脸有漂移。适合背景和道具，立绘勉强。

**Level 2：千问指令编辑（2–3 天，主力方案）**
- 先生成一张基准立绘（全身或半身），存为 `角色.png`。
- 后续表情用 `qwen-image-edit`：“只把表情改成微笑，发型、服装、构图、光线、背景都不变”，参考图给基准图。
- 预期：同一个人可辨认，细节会变。够做差分；这是无 GPU 条件下最稳的一条路。

**Level 3：本地 IP-Adapter / InstantID / LoRA（以后有显卡再说）**
- ComfyUI + IP-Adapter（或 InstantID）锁脸，ControlNet 锁姿势，固定 seed。
- 每个角色可选训一个轻量 LoRA（20–30 张），但这是“锦上添花”，不建议在截稿前做。
- 预期：接近商用一致度；代价是环境和调参时间。这一版明确不做。

**一个便宜的技巧：四宫格表情表**。
一次生成“同一角色、同一构图、2×2 四种表情”的图，再按格裁切、逐张抠图。单张图内的一致性天然很高，适合半身表情差分。缺点是裁切线要人工确认，构图可能挤。

**验收口径**：不承诺“像素级同一个人”，承诺“同一套服装、同一发型、同一配色，观众认得出是同一角色”。这句话也要写进演示话术，别让评委按 3A 标准验收。

### 5.4 透明与抠图

- 千问只出白底/纯色底，统一走 rembg（`isnet-anime`，已随包）→ RGBA → 裁透明边。
- LayerDiffusion 的原生透明（论文用户研究 97% 偏好）需要本地扩散模型；这一版没有显卡，不做，只用 rembg。
- 抠图失败（边缘缺口、半透明发丝）时提供「重新抠图 / 手动阈值」入口，别让用户只能重画。

### 5.5 画师 UI

一个对话框，左边表单、右边画廊：

```
类别：[背景 / 全身立绘 / 半身 / 道具]   角色：[选择/新建]
提示词：[................................]  [风格：日系赛璐璐 ▾]
参考图：[无 / 角色基准图]   尺寸：[预设 ▾]   张数：[1–4]
seed：[随机] [固定 ____]   透明：[✓ 自动抠图]
[生成]  [重画选中]  [入库]  [设为该角色差分]
────────────────────────────────────────────
画廊：四张缩略图，棋盘格底显示透明；点击看大图
成本提示：本次 4 张，按千问实际计费
```

交互细节：

- 生成中显示进度与“取消”；关闭窗口不杀任务（和你现在抠图线程一致）。
- 「从导演 brief 带入」：从 `needs_assets` 一键填 prompt / 类别 / 尺寸。
- 「入库」后自动刷新素材架、更新 Catalog；新增角色时自动建 `characters` 条目并分配颜色。
- 所有生成都写 `ai_manifest.json`；「重画」保留旧文件和旧记录，方便对比。

### 5.6 失败与降级

| 失败 | 处理 |
|---|---|
| 未填 Key / 余额不足 | 提示去哪开通，保留“用缓存素材”出口 |
| 审核拒绝 | 显示原始原因 + 建议改写提示词，不静默失败 |
| 超时 / 5xx | 重试 2 次（指数退避），仍失败给「用缓存/稍后再试」 |
| 出图糊 / 多手 | 画廊人工淘汰；提供 negative prompt 模板 |
| 抠图失败 | 保留原图，允许手动重抠/跳过透明 |
| 磁盘满 | 写盘前检查剩余空间，失败提示路径 |

---

## 6. 两个 AI 的协作闭环（这是“AI 剧组”的故事）

```
用户贴一段故事
      │
      ▼
导演：分场 → 分镜 → Plan（含 needs_assets）
      │
      ├── 素材齐 → 编译 → 预览 → 插入 → 试玩
      │
      └── 缺素材 → 画师页（brief 已填好）→ 生成 → 入库
                        │
                        ▼
                  Catalog 更新 → 只重跑缺素材的场 → 插入
```

这个闭环有三个好处：

1. **叙事价值**：评委看到的是“编剧→导演→美术→成片”，不是“一个聊天框”。
2. **可靠性**：任何一步都可以人工接管，AI 不阻塞主流程。
3. **可解释**：每一步都有 JSON / manifest，能说清“为什么这样摆”。

---

## 7. 和知乎赛事要求的对齐

- **导演的开发通道是 DeepSeek，提交时保留知乎直答切换**：分场、分镜、选项、结局、美术 brief 都由“导演模型”产出，换 provider 不影响任何上层代码。赛事材料如果要求「使用知乎开放能力」，用知乎直答跑同一套 prompt 并录屏/截图即可。
- **画师后端独立**：知乎直答是文本通道（`/chat/completions`），千问走百炼图像 API。`ImageBackend` 做成适配器，以后知乎若开放图像能力，加一个 provider 即可。
- **40% AI 场景价值**：从“AI 写文本”升级为“AI 把文字变成可玩的演出”。演示脚本见第 9 节。
- **额度/成本**：导演 4 次/部；画师按张计费；演示前预生成，避免现场烧额度。

---

## 8. UI 信息架构

把现有「AI 剧情助手」升级成「AI 工作台」，三个页签：

| 页签 | 内容 | 复用 |
|---|---|---|
| 编剧 | 贴文本 → 故事线.md → 生成节点 | 现有 `AiStoryDialog` 三步流程 |
| 导演 | 选故事线 → 分场/分镜 → 树预览 → 插入 | 新增 |
| 画师 | brief / 表单 → 画廊 → 入库 | 新增 |

入口仍在编辑页顶栏，按钮文案改为「AI 工作台」；设置页增加「AI 画师」分组（通道/Key/模型/单次张数上限）。

---

## 9. 里程碑（按 12–15 个工作日）

### 第 1 周：合同与编译器（不碰 UI）

- `AssetCatalog` 生成 + 单元测试。
- `DirectorPlan` schema、`parse_director_plan`、`validate_director_plan`、`compile_director_plan`。
- 用 5 段手写故事做“离线编译”测试：不调 API，直接喂 JSON。
- `ImageBackend` 抽象 + 1 个云端后端（能出图、能解析 b64/url）。
- 验收：`--smoke` 新增 10–15 条纯函数断言。

### 第 2 周：两个 UI 与闭环

- 导演页：分场/分镜调用、树预览、勾选插入、缺素材列表。
- 画师页：表单、画廊、进度/取消、入库、manifest。
- needs_assets → 画师 brief 的跳转。
- 验收：一段 300 字故事 → 3 分钟可玩片段（素材可用占位图）。

### 第 3 周：一致性与演示保险

- 角色设定卡、参考图/表情差分、抠图调参。
- 预生成 12–20 张演示素材 + `demo_cache`；断网也能演示。
- 录 3 分钟演示视频；冻结代码（12/05），只修 bug。
- 验收：评审机器上双击可玩包能跑；AI 环节有录屏兜底。

**如果只能做一半**：先导演。它复用现有通道、没有新增依赖、直接抬高 AI 场景价值；画师先用预生成图 + 手动导入演示。

---

## 10. 风险与对策

| 风险 | 概率 | 对策 |
|---|---|---|
| 立绘一致性差 | 高 | 三级策略；演示只用半身/表情；话术限定“同服装同配色” |
| 云端审核/限流 | 中 | 预生成缓存 + 重试 + 「用缓存继续」 |
| 知乎额度不够 | 中 | 4 次/部；缓存 plan；只重跑改过的场 |
| 导演输出幻觉 | 高 | 封闭枚举 + Catalog 注入 + 校验修复 + 预览确认 |
| 长 JSON 被截断 | 中 | 分场/分镜分段；DeepSeek 提到 8192；失败重试 |
| 生成图太大 | 中 | 入库前压到 1600×900 / 长边 1600，PNG 8-bit |
| 版权/审核 | 低 | 原创角色；禁用知名 IP 词；manifest 留痕 |
| 单文件膨胀 | 中 | 新增约 2000 行；按 `ai_director / ai_painter` 分节；截稿后再拆模块 |

---

## 11. 验收指标

**导演**

- 10 段测试故事：JSON 合法率 ≥ 95%（含一次修复）。
- 素材引用合法率 100%（修复后）。
- 分支全部可达结局；无悬空 goto。
- 人工修改率 < 30%（以“插入后改动的 beat 数 / 总 beat 数”计）。

**画师**

- 出图成功率 ≥ 90%（云端；缓存素材兜底）。
- 抠图可用率 ≥ 85%（边缘无明显缺口）。
- 单张耗时：云端 5–15s（千问异步任务，含轮询）。
- 同一角色 3 张表情，人工判定“可辨认同一人”≥ 80%。

**端到端**

- 300 字故事 → 可玩 3 分钟片段，≤ 5 分钟（素材已缓存）。
- 断网状态下，用缓存素材仍能完成“编译 → 插入 → 试玩”。

---

## 12. 参考与依据

> 分三类：**规范/论文**支撑方法，**产品**支撑品类，**工程约束**（你的离线、额度、单文件）决定取舍。
> 论文给的是“可行”，画风好坏只能靠样张和验收指标判断。

### 12.1 演出抽象与镜头语言

- Ren'Py 文档：`show / at / with`、Transform、ATL —— 把“谁上场、什么状态、怎么变”与像素坐标分开，是导演只输出语义的直接依据。
  <https://www.renpy.org/doc/html/displaying_images.html>
  <https://www.renpy.org/doc/html/transforms.html>
  <https://www.renpy.org/doc/html/atl.html>
- 你的设计文档 4.5「演出编辑器」与 `APPEAR_MODES` 已经是这套语义；本次只是让 AI 说这套语言。

### 12.2 结构化输出与“只允许选已有素材”

- OpenAI Structured Outputs：JSON Schema 约束输出，降低“格式漂移”。
  <https://platform.openai.com/docs/guides/structured-outputs>
- Outlines：受限解码（constrained decoding）的工程实践。
  <https://github.com/dottxt-ai/outlines>
- RAG（Lewis et al., 2020）：把素材目录作为唯一上下文，模型只依据给定资料回答，减少凭空发明。
  <https://arxiv.org/abs/2005.11401>

### 12.3 角色一致性 / 立绘

- SDXL（Podell et al., 2023）：高分辨率文生图底座。
  <https://arxiv.org/abs/2307.01952>
- ControlNet（Zhang et al., 2023）：用姿势/线稿控制构图。
  <https://arxiv.org/abs/2302.05543>
- IP-Adapter（Ye et al., 2023）：参考图注入，锁角色外观。
  <https://arxiv.org/abs/2308.06721>
- InstantID（Wang et al., 2024）：单张人脸保持身份。
  <https://arxiv.org/abs/2401.07519>
- LoRA（Hu et al., 2021）：低成本角色微调（本方案列为可选，不进 MVP）。
  <https://arxiv.org/abs/2106.09685>

### 12.4 透明立绘

- LayerDiffusion（Zhang & Agrawala, 2024）：原生透明图层生成；论文用户研究中 97% 偏好原生透明而非“先生成再抠图”。
  <https://arxiv.org/abs/2402.17113>
- rembg：现成的离线抠图（你已内置 isnet-anime 模型）。
  <https://github.com/danielgatis/rembg>

### 12.5 “AI 导演”这个品类

- Left 4 Dead 的 AI Director：动态调控节奏、投放与强度，而不是生成台词——支持“导演管节奏与调度”的定位。
  <https://en.wikipedia.org/wiki/Left_4_Dead>
- Inworld AI：AI 角色/叙事运行时，说明“AI 驱动角色与场景”的产品形态。
  <https://inworld.ai/>
- Hidden Door：把自由文本变成可玩的社交叙事游戏，说明“文本→可玩”的产品可行性。
  <https://hidden-door.com/>
- Unbounded（2024）：生成式角色生活模拟，使用区域 IP-Adapter 把角色放进场景——支持“角色位置/构图需要专门控制”的判断。
  <https://arxiv.org/abs/2410.18975>
- 视觉小说的 LLM 分支生成研究（KCI）：讨论 VN 的创作者类型与自适应分支管线，支撑“分支要配平、要能收敛”的约束设计。
  <https://kci.go.kr/kciportal/ci/sereArticleSearch/ciSereArtiView.kci?sereArticleSearchBean.artiId=ART003347544>

### 12.6 图像后端

- 阿里云百炼 · 千问图像（`qwen-image` / `qwen-image-edit`）：官方文档入口。本轮选型。
  <https://help.aliyun.com/zh/model-studio/>
- 火山方舟（即梦 Seedream）：备选，官方文档入口。
  <https://www.volcengine.com/docs/82379>
- 智谱开放平台（CogView）：备选，官方 API 入口。
  <https://open.bigmodel.cn/dev/api>
- SiliconFlow（Kolors/FLUX 等）：备选，官方文档。
  <https://docs.siliconflow.cn/>
- ComfyUI：本地工作流与 HTTP API；这一版不接，留作以后 IP-Adapter / LayerDiffusion 的载体。
  <https://github.com/comfyanonymous/ComfyUI>

### 12.7 工程依据（你自己的约束）

- 知乎直答每天 100 次、body 只保证三字段：你的《知乎直答接入交付稿》实测结论。导演换 DeepSeek 后不受这个额度限制，但提交版仍可切回知乎演示。
- DeepSeek JSON 模式与 8192 输出：官方 API 文档（`response_format` / `max_tokens`）。
  <https://api-docs.deepseek.com/>
- 单文件、纯标准库 HTTP、无新增依赖：现有 `ai_chat` 的实现约束。
- 离线可用：`models/` 已随包，抠图不联网；生成图靠预生成缓存。

---

## 13. 明确不做的事

- 不做视频生成、不做 TTS 配音（以后可作为第三个 AI，人物音先用手动导入）。
- 不做“每个角色训练 LoRA”（成本高、周期长；列为 Level 3 可选）。
- 不做播放时实时生成（延迟和稳定性都不可控）。
- 不让 AI 直接改工程文件（一律走预览/确认，保留撤销）。
- 不在这一版做多语言/多分辨率适配。

---

## 14. 一页纸总结

- **导演 = 知乎直答 + 封闭镜头语言 + JSON Schema + 编译器 + 预览确认。**
- **画师 = 可切换图像后端 + 素材规格模板 + 角色设定卡/参考图 + rembg + manifest。**
- **两者靠 Catalog 解耦，靠 needs_assets 闭环。**
- **先导演后画师；千问出图 + 预生成缓存，不做本地大模型。**
- **验收看“能不能编译成可玩片段”，不看“图有多惊艳”。**
