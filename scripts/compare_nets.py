"""Compare pin membership and names from two independent native EDA exports."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys
from zipfile import BadZipFile

sys.dont_write_bytecode = True


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError(f'重复 JSON 键 {k}')
        result[k] = v
    return result


def normalise(path):
    """One design per file. Ref and net must include native instance scope when local."""
    data = json.loads(path.read_text('utf-8-sig'), object_pairs_hook=unique)
    if 'components' in data and 'pins' in data:
        raise ValueError('不能混用两种网表结构')
    if 'components' in data:
        items = []
        for c in data['components'].values():
            ref = c['props']['Designator']
            if not c['pinInfoMap']:
                raise ValueError(f'{ref} 引脚表为空，请先确认机械件或漏导出')
            for key, pin in c['pinInfoMap'].items():
                num = pin['number']
                if str(num) != key:
                    raise ValueError(f'{ref} 的原生脚号与索引不一致，须人工核对后转为通用表')
                items.append(dict(ref=ref, pin=num, net=pin['net']))
    else:
        items = data['pins']
    if not isinstance(items, list) or not items:
        raise ValueError('缺少逐脚记录')
    result = {}
    for rec in items:
        ref, num, net = rec['ref'], rec['pin'], rec['net']
        nc = rec.get('nc')
        if not all(isinstance(x,str) and x == x.strip() and x for x in (ref, num)):
            raise ValueError('位号及脚号须为非空字符串并保留前导零')
        if not isinstance(net, str) or net != net.strip():
            raise ValueError(f'{ref}.{num} 网络名无效')
        if nc is not None and type(nc) is not bool:
            raise ValueError('nc 必须是布尔值')
        if net and nc:
            raise ValueError(f'{ref}.{num} 同时有网和 NC')
        if (ref,num) in result:
            raise ValueError(f'{ref}.{num} 重复，核对板卡、层次路径及多单元符号')
        result[(ref,num)] = (net, nc)
    return result


def nc_flags(path, selected):
    from audit_epro import read, info, symbol_pins
    docs = read(path)
    pages = [d for ty,d in docs.values() if ty == 'SCH_PAGE']
    groups = {info(d).get('schematic') for d in pages}
    if selected:
        groups = {k for k in groups if k == selected or info(docs.get(k,('',{}))[1]).get('title') == selected}
    if len(groups) != 1:
        raise ValueError('用 --schematic 指定唯一原理图名或 UUID')
    flags = {}
    for page in pages:
        if info(page).get('schematic') not in groups:
            continue
        for ref, num, pos, mark in symbol_pins(docs, page):
            if num is None or not str(num).strip() or (ref,str(num)) in flags:
                raise ValueError(f'{ref} 的 NC 映射无法唯一确定')
            flags[(ref,str(num))] = mark
    if not flags:
        raise ValueError('缺少带库符号的完整原理图快照')
    return flags


def group(pins):
    by_net = defaultdict(set)
    for ident, (net, _) in pins.items():
        if net:
            by_net[net].add(ident)
    return by_net


def compare(expected, observed, markers=None, allow_auto=False, expected_markers=None):
    before, after = group(expected), group(observed)
    diffs, pending, renamed, member_diffs = [], [], set(), []
    for key in sorted(set(expected) | set(observed) | set(markers or {}) | set(expected_markers or {})):
        if key not in expected or key not in observed:
            diffs.append([*key, 'pin_set', expected.get(key), observed.get(key)])
            continue
        old, planned_nc = expected[key]
        new, actual_nc = observed[key]
        if expected_markers is not None:
            if key not in expected_markers:
                diffs.append([*key, 'no_expected_symbol_pin'])
            else:
                if planned_nc is not None and planned_nc != expected_markers[key]:
                    diffs.append([*key, 'conflicting_expected_nc_sources'])
                planned_nc = expected_markers[key]
        if markers is not None:
            if key not in markers:
                diffs.append([*key,'no_symbol_pin'])
            else:
                if actual_nc is not None and actual_nc != markers[key]:
                    diffs.append([*key, 'conflicting_nc_sources'])
                actual_nc = markers[key]
        if old and planned_nc:
            diffs.append([*key, 'expected_connected_and_nc'])
        if not old:
            if planned_nc is None:
                pending.append([*key, 'expected'])
            elif not planned_nc:
                diffs.append([*key, 'unresolved_plan'])
        if not old and not new and None not in (planned_nc, actual_nc) and planned_nc != actual_nc:
            diffs.append([*key, 'nc_changed', planned_nc, actual_nc])
        if new and actual_nc:
            diffs.append([*key, 'connected_and_nc'])
        if not new:
            if actual_nc is None:
                pending.append([*key,'observed'])
            elif not actual_nc:
                diffs.append([*key, 'floating'])
        if old and new and before[old] != after[new]:
            member_diffs.append(list(key))
        if old != new:
            if (allow_auto and re.fullmatch(r'\$\d+N\d+', old) and
                    re.fullmatch(r'\$\d+N\d+', new) and before[old] == after[new]):
                renamed.add((old,new))
            else:
                diffs.append([*key, 'net_name', old, new])
    single = [[k, *next(iter(v))] for k,v in sorted(after.items()) if len(v) == 1]
    code = 1 if diffs or member_diffs else (3 if pending else 0)
    return code, dict(result={0:'matched',1:'differences',3:'nc_unverified'}[code],
                      expected_pins=len(expected), observed_pins=len(observed),
                      observed_nets=len(after), empty_net_pins=sum(not net for net,nc in observed.values()),
                      changes=diffs, changed_peer_sets=member_diffs,
                      nc_unverified=pending, auto_renames=sorted(renamed), check_single_pin_nets=single)


def main():
    ap = argparse.ArgumentParser(description='逐脚比对意图或旧网表与 EDA 读回网表，每次一块板')
    ap.add_argument('expected', type=Path)
    ap.add_argument('observed', type=Path)
    ap.add_argument('--expected-nc-from', type=Path, help='排版前的完整原理图快照，用于核对旧版 NC')
    ap.add_argument('--nc-from', type=Path, help='与读回网表同版的嘉立创EDA工程快照')
    ap.add_argument('--schematic', help='快照内的原理图名或 UUID')
    ap.add_argument('--allow-auto-renames', action='store_true', help='仅放行成员完全相同的系统自动网名变更')
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')
    if args.schematic and not (args.nc_from or args.expected_nc_from):
        ap.error('--schematic 需要配合原理图快照使用')
    if args.expected_nc_from and args.nc_from and args.expected_nc_from.resolve() == args.nc_from.resolve():
        ap.error('旧版和新版需要独立的 NC 证据')
    if args.expected.resolve() == args.observed.resolve():
        ap.error('需要两份独立的输入，不能与自己比较')
    try:
        markers = nc_flags(args.nc_from,args.schematic) if args.nc_from else None
        baseline = nc_flags(args.expected_nc_from,args.schematic) if args.expected_nc_from else None
        code, report = compare(normalise(args.expected), normalise(args.observed), markers,
                               args.allow_auto_renames, baseline)
    except (TypeError, ValueError, OSError, AttributeError, KeyError, IndexError, BadZipFile) as exc:
        ap.error(f'网表或快照不可用。{exc}')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == '__main__':
    sys.exit(main())
