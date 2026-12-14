"""Provider usage normalization and retry accounting; no external requests."""
import copy,io,json,unittest
from unittest.mock import patch
from urllib.error import HTTPError
from llm_clients import LLM,TOKEN_FIELDS,normalized_token_usage,token_usage_summary
from llm_config import defaults

class FakeCredentials:
    def read(self,role):return 'only-a-local-test-secret'

class FakeStore:
    credentials=FakeCredentials()
    def get_settings(self):
        result=defaults()
        result.update(answer_llm_base_url='http://127.0.0.1:1/v1',answer_llm_model='test-model')
        return result

class Response(io.BytesIO):
    status=200
    def __init__(self,usage,content=None):
        body=dict(choices=[dict(message=dict(content=content or '{"sentences":[{"text":"订单运输中。","evidence_ids":["order"]}]}'))],model='test-model')
        if usage is not ...:body['usage']=usage
        super().__init__(json.dumps(body,ensure_ascii=False).encode())

def attempt(usage):return dict(http_attempted=True,token_usage=normalized_token_usage(usage))

class NormalizationTests(unittest.TestCase):
    def test_openai_reported_usage_and_cache(self):
        source=dict(prompt_tokens=100,completion_tokens=20,total_tokens=120,
            prompt_tokens_details=dict(cached_tokens=64),completion_tokens_details=dict(reasoning_tokens=8),extra_counter=7)
        value=normalized_token_usage(source)
        self.assertEqual(value['status'],'provider_reported')
        self.assertEqual([value[key] for key in TOKEN_FIELDS],[100,20,120,64,36,8])
        self.assertEqual(value['field_sources']['cached_prompt_tokens'],['prompt_tokens_details.cached_tokens'])
        self.assertEqual(value['field_sources']['uncached_prompt_tokens'],['derived:prompt_tokens-cached_prompt_tokens'])
        self.assertEqual(source['extra_counter'],7)

    def test_deepseek_explicit_hit_and_miss(self):
        value=normalized_token_usage(dict(prompt_tokens=100,completion_tokens=20,total_tokens=120,
            prompt_cache_hit_tokens=64,prompt_cache_miss_tokens=36))
        self.assertEqual(value['cached_prompt_tokens'],64);self.assertEqual(value['uncached_prompt_tokens'],36)
        self.assertEqual(value['status'],'provider_reported')

    def test_explicit_zero_is_not_missing(self):
        value=normalized_token_usage(dict(prompt_tokens=0,completion_tokens=0,total_tokens=0,
            prompt_tokens_details=dict(cached_tokens=0),completion_tokens_details=dict(reasoning_tokens=0)))
        self.assertEqual(value['prompt_tokens'],0);self.assertEqual(value['cached_prompt_tokens'],0)
        self.assertEqual(value['reasoning_tokens'],0);self.assertEqual(value['uncached_prompt_tokens'],0)

    def test_only_exact_cache_difference_is_derived_not_missing_total(self):
        value=normalized_token_usage(dict(prompt_tokens=100,completion_tokens=20,prompt_tokens_details=dict(cached_tokens=64)))
        self.assertIsNone(value['total_tokens']);self.assertEqual(value['uncached_prompt_tokens'],36)
        self.assertTrue(all(normalized_token_usage(None)[key] is None for key in TOKEN_FIELDS))
        self.assertEqual(normalized_token_usage(None)['status'],'usage_not_returned')

    def test_miss_stays_unknown_when_input_or_hit_not_reported(self):
        for source in [dict(prompt_tokens=100),dict(prompt_tokens_details=dict(cached_tokens=64)),dict(completion_tokens=20)]:
            with self.subTest(source=source):self.assertIsNone(normalized_token_usage(source)['uncached_prompt_tokens'])

    def test_explicit_miss_is_preserved_as_reported(self):
        value=normalized_token_usage(dict(prompt_tokens=100,prompt_cache_hit_tokens=100,prompt_cache_miss_tokens=0))
        self.assertEqual(value['uncached_prompt_tokens'],0)
        self.assertEqual(value['field_sources']['uncached_prompt_tokens'],['prompt_cache_miss_tokens'])

    def test_explicit_invalid_miss_is_not_replaced_with_derived_value(self):
        for invalid in [None,True,-1,1.5,'36',101]:
            with self.subTest(invalid=invalid):
                value=normalized_token_usage(dict(prompt_tokens=100,prompt_cache_hit_tokens=64,prompt_cache_miss_tokens=invalid))
                self.assertIsNone(value['uncached_prompt_tokens'])
                self.assertNotIn('uncached_prompt_tokens',value['field_sources'])
                self.assertEqual(value['status'],'provider_inconsistent')

    def test_unsupported_input_token_semantics_not_reinterpreted(self):
        value=normalized_token_usage(dict(input_tokens=100,output_tokens=20,cache_read_input_tokens=64))
        self.assertEqual(value['status'],'usage_not_supported')
        self.assertTrue(all(value[key] is None for key in TOKEN_FIELDS))

    def test_invalid_values_do_not_turn_into_counts_or_raise(self):
        for field in TOKEN_FIELDS[:3]:
            for bad in [True,-1,1.5,'10',None]:
                with self.subTest(field=field,bad=bad):
                    value=normalized_token_usage({field:bad})
                    self.assertEqual(value['status'],'provider_inconsistent');self.assertIsNone(value[field])

    def test_non_object_usage_is_inconsistent(self):
        self.assertEqual(normalized_token_usage('not-usage')['status'],'provider_inconsistent')

    def test_alias_agreement_is_accepted_but_conflict_not_guessed(self):
        agreed=dict(prompt_tokens=10,prompt_tokens_details=dict(cached_tokens=4),prompt_cache_hit_tokens=4)
        self.assertEqual(normalized_token_usage(agreed)['cached_prompt_tokens'],4)
        agreed['prompt_cache_hit_tokens']=5;value=normalized_token_usage(agreed)
        self.assertIsNone(value['cached_prompt_tokens']);self.assertIn('conflicting_aliases:cached_prompt_tokens',value['issues'])

    def test_cache_cannot_exceed_input(self):
        value=normalized_token_usage(dict(prompt_tokens=10,prompt_tokens_details=dict(cached_tokens=11)))
        self.assertIsNone(value['cached_prompt_tokens']);self.assertEqual(value['prompt_tokens'],10)
        self.assertEqual(value['status'],'provider_inconsistent')
        self.assertIsNone(value['uncached_prompt_tokens'])

    def test_explicit_cache_sum_mismatch_is_not_presented_as_consistent(self):
        value=normalized_token_usage(dict(prompt_tokens=10,prompt_cache_hit_tokens=6,prompt_cache_miss_tokens=5))
        self.assertIsNone(value['cached_prompt_tokens']);self.assertIsNone(value['uncached_prompt_tokens'])
        self.assertEqual(value['status'],'provider_inconsistent')
        self.assertNotIn('uncached_prompt_tokens',value['field_sources'])

    def test_total_and_reasoning_are_checked_without_double_counting(self):
        value=normalized_token_usage(dict(prompt_tokens=10,completion_tokens=5,total_tokens=18,
            completion_tokens_details=dict(reasoning_tokens=6)))
        self.assertIsNone(value['total_tokens']);self.assertIsNone(value['reasoning_tokens'])
        self.assertEqual(value['completion_tokens'],5)

    def test_summary_known_zero_is_complete_core_usage(self):
        value=token_usage_summary([attempt(dict(prompt_tokens=0,completion_tokens=0,total_tokens=0))])
        self.assertEqual(value['total_tokens'],0);self.assertEqual(value['completeness'],'complete')
        self.assertEqual(value['unknown_attempts'],0);self.assertIsNone(value['cached_prompt_tokens'])

    def test_summary_timeout_then_success_is_known_subtotal_not_full_bill(self):
        value=token_usage_summary([attempt(None),attempt(dict(prompt_tokens=10,completion_tokens=5,total_tokens=15))])
        self.assertEqual(value['total_tokens'],15);self.assertEqual(value['completeness'],'partial')
        self.assertEqual(value['unknown_attempts'],1);self.assertEqual(value['reported_attempts'],1)
        self.assertEqual(value['field_completeness']['total_tokens'],'partial')

    def test_exact_difference_summary_preserves_derived_source_and_retry_gap(self):
        value=token_usage_summary([attempt(None),attempt(dict(prompt_tokens=100,completion_tokens=20,total_tokens=120,
            prompt_tokens_details=dict(cached_tokens=64)))])
        self.assertEqual(value['uncached_prompt_tokens'],36)
        self.assertEqual(value['field_sources']['uncached_prompt_tokens'],['derived:prompt_tokens-cached_prompt_tokens'])
        self.assertEqual(value['source'],'known_provider_values_and_exact_cache_difference')
        self.assertEqual(value['completeness'],'partial')
        self.assertEqual(value['field_completeness']['uncached_prompt_tokens'],'partial')
        self.assertEqual(value['unknown_attempts'],1)

    def test_summary_all_unknown_is_none_not_zero(self):
        value=token_usage_summary([attempt(None),attempt({})])
        self.assertIsNone(value['total_tokens']);self.assertEqual(value['completeness'],'unavailable')
        self.assertEqual(value['unknown_attempts'],2)

