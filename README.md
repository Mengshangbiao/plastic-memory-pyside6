# 可塑性记忆

PySide6 可视化 Galgame 制作工具，包含节点剧情编辑、舞台演出、播放器、素材库和 AI 编剧／导演／画师。

## 启动

本次验证环境为 Python 3.11.9、PySide6 6.11.1。在项目根目录执行：

```powershell
python -m pip install -r requirements.txt
python 可塑性记忆.py
```

也可使用原有快捷方式，或执行 `python -m plastic_memory`。只启动播放器：

```powershell
python 可塑性记忆.py --play "projects/回忆工坊见习记"
```

`--play` 接受工程文件夹或 `project.json` 路径；直接把 JSON 文件路径作为第一个参数也可启动播放。相对参数路径以当前工作目录为准。

AI 文本和图像接口使用 Python 标准库，无额外网络库依赖。需要本地抠图时，可安装 `requirements-optional.txt`；运行所需模型位于根目录的 `models/`。

## 代码组织

`可塑性记忆.py` 只负责启动；功能实现位于 `plastic_memory/`。

| 位置 | 职责 |
| --- | --- |
| `entrypoint.py` | CLI 参数分发、依赖检查、按需加载检查工具或应用 |
| `app.py` | `Shell`、`PlayerHost` 和页面组合 |
| `constants.py`、`paths.py`、`qt.py`、`diagnostics.py` | 常量、资源与数据路径、Qt 兼容导入、崩溃日志 |
| `core/graph.py` | `GraphModel`、连线规则、流程决策、发布检查、素材引用扫描 |
| `core/stage.py` | 舞台数据、差分和视觉末状态计算；与 Qt 无关 |
| `services/` | 原子存储、素材、音频、可选抠图、工程导出及文件操作 |
| `ai/` | 通道配置、提示词与 HTTP 客户端、导演方案编译、后台任务 |
| `runtime/` | 舞台播放、出现动画、打字机、游玩页面和存档控件 |
| `ui/` | 菜单、流程图、素材与 AI 窗口、剧情／舞台编辑、项目库、设置和发布 |
| `testing/` | 原有自检、交互回归、截图和合成演示素材 |
| `tests/` | 模块边界、路径隔离、入口兼容、读档恢复和 AI 后台线程的回归测试 |

`StageEditor` 在 `ui/stage_editor.py`，`EditorPage` 在 `ui/editor.py`，`PlayerPage` 在 `runtime/player.py`。本轮保留类内部实现，后续可按实际改动继续细分。

核心数据层只依赖标准库与数据常量。运行时和界面通过显式导入调用核心及服务；共享计算放在 `core`，避免界面模块互相导入。AI worker 通过 `ai.client` 模块调用接口，测试应 patch 实际定义位置，例如 `patch.object(client, "ai_chat", ...)`。

## 路径与兼容

- 源码运行时，工程、设置、模型和日志仍以项目根目录为基准，与包内模块所在目录无关。
- PyInstaller 打包时，资源与默认数据仍以可执行文件所在目录为基准。
- 测试通过 `paths.use_data_root()` 临时切换数据目录；模型和播放器定位仍使用正式资源目录。
- 保留原有命令参数、界面、工程 JSON 格式、Qt 信号及窗口生命周期。旧存档可继续读取；新存档增加可选 `bgm` 字段，用于恢复跨事件继承的背景音乐。根启动文件不再导出原单文件中的内部类；维护代码应从所属模块导入。
- 分发源码时，需要同时携带根启动文件和整个 `plastic_memory/` 包。原有项目与素材继续放在原位置。

## 检查

```powershell
python -m unittest discover -s tests -v
python 可塑性记忆.py --smoke
python 可塑性记忆.py --interact
python 可塑性记忆.py --screenshot
```

逻辑自检、交互回归和截图使用临时工程及临时设置，结束后清理，避免覆盖示例工程或改写真实 API Key。HTTP 测试使用 mock，检查工具禁止通过 `urllib` 发起真实网络请求。若已安装抠图依赖，交互回归还会执行本地模型推理。

`--interact` 和 `--screenshot` 默认离屏运行；加 `--native` 可显示真实窗口。截图保留在根目录 `.temp/shots/`，其余测试数据不会写回正式工程。

本次拆分的原始源码及验证基线保留在 `.temp/refactor_baseline/`。后续运行缺陷修复已覆盖跨节点读档、继承舞台重建、画师后台线程和新游戏选项历史重置，详情见 [运行缺陷修复说明](docs/运行缺陷修复.md)。
