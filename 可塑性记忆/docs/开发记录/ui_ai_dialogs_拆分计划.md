# ui/ai_dialogs.py 拆分计划

## 当前状态
- **文件大小**：1761 行
- **包含类**：3 个独立对话框
  - `AiStoryDialog` (71-516 行，约 445 行)
  - `DirectorDialog` (517-929 行，约 412 行)
  - `PainterDialog` (930-1761 行，约 831 行)

## 拆分方案

### 目标结构
```
plastic_memory/ui/ai_dialogs/
├── __init__.py          # 公共接口导出
├── common.py            # 共享组件和工具函数
├── story_dialog.py      # AiStoryDialog
├── director_dialog.py   # DirectorDialog
└── painter_dialog.py    # PainterDialog
```

### 步骤 1：识别共享依赖

**共享导入**（移到 common.py）：
```python
from plastic_memory.constants import ACCENT, FONT_UI, HAIRLINE, PANEL, TEXT_MAIN
from plastic_memory.qt import (
    QDialog, QLabel, QPushButton, QMessageBox, QVBoxLayout, ...
)
```

**每个对话框独有的导入**：
- `story_dialog.py`: `_start_ai_worker`, `parse_cast_md`, `merge_cast_into_model`
- `director_dialog.py`: `DirectorWorker`, `director_system_prompt`, `compile_director_plan`
- `painter_dialog.py`: `PainterWorker`, `PAINTER_PRESETS`, `DiffSetDialog`

### 步骤 2：提取共享组件（如果有）

**可能的共享组件**：
- 进度显示组件
- 状态标签样式
- 通用按钮样式

### 步骤 3：创建 __init__.py

```python
"""AI 工作台对话框模块。"""

from plastic_memory.ui.ai_dialogs.story_dialog import AiStoryDialog
from plastic_memory.ui.ai_dialogs.director_dialog import DirectorDialog
from plastic_memory.ui.ai_dialogs.painter_dialog import PainterDialog

__all__ = ['AiStoryDialog', 'DirectorDialog', 'PainterDialog']
```

### 步骤 4：逐个拆分

#### story_dialog.py
```python
"""AI 剧情助手对话框"""

from pathlib import Path
import json

from plastic_memory.ai.workers import _start_ai_worker
from plastic_memory.ai.cards import parse_cast_md, merge_cast_into_model
from plastic_memory.ai.client import ai_outline_md_path
# ... 其他必需导入

class AiStoryDialog(QDialog):
    # 完整的 AiStoryDialog 实现
    pass
```

#### director_dialog.py
```python
"""AI 导演工作台对话框"""

from plastic_memory.ai.workers import DirectorWorker
from plastic_memory.ai.director import director_system_prompt
# ... 其他必需导入

class DirectorDialog(QDialog):
    # 完整的 DirectorDialog 实现
    pass
```

#### painter_dialog.py
```python
"""AI 画师工作台对话框"""

from plastic_memory.ai.workers import PainterWorker
from plastic_memory.ai.config import PAINTER_PRESETS
from plastic_memory.ui.diff_dialog import DiffSetDialog
# ... 其他必需导入

class PainterDialog(QDialog):
    # 完整的 PainterDialog 实现
    pass
```

## 实施注意事项

### 1. 保持向后兼容
原有的导入路径必须继续工作：
```python
# 旧代码仍然可用
from plastic_memory.ui.ai_dialogs import AiStoryDialog

# 新代码可以更明确
from plastic_memory.ui.ai_dialogs.story_dialog import AiStoryDialog
```

### 2. 测试覆盖
拆分后运行完整测试套件：
```bash
python -m plastic_memory --smoke
python -m plastic_memory --interact
```

### 3. Git 提交策略
- 一次提交完成拆分
- 提交信息清晰说明拆分内容
- 包含测试验证结果

## 预期收益

### 可维护性
- ✅ 每个文件 < 900 行
- ✅ 职责明确，易于定位
- ✅ 减少合并冲突

### 可读性
- ✅ 文件名直接表明功能
- ✅ 减少滚动查找时间
- ✅ 更好的 IDE 导航

### 性能
- ✅ 按需导入，减少启动时间
- ✅ 更好的代码缓存局部性

## 风险评估

### 低风险
- ✅ 类之间无依赖关系
- ✅ 有完整测试覆盖
- ✅ 保持向后兼容

### 需要注意
- ⚠️ 确保所有导入正确迁移
- ⚠️ 循环导入问题（unlikely，因为是独立对话框）
- ⚠️ 相对导入路径调整

## 执行时间估计
- 准备工作（分析依赖）：30 分钟
- 创建新文件结构：20 分钟
- 迁移代码：40 分钟
- 测试验证：20 分钟
- 文档更新：10 分钟

**总计**：约 2 小时

## 下一步
1. 创建 `plastic_memory/ui/ai_dialogs/` 目录 ✅
2. 创建 `__init__.py` 导出接口
3. 拆分 `AiStoryDialog` 到 `story_dialog.py`
4. 拆分 `DirectorDialog` 到 `director_dialog.py`
5. 拆分 `PainterDialog` 到 `painter_dialog.py`
6. 更新原 `ai_dialogs.py` 为重新导出模块
7. 运行测试验证
8. 提交 Git

---

**状态**：计划已制定，目录已创建  
**下一步**：开始实施拆分
