"""七秒工坊 · 把 AI 导演插入的线性图改成分支图，并给每个事件铺演出。

导演给的是 n1→n2→…→n14→n15 一条直线，还多出三个空结局；选项一个没建。
这份脚本负责：
  1. 删掉多出来的空结局；
  2. 加四个选项 + 一个乱数，按剧本接好线；
  3. 每个结局节点铺背景与立绘；
  4. 每一段都铺满「背景 + 在场人物」，按台词切换表情（差分），
     并在关键处加「变化」（推近 / 滑入）与「隐藏」（退场）。
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROJ = ROOT / 'project.json'

STAGE_W, STAGE_H = 1600, 900
FEET = 862.0
CHAR_H = 760.0
CHAR_W = round(CHAR_H * 928 / 1664)

META_PREFIX = {'开场': 'S', '事件': 'E', '选项': 'O', '结局': 'END', '乱数选择': 'R'}

BG = {'工坊': '工坊.png', '舞台': '舞台.png', '栈道': '栈道.png'}

# 每个事件：背景、在场人物、以及可选的动作/表情彩蛋
SCENES = {
    'n1':  ('工坊', ['大肥鱼']),
    'n2':  ('工坊', ['阿橘', '小柴', '大肥鱼']),
    'n3':  ('工坊', ['阿橘', '小柴']),
    'n4':  ('舞台', ['小柴', '阿橘']),
    'n5':  ('工坊', ['阿橘', '小柴']),
    'n6':  ('工坊', ['阿橘', '小柴', '大肥鱼']),
    'n7':  ('工坊', ['阿橘', '大肥鱼']),
    'n8':  ('工坊', ['小柴', '阿橘']),
    'n9':  ('舞台', ['阿橘', '小柴', '大肥鱼']),
    'n10': ('舞台', ['阿橘', '小柴', '大肥鱼']),
    'n11': ('工坊', ['小柴', '大肥鱼']),
    'n12': ('工坊', ['阿橘', '小柴', '大肥鱼']),
    'n13': ('工坊', ['小柴', '阿橘', '大肥鱼']),
    'n14': ('舞台', ['大肥鱼', '阿橘', '小柴']),
    'n15': ('舞台', ['阿橘', '小柴']),
    'n16': ('舞台', ['小柴', '阿橘']),
    'n17': ('栈道', ['大肥鱼']),
    # 乱数只能连事件，所以每个结局前垫一小场
    'x15': ('舞台', ['阿橘', '小柴']),
    'x16': ('舞台', ['小柴', '阿橘']),
    'x17': ('栈道', ['大肥鱼']),
}

# 乱数与结局之间的垫场
BRIDGE = {
    'x15': [('旁白', '骰子滚了三圈，停在猫这一边。'),
            ('阿橘', '「这就是本喵的回合。」')],
    'x16': [('旁白', '骰子滚了三圈，停在狗这一边。'),
            ('小柴', '「汪！本汪赢了！」')],
    'x17': [('旁白', '骰子滚了三圈，两次猫，一次狗，最后一次，翻在了鱼这边。'),
            ('大肥鱼', '「……原来我也有份。」')],
}

# 关键动作：(节点, 段序) -> 给某个人物加的运动
ACTION = {
    ('n1', 2): [('大肥鱼', '变化', {'x': 800.0, 'dur': 900})],
    ('n1', 7): [('大肥鱼', '差分', {'expr': '微笑'})],
    ('n6', 4): [('阿橘', '隐藏', {'to_op': 0.0, 'dur': 700})],
    ('n8', 3): [('小柴', '变化', {'y': 700.0, 'dur': 700})],
    ('n9', 4): [('小柴', '变化', {'y': 700.0, 'dur': 600})],
    ('n14', 0): [('大肥鱼', '变化', {'w': 470.0, 'h': 842.0, 'dur': 1000})],
    ('n15', 3): [('小柴', '隐藏', {'to_op': 0.0, 'dur': 900})],
    ('n16', 1): [('小柴', '变化', {'y': 660.0, 'dur': 450})],
    ('n17', 4): [('大肥鱼', '差分', {'expr': '微笑'})],
    ('n17', 7): [('大肥鱼', '隐藏', {'to_op': 0.0, 'dur': 1200})],
}

# 表情关键词（按台词判，先到先得）
EXPR_RULES = [
    ('惊讶', ('哎？', '咦', '没想到', '它不让')),
    ('生气', ('土。', '你讲得带劲', '然后玩家晕过去了', '谁排的班', '是你先哭的')),
    ('难过', ('我大概明天就不记得', '下次你来', '但她还是')),
    ('微笑', ('看见没有', '好，', '喜欢', '这句是真话', '——喵之回忆',
              '——汪之回忆', '我就在这儿', '齐活', '说这话的时候')),
]


def pick_expr(speaker, text):
    for expr, keys in EXPR_RULES:
        if any(k in text for k in keys):
            return expr
    return '平静'


def pos_for(count, index):
    if count == 1:
        xs = [STAGE_W / 2]
    elif count == 2:
        xs = [470.0, 1130.0]
    else:
        xs = [330.0, 800.0, 1270.0]
    w = CHAR_W if count < 3 else 380.0
    h = CHAR_H if count < 3 else 680.0
    return xs[index], FEET - h / 2, w, h


def make_bg(name):
    return {'cat': 'bg', 'asset': BG[name], 'x': STAGE_W / 2, 'y': STAGE_H / 2,
            'w': float(STAGE_W), 'h': float(STAGE_H), 'rot': 0.0,
            'opacity': 1.0, 'layer': 'bg', 'motions': []}


def build_node(node):
    """给一个事件/结局节点铺背景与每一段的舞台。"""
    nid = node['id']
    if nid not in SCENES:
        return
    bgkey, cast = SCENES[nid]
    node.setdefault('event_props', {})
    node['event_props']['bg'] = BG[bgkey]
    node['event_props']['blur'] = False
    node['event_props'].setdefault('click', '')
    node['event_props'].setdefault('bgm', '')

    shown = {name: '平静' for name in cast}
    segs = node.get('segments') or []
    for idx, seg in enumerate(segs):
        speaker = seg.get('char') or '旁白'
        text = seg.get('text') or ''
        if speaker in shown:
            expr = pick_expr(speaker, text)
            if expr != shown[speaker]:
                shown[speaker] = expr

        images = [make_bg(bgkey)]
        for i, name in enumerate(cast):
            x, y, w, h = pos_for(len(cast), i)
            motions = []
            for who, kind, args in ACTION.get((nid, idx), []):
                if who != name:
                    continue
                if kind == '变化':
                    to = {'x': args.get('x', x), 'y': args.get('y', y),
                          'w': args.get('w', w), 'h': args.get('h', h), 'rot': 0.0}
                    motions.append({'kind': '变化', 'dur': args.get('dur', 800),
                                    'sfx': '', 'to': to})
                elif kind == '隐藏':
                    motions.append({'kind': '隐藏', 'dur': args.get('dur', 700),
                                    'sfx': '', 'to_op': args.get('to_op', 0.0)})
                elif kind == '差分':
                    shown[name] = args['expr']
            if shown[name] != '平静' or any(
                    m.get('kind') == '差分' for m in motions):
                motions.append({'kind': '差分',
                                'replace': f'{name}_{shown[name]}.png'})
            images.append({'cat': 'char', 'asset': f'{name}_平静.png',
                           'x': x, 'y': y, 'w': w, 'h': h, 'rot': 0.0,
                           'opacity': 1.0, 'layer': 'char', 'motions': motions,
                           'appear': 'fade'})
        seg['stage'] = {'images': images}
        seg.setdefault('bgm', 'continue')
        seg.setdefault('voice', '')
        seg.setdefault('text_speed', None)
        seg.setdefault('font_size', 34)


def tag(nid, ntype):
    return f'{META_PREFIX[ntype]}:{nid}'


def build_options(p):
    nodes, edges = p['nodes'], p['edges']
    byid = {n['id']: n for n in nodes}

    def add(nid, ntype, label, x, y, **kw):
        rec = {'id': nid, 'type': ntype, 'x': float(x), 'y': float(y),
               'label': label, 'segments': []}
        rec.update(kw)
        nodes.append(rec)
        byid[nid] = rec
        return rec

    # 让谁上台：阿橘 / 小柴
    add('o1', '选项', '让谁上台', 820, 860, choice_text='让谁上台',
        require=[], btn_text='让阿橘讲')
    add('o2', '选项', '让谁上台', 820, 1020, choice_text='让谁上台',
        require=[], btn_text='让小柴讲')
    # 收尾：稳妥 / 翻车 / 我全都要（隐藏，需先走过阿橘线）
    add('o3', '选项', '结局怎么收', 2060, 1080, choice_text='结局怎么收？',
        require=[], btn_text='稳稳收个尾')
    add('o4', '选项', '结局怎么收', 2060, 1240, choice_text='结局怎么收？',
        require=[], btn_text='故意翻个车')
    add('o5', '选项', '结局怎么收', 2060, 1400, choice_text='结局怎么收？',
        require=[tag('o1', '选项')], btn_text='我全都要！')
    add('r1', '乱数选择', '乱数选择 R01', 3260, 1180)

    # 乱数选择只能连事件：先垫三小场，再进结局
    for nid, lines in BRIDGE.items():
        rec = add(nid, '事件', {'x15': '猫的回合', 'x16': '狗的回合',
                                'x17': '鱼的回合'}[nid], 3660, 1180,
                  event_props={'bg': '', 'blur': False, 'click': '', 'bgm': ''})
        rec['segments'] = [{'char': c, 'text': t} for c, t in lines]

    layout = {
        'start': (0, 0), 'n1': (400, 0), 'n2': (400, 180), 'n3': (400, 360),
        'n4': (400, 540), 'n5': (400, 720), 'n6': (400, 900),
        'n7': (1240, 860), 'n8': (1240, 1020), 'n9': (1660, 940),
        'n10': (1660, 1100), 'n11': (2460, 1080), 'n12': (2460, 1240),
        'n13': (2460, 1400), 'n14': (2860, 1240),
        'x15': (3660, 1080), 'x16': (3660, 1240), 'x17': (3660, 1400),
        'n15': (4060, 1080), 'n16': (4060, 1240), 'n17': (4060, 1400),
    }
    for nid, (x, y) in layout.items():
        if nid in byid:
            byid[nid]['x'], byid[nid]['y'] = float(x), float(y)

    edges[:] = [
        ('start', 'n1'),
        ('n1', 'n2'), ('n2', 'n3'), ('n3', 'n4'), ('n4', 'n5'), ('n5', 'n6'),
        ('n6', 'o1'), ('n6', 'o2'),
        ('o1', 'n7'), ('o2', 'n8'),
        ('n7', 'n9'), ('n8', 'n9'),
        ('n9', 'n10'),
        ('n10', 'o3'), ('n10', 'o4'), ('n10', 'o5'),
        ('o3', 'n11'), ('o4', 'n12'), ('o5', 'n13'),
        ('n11', 'n14'), ('n12', 'n14'), ('n13', 'n14'),
        ('n14', 'r1'),
        ('r1', 'x15'), ('r1', 'x16'), ('r1', 'x17'),
        ('x15', 'n15'), ('x16', 'n16'), ('x17', 'n17'),
    ]
    edges[:] = [{'from': a, 'to': b} for a, b in edges]


def build_opening(p):
    """开幕的开始界面：一张背景 + 开始/读档/设置 三个按钮。"""
    for node in p['nodes']:
        if node['type'] != '开幕':
            continue
        images = [make_bg('工坊')]
        for text, action, y in (('开始教学', 'start', 380.0),):
            images.append({'cat': 'button', 'asset': '', 'is_button': True,
                           'text': text, 'action': action,
                           'x': 1230.0, 'y': y, 'w': 320.0, 'h': 84.0,
                           'rot': 0.0, 'opacity': 1.0, 'layer': 'char',
                           'motions': []})
        node['open_stage'] = {'images': images}


def main():
    p = json.load(open(PROJ, encoding='utf-8'))
    # 可重跑：先清掉上一轮自己加的节点与连线
    mine = {'o1', 'o2', 'o3', 'o4', 'o5', 'r1', 'x15', 'x16', 'x17'}
    p['nodes'] = [n for n in p['nodes'] if n['id'] not in mine]
    p['edges'] = [e for e in p.get('edges', [])
                  if e['from'] not in mine and e['to'] not in mine]
    # 导演多塞进来的三个空结局
    p['nodes'] = [n for n in p['nodes'] if not (
        n['id'] in ('n18', 'n19', 'n20'))]
    build_options(p)
    build_opening(p)
    for node in p['nodes']:
        if node['type'] in ('事件', '结局'):
            build_node(node)
    json.dump(p, open(PROJ, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('nodes', len(p['nodes']), 'edges', len(p['edges']))
    print('事件/结局 已铺演出：', sum(1 for n in p['nodes']
                                    if n['type'] in ('事件', '结局')))
    return 0


if __name__ == '__main__':
    sys.exit(main())
