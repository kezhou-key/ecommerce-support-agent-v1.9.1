"""Run structural, split, manifest and mirror checks before evaluation."""
import json
from collections import Counter
from pathlib import Path
from data_utils import LABELS, assert_disjoint, load_records, sha256

def validate(base):
    base = Path(base)
    splits = {s:load_records(base.parent/f'intent_{s}.md') for s in ('train','dev','test')}
    assert_disjoint(splits)
    system = load_records(base.parent/'intent_test.md', system=True)
    manifest = json.loads((base/'data_manifest.json').read_text(encoding='utf-8'))
    for name, expected in manifest['sha256'].items():
        if sha256(base.parent/name) != expected:
            raise ValueError(f'manifest mismatch: {name}; regenerate manifest after reviewed data edits')
    for split, rows in splits.items():
        if set(r['label'] for r in rows) != set(LABELS):
            raise ValueError(f'{split}: one or more classes missing')
        if dict(Counter(r['label'] for r in rows)) != manifest['counts'][split]:
            raise ValueError(f'{split}: manifest counts mismatch')
    return dict(splits={s:len(r) for s,r in splits.items()}, system=len(system),
                test_suites=dict(Counter(r['suite'] for r in splits['test'])),
                system_scenarios=dict(Counter(r['scenario'] for r in system)),
                check='PASS: canonical Markdown tables, six labels, normalized duplicates, split/group isolation, hashes',
                limitation='Not a semantic leakage or model-quality certification')

if __name__ == '__main__':
    print(json.dumps(validate(Path(__file__).resolve().parent), ensure_ascii=False, indent=2))
