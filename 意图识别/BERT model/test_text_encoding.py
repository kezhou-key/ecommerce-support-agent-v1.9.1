import json
import tempfile
import unittest
from pathlib import Path
from text_encoding import DEFAULT_POLICY,encode_text,load_policy,validate_policy

class CharacterTokenizer:
    def encode(self,text,**kwargs):
        return [ord(c) for c in text]
    def num_special_tokens_to_add(self,pair=False):
        return 2
    def build_inputs_with_special_tokens(self,ids):
        return [101]+ids+[102]
    def create_token_type_ids_from_sequences(self,ids):
        return [0]*(len(ids)+2)

class TextEncodingTests(unittest.TestCase):
    def setUp(self):
        self.tokenizer=CharacterTokenizer()

    def test_short_text_is_unchanged(self):
        features,meta=encode_text(self.tokenizer,'查退款')
        self.assertEqual(features['input_ids'],[101]+[ord(c) for c in '查退款']+[102])
        self.assertEqual(meta['encoding_mode'],'full')
        self.assertFalse(meta['truncated'])

    def test_tail_request_survives_old_64_limit(self):
        text='背景'*70+'转人工'
        features,meta=encode_text(self.tokenizer,text)
        self.assertEqual(features['input_ids'][-4:-1],[ord(c) for c in '转人工'])
        self.assertFalse(meta['truncated'])

    def test_overflow_keeps_both_ends(self):
        features,meta=encode_text(self.tokenizer,'头'+'背'*600+'尾')
        self.assertEqual(len(features['input_ids']),256)
        self.assertEqual(features['input_ids'][1],ord('头'))
        self.assertEqual(features['input_ids'][-2],ord('尾'))
        self.assertEqual(meta['omitted_tokens'],348)
        self.assertEqual(meta['encoding_mode'],'head_tail')

    def test_exact_capacity_is_not_truncated(self):
        features,meta=encode_text(self.tokenizer,'字'*254)
        self.assertEqual(len(features['input_ids']),256)
        self.assertFalse(meta['truncated'])

    def test_all_input_fields_match(self):
        features,_=encode_text(self.tokenizer,'字'*600)
        self.assertEqual({len(v) for v in features.values()},{256})
        self.assertEqual(set(features['attention_mask']),{1})

    def test_legacy_model_keeps_old_head_policy(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder)/'training_manifest.json').write_text('{"max_length":64}',encoding='utf-8')
            policy=load_policy(folder)
            features,meta=encode_text(self.tokenizer,'头'+'背'*100+'尾',policy)
            self.assertEqual(len(features['input_ids']),64)
            self.assertNotIn(ord('尾'),features['input_ids'])
            self.assertEqual(meta['encoding_mode'],'head')

    def test_explicit_model_policy_takes_precedence(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder)/'training_manifest.json').write_text('{"max_length":64}',encoding='utf-8')
            (Path(folder)/'input_policy.json').write_text(json.dumps(DEFAULT_POLICY),encoding='utf-8')
            self.assertEqual(load_policy(folder)['max_length'],256)

    def test_invalid_policy_and_empty_input_fail(self):
        for policy in [dict(max_length=513,overflow_strategy='head'),dict(max_length=64,overflow_strategy='unknown')]:
            with self.assertRaises(ValueError):
                validate_policy(policy)
        with self.assertRaises(ValueError):
            encode_text(self.tokenizer,' ')

if __name__=='__main__':
    unittest.main()
