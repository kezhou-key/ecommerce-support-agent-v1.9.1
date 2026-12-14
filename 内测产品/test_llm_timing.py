"""Phase timing checks using only controlled loopback HTTP providers."""
import copy,json,os,threading,time,unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
from llm_clients import LLM,TIMING_PHASES
from llm_config import defaults

SECRET='timing-only-fake-secret-never-real'

class FakeCredentials:
    def read(self,role):return SECRET

class FakeStore:
    credentials=FakeCredentials()
    def __init__(self,port,role='answer',timeout=.04):
        self.settings=defaults()
        self.settings.update({role+'_llm_base_url':f'http://127.0.0.1:{port}/v1',role+'_llm_model':'local-timing-provider',
            role+'_llm_timeout':timeout})
    def get_settings(self):return copy.deepcopy(self.settings)

class TimingProvider(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        with self.server.scenario_lock:
            mode=self.server.modes.pop(0) if self.server.modes else 'normal'
            self.server.requests.append(request)
        if self.server.router:
            content=dict(intent='logistics',rewritten_query='查询物流',emotion='中性',slots={})
        else:content=dict(sentences=[dict(text='订单运输中。',evidence_ids=['order'])])
        raw=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(content,ensure_ascii=False)))],
            model=request['model'],usage=dict(total_tokens=10))).encode()
        if mode=='bad_json':raw=b'not-json'
        elif mode=='bad_response_shape':raw=b'{}'
        elif mode=='bad_answer':
            raw=json.dumps(dict(choices=[dict(message=dict(content='{"sentences":[]}'))])).encode()
        elif mode=='bad_router':
            raw=json.dumps(dict(choices=[dict(message=dict(content='{"intent":"invented"}'))])).encode()
        try:
            if mode in ['headers_delay','headers_timeout']:time.sleep(.12)
            if mode=='slow_stages':time.sleep(.6)
            self.send_response({'http_error':503,'unauthorized':401,'rate_limit':429}.get(mode,200))
            if mode=='rate_limit':self.send_header('Retry-After','60')
            self.send_header('Content-Length',str(len(raw)+(10 if mode=='truncated_body' else 0)))
            self.end_headers();self.wfile.flush()
            if mode in ['first_body_delay','first_body_timeout']:time.sleep(.12)
            if mode=='slow_stages':time.sleep(.6)
            if mode in ['body_delay','body_timeout','body_slow_timeout']:
                self.wfile.write(raw[:1]);self.wfile.flush();self.server.first_byte_sent.set()
                time.sleep(2.0 if mode=='body_slow_timeout' else .12);self.wfile.write(raw[1:])
            else:self.wfile.write(raw)
            self.wfile.flush()
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass

