"""Shared train/inference encoding, with versioned per-model compatibility."""
import json
from pathlib import Path

DEFAULT_POLICY = dict(version='3.0',max_length=256,overflow_strategy='head_tail',padding='dynamic')

def validate_policy(policy):
    if not isinstance(policy,dict) or not isinstance(policy.get('max_length'),int) or not 4<=policy['max_length']<=512:
        raise ValueError('input max_length must be an integer between 4 and 512')
    if policy.get('overflow_strategy') not in ('head','head_tail'):
        raise ValueError('unsupported overflow strategy')
    return dict(policy)

def load_policy(model_dir):
    path=Path(model_dir)/'input_policy.json'
    if path.exists():
        return validate_policy(json.loads(path.read_text(encoding='utf-8')))
    manifest=Path(model_dir)/'training_manifest.json'
    old=json.loads(manifest.read_text(encoding='utf-8')) if manifest.exists() else {}
    return validate_policy(dict(version='legacy',max_length=old.get('max_length',64),overflow_strategy='head',padding='dynamic'))

def encode_text(tokenizer,text,policy=None):
    if not isinstance(text,str) or not text.strip():
        raise ValueError('text must be non-empty')
    policy=validate_policy(DEFAULT_POLICY if policy is None else policy)
    raw=tokenizer.encode(text,add_special_tokens=False,truncation=False,verbose=False)
    overhead=tokenizer.num_special_tokens_to_add(pair=False)
    capacity=policy['max_length']-overhead
    if capacity<1:
        raise ValueError('no content capacity after special tokens')
    original=len(raw)+overhead
    omitted=max(0,len(raw)-capacity)
    if omitted:
        if policy['overflow_strategy']=='head_tail':
            head=(capacity+1)//2
            selected=raw[:head]+raw[-(capacity-head):]
            mode='head_tail'
        else:
            selected=raw[:capacity]
            mode='head'
    else:
        selected=raw
        mode='full'
    ids=tokenizer.build_inputs_with_special_tokens(selected)
    features=dict(input_ids=ids,attention_mask=[1]*len(ids),
                  token_type_ids=tokenizer.create_token_type_ids_from_sequences(selected))
    return features,dict(token_count=original,used_token_count=len(ids),truncated=bool(omitted),
                         omitted_tokens=omitted,encoding_mode=mode,max_length=policy['max_length'])
