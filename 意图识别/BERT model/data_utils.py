"""V2 data contracts and split checks (standard library only)."""
import hashlib
import json
import unicodedata
import re
from pathlib import Path

LABELS = ('chitchat', 'logistics', 'promo_1111', 'refund_progress', 'return_consult', 'transfer_human')
MAX_LENGTH = 256

def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text).lower() if c.isalnum())

def load_records(path, system=False):
    path = Path(path)
    if path.suffix.lower() == '.md':
        return load_markdown(path, system=system)
    rows, ids = [], set()
    for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f'{path.name}:{number}: invalid JSON') from error
        if not isinstance(row, dict) or not isinstance(row.get('text'), str) or not row['text'].strip():
            raise ValueError(f'{path.name}:{number}: non-empty text required')
        if system:
            action = row.get('expected_action')
            if action not in ('route', 'clarify', 'fallback'):
                raise ValueError(f'{path.name}:{number}: invalid expected_action')
            if action == 'route' and row.get('expected_label') not in LABELS:
                raise ValueError(f'{path.name}:{number}: route requires expected_label')
            if action != 'route' and row.get('expected_label') is not None:
                raise ValueError(f'{path.name}:{number}: non-route must not set expected_label')
            if not row.get('id'):
                raise ValueError(f'{path.name}:{number}: system case ID required')
            context = row.get('context', [])
            if not isinstance(context, list) or any(not isinstance(x, dict) or x.get('role') not in ('user','assistant','system') or not isinstance(x.get('content'), str) for x in context):
                raise ValueError(f'{path.name}:{number}: invalid context')
        elif row.get('label') not in LABELS:
            raise ValueError(f'{path.name}:{number}: unknown label {row.get("label")}')
        if row.get('id'):
            if row['id'] in ids:
                raise ValueError(f'{path.name}:{number}: duplicate ID {row["id"]}')
            ids.add(row['id'])
        rows.append(row)
    if not rows:
        raise ValueError(f'{path.name}: empty dataset')
    return rows

def load_markdown(path, system=False):
    """Parse the explicitly marked canonical tables. Gold labels are read from Markdown."""
    path=Path(path)
    kind='system' if system else 'classifier'
    text=path.read_text(encoding='utf-8-sig')
    start,end=f'<!-- intent-{kind}:start -->',f'<!-- intent-{kind}:end -->'
    if text.count(start)!=1 or text.count(end)!=1 or text.index(end)<text.index(start):
        raise ValueError(f'{path.name}: one ordered {kind} table marker pair required')
    lines=[line.strip() for line in text.split(start,1)[1].split(end,1)[0].splitlines() if line.strip()]
    expected=['ID','场景','历史上下文','当前输入','预期动作','预期意图','变体组','判定依据'] if system else ['ID','意图','测试分组','场景','变体组','用户输入']
    def cells(line):
        if not line.startswith('|') or not line.endswith('|'):
            raise ValueError(f'{path.name}: malformed Markdown table row')
        return [part.strip().replace(r'\|','|').replace('<br>','\n') for part in re.split(r'(?<!\\)\|',line)[1:-1]]
    if len(lines)<3 or cells(lines[0])!=expected:
        raise ValueError(f'{path.name}: unsupported table header')
    if any(not re.fullmatch(r':?-{3,}:?',part) for part in cells(lines[1])):
        raise ValueError(f'{path.name}: invalid table separator')
    rows,ids=[],set()
    for line in lines[2:]:
        values=cells(line)
        if len(values)!=len(expected):
            raise ValueError(f'{path.name}: wrong table column count')
        if system:
            case,scenario,history,content,action,label,group,reason=values
            context=json.loads(history)
            label=None if label=='-' else label.strip('`')
            if action not in ('route','clarify','fallback') or (action=='route' and label not in LABELS) or (action!='route' and label is not None):
                raise ValueError(f'{path.name}: invalid system gold {case}')
            if not isinstance(context,list) or any(not isinstance(x,dict) or x.get('role') not in ('user','assistant','system') or not isinstance(x.get('content'),str) for x in context):
                raise ValueError(f'{path.name}: invalid system context {case}')
            row=dict(id=case,text=content,expected_action=action,expected_label=label,context=context,scenario=scenario,group_id=group,suite='system',reason=reason)
        else:
            case,label,suite,scenario,group,content=values
            label=label.strip('`')
            if label not in LABELS:
                raise ValueError(f'{path.name}: unknown label {label}')
            row=dict(id=case,label=label,text=content,suite=suite,scenario=scenario,group_id=group)
        if not case or case in ids or not content.strip() or not group:
            raise ValueError(f'{path.name}: empty field or duplicate ID {case}')
        ids.add(case)
        rows.append(row)
    return rows

def assert_disjoint(splits):
    texts, groups = {}, {}
    for split, rows in splits.items():
        local = set()
        for row in rows:
            key = normalize(row['text'])
            if not key or key in local:
                raise ValueError(f'{split}: duplicate/empty normalized text: {row["text"]}')
            local.add(key)
            if key in texts and texts[key] != split:
                raise ValueError(f'text leakage: {texts[key]} -> {split}: {row["text"]}')
            texts[key] = split
            group = row.get('group_id')
            if group:
                if group in groups and groups[group] != split:
                    raise ValueError(f'group leakage: {group}')
                groups[group] = split

def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