class TimingTests(unittest.TestCase):
    def setUp(self):
        self.server=ThreadingHTTPServer(('127.0.0.1',0),TimingProvider)
        self.server.modes=[];self.server.requests=[];self.server.router=False;self.server.scenario_lock=threading.Lock()
        self.server.first_byte_sent=threading.Event()
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.store=FakeStore(self.server.server_port,timeout=.5);self.llm=LLM(self.store,'answer')
    def tearDown(self):self.server.shutdown();self.server.server_close()
    def call(self):return self.llm.call([dict(role='user',content='irrelevant test input')],True)
    def answer(self):return self.llm.answer('订单到哪了','logistics',[dict(id='order',text='订单运输中。')],[],'规则兜底')
    def modes(self,*modes):self.server.modes=list(modes)
    def set_timeout(self,value):self.store.settings['answer_llm_timeout']=value
    def assert_attempt_shape(self,row):
        self.assertEqual(set(row['phase_timings_ms']),set(TIMING_PHASES))
        self.assertGreaterEqual(row['elapsed_ms'],0)
        for value in row['phase_timings_ms'].values():
            if value is not None:self.assertGreaterEqual(value,0)
        self.assertIsInstance(row['response_body_bytes'],int)
    def test_success_records_each_phase_without_request_or_secret(self):
        value,error=self.call();self.assertIsNone(error);info=value['call_info']
        self.assertEqual(info['timing_schema_version'],1);self.assertEqual(info['attempts'],1)
        row=info['attempt_details'][0];self.assert_attempt_shape(row)
        self.assertTrue(all(v is not None for v in row['phase_timings_ms'].values()))
        self.assertEqual(row['status'],'success');self.assertEqual(row['http_status'],200)
        self.assertIsNone(row['error_phase']);self.assertGreater(row['response_body_bytes'],0)
        self.assertGreaterEqual(row['request_to_first_body_byte_ms'],row['phase_timings_ms']['request_to_headers'])
        text=json.dumps(info,ensure_ascii=False)
        self.assertNotIn(SECRET,text);self.assertNotIn('irrelevant test input',text);self.assertNotIn('订单运输中。',text)
        self.assertNotIn('首token耗时',row)
    def test_header_delay_is_observed_without_claiming_inference_latency(self):
        self.set_timeout(.5);self.modes('headers_delay');value,_=self.call()
        row=value['call_info']['attempt_details'][0]
        self.assertGreaterEqual(row['phase_timings_ms']['request_to_headers'],90)
        self.assertIn('不能单独解释为模型推理',value['call_info']['timing_semantics']['request_to_headers'])
    def test_header_timeout_records_failed_wait_and_does_not_invent_body_timings(self):
        self.set_timeout(.04)
        self.modes('headers_timeout','headers_timeout');value,error=self.call()
        self.assertIsNone(value);self.assertIn('TimeoutError',error)
        self.assertEqual(self.llm.last_call['attempts'],1)
        self.assertIn(self.llm.last_call['retry_stop_reason'],['logical_budget_exhausted','timeout_not_retried'])
        for row in self.llm.last_call['attempt_details']:
            self.assert_attempt_shape(row);self.assertEqual(row['error_phase'],'request_to_headers')
            self.assertEqual(row['error_type'],'TimeoutError');self.assertGreaterEqual(row['error_phase_elapsed_ms'],20)
            self.assertIsNone(row['phase_timings_ms']['headers_to_first_body_byte']);self.assertEqual(row['response_body_bytes'],0)
    def test_first_body_delay_is_observed_after_headers(self):
        self.set_timeout(.5);self.modes('first_body_delay');value,_=self.call()
        row=value['call_info']['attempt_details'][0]
        self.assertGreaterEqual(row['phase_timings_ms']['headers_to_first_body_byte'],90)
        self.assertGreaterEqual(row['request_to_first_body_byte_ms'],90)
    def test_first_body_timeout_records_http_status_and_failure_phase(self):
        self.set_timeout(.04)
        self.modes('first_body_timeout','first_body_timeout');value,error=self.call()
        self.assertIsNone(value)
        for row in self.llm.last_call['attempt_details']:
            self.assertEqual(row['http_status'],200);self.assertEqual(row['error_phase'],'headers_to_first_body_byte')
            self.assertEqual(row['response_body_bytes'],0);self.assertIsNone(row['request_to_first_body_byte_ms'])
            self.assertIsNone(row['phase_timings_ms']['body_read'])
    def test_remainder_body_delay_is_distinct_from_header_and_first_byte_wait(self):
        self.set_timeout(.5);self.modes('body_delay');value,_=self.call();row=value['call_info']['attempt_details'][0]
        self.assertGreaterEqual(row['phase_timings_ms']['body_read'],90)
        self.assertLess(row['phase_timings_ms']['headers_to_first_body_byte'],80)
    def test_remainder_body_timeout_retains_first_byte_and_failed_read_wait(self):
        self.set_timeout(1.0)
        self.modes('body_slow_timeout');value,error=self.call();self.assertIsNone(value)
        self.assertTrue(self.server.first_byte_sent.is_set())
        for row in self.llm.last_call['attempt_details']:
            self.assertEqual(row['error_phase'],'body_read');self.assertEqual(row['response_body_bytes'],1)
            self.assertEqual(row['http_status'],200)
            self.assertGreaterEqual(row['error_phase_elapsed_ms'],20);self.assertIsNotNone(row['request_to_first_body_byte_ms'])
            self.assertIsNone(row['phase_timings_ms']['json_parse'])
    def test_truncated_body_records_partial_byte_count_without_content(self):
        self.modes('truncated_body','truncated_body');value,error=self.call();self.assertIsNone(value)
        for row in self.llm.last_call['attempt_details']:
            self.assertEqual(row['error_phase'],'body_read');self.assertEqual(row['error_type'],'IncompleteRead')
            self.assertGreater(row['response_body_bytes'],1)
    def test_malformed_outer_json_is_parse_failure_not_network_timeout(self):
        self.modes('bad_json','bad_json');self.assertIsNone(self.call()[0])
        for row in self.llm.last_call['attempt_details']:
            self.assertEqual(row['error_phase'],'json_parse');self.assertEqual(row['error_type'],'JSONDecodeError')
            self.assertIsNone(row['phase_timings_ms']['response_validation'])
    def test_valid_json_wrong_provider_shape_is_response_validation_failure(self):
        self.modes('bad_response_shape','bad_response_shape');self.assertIsNone(self.call()[0])
        self.assertEqual(self.llm.last_call['attempt_details'][-1]['error_phase'],'response_validation')
    def test_transient_retry_then_success_preserves_first_failed_attempt(self):
        self.set_timeout(.5);self.modes('http_error','normal');value,error=self.call();self.assertIsNone(error)
        rows=value['call_info']['attempt_details'];self.assertEqual([r['status'] for r in rows],['failed','success'])
        self.assertEqual(rows[0]['error_phase'],'request_to_headers');self.assertIsNone(rows[1]['error_phase'])
        self.assertEqual(self.llm.stats,dict(http_attempts=2,api_successes=1,api_failures=0))
        self.assertGreater(value['call_info']['latency_ms'],rows[1]['elapsed_ms'])
        self.assertTrue(rows[0]['retry_scheduled']);self.assertLess(rows[1]['socket_timeout_seconds'],rows[0]['socket_timeout_seconds'])
    def test_http_error_records_numeric_status_without_provider_body(self):
        self.modes('http_error','http_error');self.assertIsNone(self.call()[0])
        for row in self.llm.last_call['attempt_details']:
            self.assertEqual(row['http_status'],503);self.assertEqual(row['error_type'],'HTTPError')
            self.assertEqual(row['error_phase'],'request_to_headers')
    def test_disabled_role_records_preflight_without_any_http_attempt(self):
        self.store.settings['answer_llm_enabled']=False;self.assertIsNone(self.call()[0])
        self.assertEqual(self.llm.last_call['status'],'skipped');self.assertFalse(self.llm.last_call['actual_called'])
        self.assertEqual(self.llm.last_call['attempt_details'],[]);self.assertEqual(self.server.requests,[])
        self.assertIsNotNone(self.llm.last_call['preflight_ms'])
    def test_answer_schema_and_evidence_gate_timing_is_copied_to_meta(self):
        reply,meta=self.answer();self.assertEqual(meta['source'],'llm')
        self.assertEqual(meta['llm_call']['validation_details']['answer']['status'],'passed')
        self.assertGreaterEqual(meta['llm_call']['answer_validation_ms'],0)
        self.assertGreaterEqual(meta['llm_call']['call_and_validation_ms'],meta['llm_call']['latency_ms'])
        meta['llm_call']['attempt_details'][0]['status']='mutated-copy'
        self.assertEqual(self.llm.last_call['attempt_details'][0]['status'],'success')
    def test_answer_gate_rejection_preserves_api_success_and_validation_failure(self):
        self.modes('bad_answer');reply,meta=self.answer()
        self.assertEqual(reply,'规则兜底');self.assertEqual(meta['source'],'evidence_template')
        self.assertEqual(meta['llm_call']['status'],'success')
        self.assertEqual(meta['llm_call']['validation_details']['answer']['status'],'failed')
    def test_unavailable_answer_does_not_pretend_to_validate_output(self):
        self.store.settings['answer_llm_enabled']=False;reply,meta=self.answer()
        self.assertEqual(meta['llm_call']['validation_details']['answer'],dict(elapsed_ms=0,status='skipped',error_type=None))
    def test_fast_contextual_validation_keeps_fast_timeout_and_role(self):
        store=FakeStore(self.server.server_port,'fast',.5);self.server.router=True;llm=LLM(store,'fast')
        value,error=llm.contextual_intent('物流在哪里',[]);self.assertIsNone(error)
        self.assertEqual(value['_llm']['role'],'fast');self.assertEqual(value['_llm']['timeout_seconds'],.5)
        self.assertEqual(value['_llm']['validation_details']['contextual']['status'],'passed')
    def test_fast_contextual_failure_records_schema_validation_stage(self):
        store=FakeStore(self.server.server_port,'fast',.5);self.server.router=True;llm=LLM(store,'fast');self.modes('bad_router')
        self.assertIsNone(llm.contextual_intent('物流在哪里',[])[0])
        self.assertEqual(llm.last_call['status'],'success');self.assertEqual(llm.last_call['validation_details']['contextual']['status'],'failed')
    def test_only_answer_default_timeout_changes(self):
        values=defaults();self.assertEqual(values['answer_llm_timeout'],10);self.assertEqual(values['fast_llm_timeout'],3)
        self.assertEqual(values['fast_llm_max_tokens'],512);self.assertEqual(values['answer_llm_max_tokens'],800)

    def test_answer_shared_budget_narrows_later_response_stages(self):
        self.call()  # Warm the Windows loopback opener before a reduced phase budget.
        self.set_timeout(.9);self.modes('slow_stages')
        value,error=self.call();self.assertIsNone(value);self.assertIn('TimeoutError',error)
        self.assertEqual(self.llm.last_call['attempts'],1)
        row=self.llm.last_call['attempt_details'][0]
        self.assertEqual(row['error_phase'],'headers_to_first_body_byte')
        self.assertTrue(row['read_socket_timeout_updated']);self.assertTrue(self.llm.last_call['budget_exhausted'])
        self.assertLess(self.llm.last_call['latency_ms'],1900)

    def test_answer_non_transient_http_error_is_not_retried(self):
        self.modes('unauthorized');self.assertIsNone(self.call()[0])
        self.assertEqual(self.llm.last_call['attempts'],1);self.assertEqual(self.llm.last_call['retry_stop_reason'],'non_transient_error')
        self.assertEqual(self.llm.last_call['attempt_details'][0]['http_status'],401)

    def test_retry_after_longer_than_shared_budget_is_not_ignored(self):
        self.modes('rate_limit');self.assertIsNone(self.call()[0])
        self.assertEqual(self.llm.last_call['attempts'],1)
        self.assertEqual(self.llm.last_call['retry_stop_reason'],'insufficient_retry_budget')

    def test_fast_timeout_still_retries_with_unchanged_per_attempt_timeout(self):
        store=FakeStore(self.server.server_port,'fast',.04);self.server.router=True;llm=LLM(store,'fast')
        self.modes('headers_timeout','headers_timeout');self.assertIsNone(llm.contextual_intent('物流在哪',[])[0])
        self.assertEqual(llm.last_call['attempts'],2)
        self.assertEqual(llm.last_call['timeout_scope'],'per_attempt_socket_timeout')
        self.assertIsNone(llm.last_call['logical_budget_seconds'])
        self.assertTrue(all(row['socket_timeout_seconds']==.04 for row in llm.last_call['attempt_details']))

if __name__=='__main__':unittest.main(verbosity=2)
