"""Meaningful service contracts around real-model integration, using controlled logits."""
import copy
import unittest
from unittest.mock import Mock
import numpy as np
import test_campaigns as fixtures


class RerankedServiceTests(unittest.TestCase):
    setUp=fixtures.ScopeCacheTests.setUp
    retrieve=fixtures.ScopeCacheTests.retrieve
    ids=fixtures.ScopeCacheTests.ids

    def test_final_order_is_cross_encoder_order_not_rrf_or_article_number(self):
        self.service.reranker.scores={'b':-1,'g':2}
        result=self.retrieve(general=True)
        self.assertEqual(self.ids(result),['g','b'])
        self.assertEqual(result['hits'][0]['fusion_rank'],2)
        self.assertEqual(result['hits'][0]['rerank_rank'],1)
        self.assertEqual(result['reranker'],'controlled-query-rule-reranker')
        self.assertEqual(result['rerank_observation']['pairs'],2)

    def test_alias_normalization_is_shared_by_embedding_lexical_and_reranker(self):
        result=self.retrieve(query='双十二有什么优惠')
        self.assets.encode.assert_called_once_with(['双12有什么优惠'])
        self.assertEqual(self.service.bm25.search.call_args.args[0],'双12有什么优惠')
        self.assertEqual(self.service.reranker.calls[0]['query'],'双12有什么优惠')
        self.assertEqual(result['query'],'双十二有什么优惠')
        self.assertEqual(result['normalized_query'],'双12有什么优惠')
        self.assertEqual(self.retrieve(query='双12有什么优惠')['cache_mode'],'direct')

    def test_cached_cross_encoder_is_not_run_again_for_exact_normalized_query(self):
        self.retrieve();result=self.retrieve()
        self.assertEqual(len(self.service.reranker.calls),1)
        self.assertEqual(result['cache_mode'],'direct')
        self.assertTrue(result['rerank_observation']['cache_reused'])

    def test_similar_question_always_runs_cross_encoder_again(self):
        self.retrieve();result=self.retrieve(query='那优惠呢')
        self.assertEqual(result['cache_mode'],'rerank')
        self.assertEqual(len(self.service.reranker.calls),2)
        self.assertFalse(result['rerank_observation']['cache_reused'])

    def test_model_bm25_or_configuration_change_invalidates_direct_cache(self):
        self.retrieve()
        for mutate in [lambda:setattr(self.service.reranker,'fingerprint','controlled-v2'),
                       lambda:setattr(self.service.bm25,'fingerprint','controlled-bm25-v2'),
                       lambda:self.service.reranker.config.update(dense_weight=.5,bm25_weight=.5)]:
            mutate();self.assertEqual(self.retrieve()['cache_mode'],'full')

    def test_legacy_rrf_only_cache_cannot_skip_model(self):
        self.retrieve();self.state['rag_cache'].pop('pipeline_version')
        self.assertEqual(self.retrieve()['cache_mode'],'full')
        self.assertEqual(len(self.service.reranker.calls),2)

    def test_best_dense_gate_and_cross_encoder_gate_use_separate_scales(self):
        self.service.reranker.scores={'b':-10}
        result=self.retrieve()
        self.assertTrue(result['passed'])
        self.assertEqual(result['recall_gate']['threshold'],.5)
        self.assertIsNone(result['rerank_gate']['threshold'])
        self.service.reranker.config['minimum_relevance_logit']=0
        result=self.retrieve();self.assertFalse(result['passed']);self.assertEqual(result['hits'],[])
        self.assertTrue(result['recall_gate']['passed']);self.assertFalse(result['rerank_gate']['passed'])

    def test_lexical_only_recall_is_included_without_invented_dense_rrf_rank(self):
        groups=self.service.client.query_points_groups.return_value.groups
        self.service.client.query_points_groups.return_value.groups=[g for g in groups if g.id!='b']
        result=self.retrieve();self.assertEqual(self.ids(result),['b'])
        hit=result['hits'][0];self.assertIsNone(hit['dense_rank'])
        self.assertAlmostEqual(hit['fusion_score'],.25/61)
        self.assertAlmostEqual(hit['score'],.99)

    def test_candidate_summary_contains_all_candidates_and_ranking_stages(self):
        result=self.retrieve(general=True)
        self.assertEqual(len(result['candidate_summary']),result['candidate_count'])
        for row in result['candidate_summary']:
            for key in ['dense_rank','bm25_rank','fusion_rank','rerank_rank','rerank_logit','rerank_score']:
                self.assertIn(key,row)

    def test_rerank_path_can_recover_a_parent_outside_previous_candidates(self):
        self.retrieve(general=True)
        self.state['rag_cache']['candidates']=[row for row in self.state['rag_cache']['candidates'] if row['parent_chunk_id']!='g']
        self.state['rag_cache']['hits']=[row for row in self.state['rag_cache']['hits'] if row['parent_chunk_id']!='g']
        result=self.retrieve(query='那优惠呢',general=True)
        self.assertEqual(result['cache_mode'],'rerank');self.assertIn('g',self.ids(result))


if __name__=='__main__':unittest.main(verbosity=2)
