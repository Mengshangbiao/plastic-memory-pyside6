"""三个结局各截一张能看的图（离屏 + 指定字体目录，文字才不是方块）。"""
import os
import pathlib
import sys
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_FONTDIR', 'C:/Windows/Fonts')
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

from plastic_memory.app import Shell                      # noqa: E402
from plastic_memory.qt import QApplication                # noqa: E402
from plastic_memory.ui.theme import QSS, _apply_dark_palette   # noqa: E402

PROJ = str(pathlib.Path(__file__).resolve().parents[1] / 'project.json')
OUT = pathlib.Path(__file__).resolve().parent / '截图'

app = QApplication.instance() or QApplication(sys.argv)
_apply_dark_palette(app)
app.setStyleSheet(QSS)
shell = Shell()
shell.resize(1356, 848)


def pump(ms=40):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


shell.show()
pump(600)


def shot_ending(nid):
    shell.open_player(PROJ)
    app.processEvents()
    pump(200)
    p = shell.player
    p._start_game()
    pump(400)
    p._goto(nid)
    pump(120)
    for _ in range(80):
        if p._phase == 'ending':
            break
        p._typer.finish()
        p._advance()
        pump(30)
    label = p.model.nodes[p._node]['label']
    fn = OUT / f'结局-{label}.jpg'
    pump(700)
    p.grab().save(str(fn))
    print(label, '→', fn.name, 'phase=', p._phase)


def main():
    for nid in ('n15', 'n16', 'n17'):
        try:
            shot_ending(nid)
        except Exception as exc:                 # noqa: BLE001
            print(nid, 'FAIL', type(exc).__name__, exc)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
