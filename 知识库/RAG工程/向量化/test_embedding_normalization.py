"""Audit one representation for indexed questions and incoming questions."""
import copy,sys,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
RAG=Path(__file__).resolve().parents[1]
for path in [RAG,RAG/'向量化',RAG/'向量数据库']:
    if str(path) not in sys.path:sys.path.insert(0,str(path))
from activity_normalization import NORMALIZATION_VERSION,normalize_activity_aliases
from embed_queries import QueryEmbedder,input_normalization_manifest
import qdrant_rules

class EmbeddingNormalizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets=qdrant_rules.Assets();cls.embedder=QueryEmbedder()
    def test_alias_and_nfkc_have_identical_inference_vectors(self):
        texts=['双十二有哪些活动？','双12有哪些活动?','双一二有哪些活动?']
        vectors,lengths=self.embedder.encode(texts)
        self.assertEqual(len(set(lengths)),1)
        for vector in vectors[1:]:np.testing.assert_array_equal(vectors[0],vector)
    def test_raw_queries_keep_ids_and_encoded_text_is_auditable(self):
        self.assertEqual(len(self.assets.records),404)
        self.assertTrue(any('双十二' in r['query'] for r in self.assets.records))
        for row in self.assets.records:
            self.assertEqual(row['encoded_text'],normalize_activity_aliases(row['query']))
            self.assertEqual(row['input_normalization_version'],NORMALIZATION_VERSION)
    def test_config_manifest_and_runtime_normalizer_are_identical(self):
        expected=input_normalization_manifest()
        self.assertEqual(self.assets.ec['input_normalization'],expected)
        self.assertEqual(self.assets.em['input_normalization'],expected)
        self.assertEqual(self.assets.em['new_vectors_calculated'],404)
        self.assertEqual(self.assets.em['reused_vectors'],0)
    def test_changed_normalizer_config_is_rejected_before_search(self):
        original=copy.deepcopy(self.assets.ec['input_normalization'])
        try:
            self.assets.ec['input_normalization']['version']='invalid-version'
            with self.assertRaisesRegex(ValueError,'Input normalization changed'):self.assets.check_fresh()
        finally:self.assets.ec['input_normalization']=original
    def test_tampered_encoded_query_is_rejected_even_when_original_id_is_valid(self):
        original_rows=qdrant_rules.rows
        def tamper(path):
            result=original_rows(path)
            if Path(path).name=='query_vectors.jsonl':result[0]['encoded_text']='wrong encoded text'
            return result
        with patch.object(qdrant_rules,'rows',side_effect=tamper):
            with self.assertRaisesRegex(ValueError,'Vector text normalization mismatch'):qdrant_rules.Assets()

if __name__=='__main__':unittest.main(verbosity=2)
