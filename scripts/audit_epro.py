"""Read EasyEDA exported v3 snapshots. Never modifies the editor or the input.
Python 3.9+, standard library only. Physical geometry is *not* a netlist.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
import json
import math
from pathlib import Path
import sys
from zipfile import BadZipFile, ZipFile, is_zipfile


@contextmanager
def stream(path):
    if not is_zipfile(path):
        with open(path, 'rb') as f:
            yield f
        return
    with ZipFile(path) as z:
        members = [s for s in z.namelist() if s.lower().endswith('.epru')]
        if len(members) != 1:
            raise ValueError('需要一个包含单份 .epru 的专业版工程快照')
        with z.open(members[0]) as f:
            yield f


def read(path):
    docs = {}
    current = None
    # Only exported snapshots, not a merge of incremental edits from clients.
    with stream(path) as source:
        for n, row in enumerate(source, 1):
            row = row.strip()
            if not row:
                continue
            if n == 1:
                row = row.removeprefix(b'\xef\xbb\xbf')
            if b'||' not in row:
                raise ValueError(f'第 {n} 行不是 V3 快照记录')
            meta, value = row.removesuffix(b'|').split(b'||', 1)
            head = json.loads(meta)
            kind = head['type']
            if kind == 'DOCHEAD':
                d = json.loads(value)
                t, k = d['docType'], d['uuid']
                current = None
                if t in ('SCH_PAGE', 'SCH', 'SYMBOL', 'BOARD'):
                    if k in docs:
                        raise ValueError('发现重复文档头，需要先从 EDA 导出合并后的快照')
                    current = defaultdict(dict)
                    docs[k] = (t, current)
                continue
            if current is None:
                continue
            item = head.get('id', kind)
            obj = json.loads(value) if value else None
            if obj is None:
                current[kind].pop(item, None)
            else:
                current[kind][item] = obj
    dead = {k for k, (_, d) in docs.items() if any(v.get('isDelete') for v in d['DELETE_DOC'].values())}
    for t, relation in [('SCH', 'board'), ('SCH_PAGE', 'schematic')]:
        dead.update(k for k, (typ, data) in docs.items() if t == typ and info(data).get(relation) in dead)
    return {k: d for k, d in docs.items() if k not in dead}


def info(d):
    return next(iter(d.get('META', {}).values()), {})


def properties(d):
    a = defaultdict(dict)
    for v in d.get('ATTR', {}).values():
        a[v.get('parentId')][v.get('key')] = v.get('value')
    return a


def parts(d):
    attrs = properties(d)
    for key, c in d['COMPONENT'].items():
        values = {**(c.get('attrs') or {}), **attrs[key]}
        ref = values.get('Designator')
        if ref and str(ref).strip():
            yield key, c, values


def segments(d):
    wires = {k: [] for k in d['WIRE']}
    for v in d['LINE'].values():
        g = v.get('lineGroup')
        if g in wires:
            wires[g].append(((v['startX'], v['startY']), (v['endX'], v['endY'])))
    for k, w in d['WIRE'].items():
        if wires[k]:
            continue
        for coords in w.get('dots') or []:
            if len(coords) % 2 or len(coords) < 4:
                raise ValueError('WIRE.dots 不完整')
            points = list(zip(coords[::2], coords[1::2]))
            wires[k].extend(zip(points, points[1:]))
    return wires


def labels(d):
    for attr in d.get('ATTR', {}).values():
        if (attr.get('key') == 'NET' and attr.get('valueVisible') and
                str(attr.get('value') or '').strip() and attr.get('parentId') in d['WIRE']):
            yield attr


def projected(c, sym):
    """Project symbol-local terminals into schematic coordinates."""
    pins = sym.get('PIN', {})
    variants = {v.get('partId') for v in pins.values()}
    selected = c.get('partId')
    rot = math.radians(c.get('rotation') or 0)
    co, si = math.cos(rot), math.sin(rot)
    for pid, pin in pins.items():
        if pin.get('partId') != selected and len(variants) > 1:
            continue
        u = pin['x'] * (-1 if c.get('isMirror') else 1)
        v = pin['y']
        xy = (round(c['x'] + co*u - si*v, 6), round(c['y'] + si*u + co*v, 6))
        yield pid, xy


def symbol_pins(docs, d):
    """Yield pin number, actual geometry and separate native NC evidence."""
    attrs = properties(d)
    for key, c, a in parts(d):
        sym = docs.get(a.get('Symbol'), ('', {}))[1]
        props = properties(sym)
        for pid, xy in projected(c, sym):
            flag = attrs[f'{key}-{pid}'].get('NO_CONNECT')
            yield (str(a['Designator']), props[pid].get('Pin Number'), xy, flag in ('yes', True))


def on_segment(p, line):
    # Tolerance only for serialisation noise. Never move a node to make it pass.
    a, b = line
    if a == b:
        return math.dist(p, a) <= 1e-6
    dx, dy = b[0]-a[0], b[1]-a[1]
    return (abs(dx*(p[1]-a[1])-dy*(p[0]-a[0])) <= 1e-6*math.hypot(dx, dy)
            and all(min(i,j)-1e-6 <= x <= max(i,j)+1e-6 for x,i,j in zip(p,a,b)))


def trace_features(lines):
    """Count turns at degree-two vertices only. Split T nodes are not kinks."""
    incident = defaultdict(set)
    diagonal = 0
    for a, b in lines:
        if a == b:
            continue
        incident[a].add(b)
        incident[b].add(a)
        diagonal += (a[0] != b[0] and a[1] != b[1])
    corners = []
    for p, neighbours in incident.items():
        if len(neighbours) == 2:
            a, b = neighbours
            if (a[0]-p[0])*(b[1]-p[1]) != (b[0]-p[0])*(a[1]-p[1]):
                corners.append(p)
    return corners, diagonal, max(map(len, incident.values()), default=0), [p for p,n in incident.items() if len(n)>=4]


def inspect(docs, d, allowed=None, blocked=()):
    wires, attrs = segments(d), properties(d)
    parts_here = list(parts(d))
    pins = list(symbol_pins(docs, d))
    refs = {a['Designator'] for _, _, a in parts_here}
    frame = next((a for a in attrs.values() if 'Page Size' in a), {})
    width = float(frame.get('Width') or 0)
    text = [v for v in d['TEXT'].values() if str(v.get('value') or '').strip()]
    ls = list(labels(d))
    hints = defaultdict(list)
    by_vertex = defaultdict(set)
    by_wire = defaultdict(set)
    for wid, lines in wires.items():
        for a, b in lines:
            for xy in (a, b):
                by_vertex[tuple(round(x, 6) for x in xy)].add(wid)
    pin_sites = defaultdict(list)
    at_site = defaultdict(set)
    for ref, number, p, nc in pins:
        if not nc:
            pin_sites[ref].append(p)
            at_site[p].add(ref)
            for wid in by_vertex[p]:
                by_wire[wid].add(ref)
    marked = {a['parentId'] for a in ls}
    flags = set()
    for cid,c in d['COMPONENT'].items():
        sym = docs.get(attrs[cid].get('Symbol'), ('',{}))[1]
        if info(sym).get('docType') in (18, 19):
            for _, site in projected(c, sym):
                flags.add(site)
                marked.update(by_vertex[site])
    for ref, points in pin_sites.items():
        if len(points) >= 2 and all(p in flags or by_vertex[p] & marked for p in points):
            if all(at_site[p] == {ref} for p in points) and all(by_wire[w] <= {ref} for p in points for w in by_vertex[p]):
                hints['labels_only_candidates'].append(ref)
    for lab in ls:
        p = (lab.get('x', lab.get('positionX')), lab.get('y', lab.get('positionY')))
        paths = wires[lab['parentId']]
        if None in p or not any(on_segment(p, line) for line in paths):
            hints['check_label_origin'].append([lab['value'], p])
    totals = []
    vlines, hlines = [], []
    for wid, lines in wires.items():
        net = attrs[wid].get('NET') or ''
        if not lines:
            hints['no_geometry'].append(wid)
            continue
        length = sum(math.dist(a, b) for a,b in lines)
        longest = max(math.dist(a,b) for a,b in lines)
        totals.append((length, longest))
        turns, diag, degree, hubs = trace_features(lines)
        where = [net, lines[0][0]]
        if length == 0:
            hints['point_wires'].append(where)
        if width and longest >= width/6:
            hints['long_segments'].append([net, round(longest, 3), max(lines, key=lambda ab: math.dist(*ab))])
        if diag:
            hints['diagonal'].append(where)
        for hub in hubs:
            hints['complex_junctions'].append([net, hub])
        if degree == 2 and len(turns) >= 3:
            hints['many_turns'].append([net, turns])
        # Small single bends are often intentional grid adaptations.
        if degree == 2 and len(turns) >= 2 and width and any(0 < math.dist(a,b) < width/500 for a,b in lines):
            hints['tiny_jogs'].append([net, turns])
        for (x,y),(u,v) in lines:
            if x == u and v != y:
                vlines.append((x,min(y,v),max(y,v),wid))
            if y == v and u != x:
                hlines.append((y,min(x,u),max(x,u),wid))
    for x,lo,hi,a in vlines:
        for y,left,right,b in hlines:
            if a != b and left < x < right and lo < y < hi:
                hints['interior_crossings'].append([x,y])
    if allowed is not None:
        for t in text:
            if t['value'].strip() not in allowed:
                hints['non_title_text'].append([t['value'], t.get('x'), t.get('y')])
    # Only test points against measured, user-supplied reserved rectangles.
    if blocked:
        points = [(a['Designator'], c['x'], c['y']) for _,c,a in parts_here]
        points += [('TEXT', q.get('x'), q.get('y')) for q in text]
        points += [(q['value'], q.get('x'), q.get('y')) for q in ls]
        for name, x, y in points:
            if x is not None and y is not None and any(l <= x <= r and b <= y <= t for l,b,r,t in blocked):
                hints['reserved_origins'].append([name,x,y])
        for lines in wires.values():
            for p,q in lines:
                if (p[0] == q[0] or p[1] == q[1]) and any(
                    min(p[0],q[0]) <= r and max(p[0],q[0]) >= l and min(p[1],q[1]) <= t and max(p[1],q[1]) >= b
                    for l,b,r,t in blocked):
                    hints['reserved_wires'].append([p,q])
    sch = info(docs.get(info(d).get('schematic'), ('',{}))[1])
    board = info(docs.get(sch.get('board'), ('',{}))[1])
    return dict(board=board.get('title'), schematic=sch.get('title'), page=info(d).get('title'),
                paper=frame.get('Page Size'), width=width or None, height=float(frame.get('Height') or 0) or None,
                placed=len(parts_here), symbols_with_pins=len({p[0] for p in pins}),
                refs_without_pin_geometry=sorted(refs - {p[0] for p in pins}),
                wire_groups=len(wires), visible_wire_labels=len(ls),
                wire_length=round(sum(t[0] for t in totals), 3),
                longest_segment=round(max((t[1] for t in totals),default=0),3),
                free_text=len(text), font_counts=dict(Counter(str(t.get('fontSize')) for t in text)),
                rectangles=len(d['RECT']), review=dict(hints))


def main():
    cli = argparse.ArgumentParser(description='嘉立创EDA 原生快照只读几何筛查，不推断电气通断')
    cli.add_argument('snapshot', type=Path)
    cli.add_argument('--titles', type=Path, help='本次接受的标题，每行一个')
    cli.add_argument('--page', help='指定唯一图页名或 UUID')
    cli.add_argument('--exclude', nargs=4, type=float, action='append', metavar=('XMIN','YMIN','XMAX','YMAX'))
    cli.add_argument('--detail', action='store_true', help='列出候选位置、文字与位号')
    args = cli.parse_args()
    if sys.stdout.encoding:
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        docs = read(args.snapshot)
        allowed = None
        if args.titles:
            allowed = {s.strip() for s in args.titles.read_text('utf-8-sig').splitlines() if s.strip()}
        pages = [(k,d) for k,(t,d) in docs.items() if t == 'SCH_PAGE' and
                 (not args.page or args.page in (k,info(d).get('title')))]
        if not pages or ((args.page or args.exclude) and len(pages) != 1):
            cli.error('未找到活动图页或目标不唯一，指定 --page 和原生图页 UUID')
        if any(l >= r or b >= t for l,b,r,t in args.exclude or []):
            cli.error('禁放矩形须按 xmin ymin xmax ymax 提供')
        output = []
        for key,d in pages:
            item = inspect(docs, d, allowed, args.exclude)
            if not args.detail:
                item['review'] = {k:len(v) for k,v in item['review'].items()}
            else:
                item['page_id'] = key
            output.append(item)
        print(json.dumps(output, ensure_ascii=False, indent=2))
    except (ValueError, TypeError, OSError, BadZipFile, KeyError, AttributeError, IndexError) as exc:
        cli.error(f'无法可靠读取快照，改用原生接口核对。{exc}')


if __name__ == '__main__':
    main()
