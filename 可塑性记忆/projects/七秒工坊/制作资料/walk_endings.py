"""把《七秒工坊》从开幕走到底，三条结局各截一张图。

用离屏渲染（QT_QPA_PLATFORM=offscreen），不会弹窗抢焦点。
"""
import os
import pathlib
import sys
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

from plastic_memory.app import Shell                      # noqa: E402
from plastic_memory.qt import QApplication                # noqa: E402
from plastic_memory.runtime.player import (               # noqa: E402
    choice_group, choice_visible)
from plastic_memory.ui.theme import QSS, _apply_dark_palette   # noqa: E402

PROJ = str(pathlib.Path(__file__).resolve().parents[1] / 'project.json')
OUT = pathlib.Path(__file__).resolve().parent / '截图'
OUT.mkdir(parents=True, exist_ok=True)

app = QApplication.instance() or QApplication(sys.argv)
_apply_dark_palette(app)
app.setStyleSheet(QSS)
shell = Shell()
shell.resize(1356, 848)
app.processEvents()


def pump(ms=30):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def pick(p, wanted):
    chs, _straight = choice_group(p.model, p._node)
    vis = [c for c in chs if choice_visible(p.model, c, p._history)]
    for c in vis:
        if (p.model.nodes[c].get('btn_text') or '').strip() == wanted:
            return c
    return vis[0] if vis else None


def run(tag, plan, seed=None):
    """plan: 依次要选的按钮文字（按顺序消费），没写的就用第一个可见项。"""
    shell.open_player(PROJ)
    app.processEvents()
    pump(200)
    p = shell.player
    p._start_game()
    pump(150)
    plan = list(plan)
    shots = []
    for _step in range(600):
        if p._phase == 'ending':
            pump(300)
            fn = OUT / f'结局-{tag}.jpg'
            p.grab().save(str(fn))
            shots.append(str(fn))
            node = p.model.nodes[p._node]
            print(f'{tag}: 结局「{node["label"]}」 停留={p._phase}')
            break
        if p._phase == 'choices':
            want = plan.pop(0) if plan else None
            cid = pick(p, want) if want else pick(p, '')
            label = p.model.nodes[cid].get('btn_text') if cid else None
            print(f'{tag}: 选「{label}」')
            if len(shots) == 0 and tag == '猫线':
                pump(200)
                fn = OUT / '结局前-选项.jpg'
                p.grab().save(str(fn))
                shots.append(str(fn))
            p._choose(cid)
            pump(120)
            continue
        if p._phase in ('idle', 'transition'):
            pump(150)
            continue
        # 乱数前设种子，控制落到哪个结局
        if seed is not None and p.model.nodes[p._node]['type'] == '事件' \
                and p._node == 'n14':
            p._rng.seed(seed)
        p._typer.finish()
        p._advance()
        pump(40)
    return shots


def main():
    runs = [
        ('猫线', ['让阿橘讲', '稳稳收个尾'], 3),
        ('狗线', ['让小柴讲', '故意翻个车'], 7),
        ('全都要', ['让阿橘讲', '我全都要！'], 11),
        ('全都要-B', ['让小柴讲', '我全都要！'], 5),
    ]
    for tag, plan, seed in runs:
        try:
            run(tag, plan, seed)
        except Exception as exc:               # noqa: BLE001
            print(tag, 'FAIL', type(exc).__name__, exc)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