class CallAccountingTests(unittest.TestCase):
    def setUp(self):self.llm=LLM(FakeStore(),'answer')
    def call(self):return self.llm.call([dict(role='user',content='private-test-prompt')],True)

    def test_retry_records_usage_per_attempt_and_partial_known_sum(self):
        usage=dict(prompt_tokens=100,completion_tokens=20,total_tokens=120,
            prompt_tokens_details=dict(cached_tokens=64),vendor_counter=7)
        with patch('llm_clients.urlopen',side_effect=[HTTPError('http://127.0.0.1',503,'temporary',None,None),Response(usage)]):value,error=self.call()
        self.assertIsNone(error);info=value['call_info'];rows=info['attempt_details']
        self.assertEqual(info['attempts'],2);self.assertEqual(rows[0]['token_usage']['status'],'usage_not_returned')
        self.assertIsNone(rows[0]['token_usage']['total_tokens']);self.assertIsNone(rows[0]['usage'])
        self.assertEqual(rows[1]['usage'],usage);self.assertEqual(rows[1]['token_usage']['cached_prompt_tokens'],64)
        self.assertEqual(info['token_usage_summary']['completeness'],'partial')
        self.assertEqual(info['token_usage_summary']['total_tokens'],120)
        self.assertEqual(info['token_usage_summary']['unknown_attempts'],1)
        serialized=json.dumps(info,ensure_ascii=False)
        self.assertNotIn('only-a-local-test-secret',serialized);self.assertNotIn('private-test-prompt',serialized)

    def test_usage_missing_on_success_and_timeout_are_unknown(self):
        with patch('llm_clients.urlopen',return_value=Response(...)):value,error=self.call()
        self.assertIsNone(error);self.assertEqual(value['call_info']['status'],'success')
        self.assertEqual(value['call_info']['token_usage_summary']['completeness'],'unavailable')
        with patch('llm_clients.urlopen',side_effect=TimeoutError()):value,error=self.call()
        self.assertIsNone(value);self.assertEqual(self.llm.last_call['token_usage_summary']['unknown_attempts'],1)

    def test_answer_gate_failure_still_retains_successful_provider_consumption(self):
        usage=dict(prompt_tokens=10,completion_tokens=5,total_tokens=15,prompt_tokens_details=dict(cached_tokens=0))
        with patch('llm_clients.urlopen',return_value=Response(usage,'{"sentences":[]}')):
            reply,meta=self.llm.answer('物流到哪里了','logistics',[dict(id='order',text='订单运输中。')],[],'兜底')
        self.assertEqual(reply,'兜底');self.assertEqual(meta['source'],'evidence_template')
        self.assertEqual(meta['llm_call']['status'],'success');self.assertEqual(meta['llm_call']['token_usage']['total_tokens'],15)
        self.assertEqual(meta['llm_call']['validation_details']['answer']['status'],'failed')

    def test_inconsistent_usage_does_not_fail_otherwise_valid_response(self):
        usage=dict(prompt_tokens=10,completion_tokens=5,total_tokens=17,prompt_cache_hit_tokens=20)
        with patch('llm_clients.urlopen',return_value=Response(usage)):value,error=self.call()
        self.assertIsNone(error);self.assertEqual(value['call_info']['status'],'success')
        self.assertEqual(value['call_info']['token_usage']['status'],'provider_inconsistent')
        self.assertIsNone(value['call_info']['token_usage']['total_tokens'])

    def test_invalid_response_structure_can_still_report_consumed_tokens(self):
        class BadResponse(io.BytesIO):
            status=200
            def __init__(self):super().__init__(b'{"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}}')
        with patch('llm_clients.urlopen',side_effect=[BadResponse(),BadResponse()]):value,error=self.call()
        self.assertIsNone(value);self.assertEqual(self.llm.last_call['token_usage_summary']['total_tokens'],15)
        self.assertEqual(self.llm.last_call['token_usage_summary']['completeness'],'complete')
        self.assertEqual(len(self.llm.last_call['attempt_details']),1)

if __name__=='__main__':unittest.main(verbosity=2)
