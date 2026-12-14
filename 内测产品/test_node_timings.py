import tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
from engine import Engine
from store import Store
from test_quality_review import PolicyServices
class TimedServices(PolicyServices):
    def predict(self,text):
        value=super().predict(text);value['latency_ms']=1.25;return value
class NodeTimingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(Path(self.temp.name)/'test.sqlite')
        self.user=next(u for u in self.store.users() if u['name']=='jack');self.services=TimedServices()
        self.engine=Engine(self.store,self.services)
        self.engine.answer_llm.call=Mock(return_value=(None,'controlled unavailable'))
        self.engine.answer_llm.last_call=dict(actual_called=False,status='skipped',role='answer')
    def tearDown(self):self.temp.cleanup()
    def test_business_nodes_record_durations_and_events_are_explicit(self):
        self.services.intent='logistics';order=self.store.orders(self.user['id'])[0]
        session=self.store.new_session(self.user['id'])
        result=self.engine.chat(self.user,session['id'],'查询物流'+order['id'])
        trace=result['message']['trace']
        for node in ['N0','N1','N2-Order','N3b','N4']:
            selected=[step for step in trace if step['node']==node]
            self.assertTrue(selected,node)
            self.assertTrue(all(step['timing_kind']=='measured' and step['latency_ms']>=0 for step in selected),node)
        events=[step for step in trace if step['timing_kind']=='diagnostic_event']
        self.assertTrue(events);self.assertTrue(all(step['latency_ms'] is None for step in events))
    def test_explicit_handoff_includes_real_handoff_work_time(self):
        session=self.store.new_session(self.user['id'])
        result=self.engine.chat(self.user,session['id'],'请给我转人工')
        step=next(row for row in result['message']['trace'] if row['node']=='N5')
        self.assertEqual(step['timing_kind'],'measured');self.assertGreaterEqual(step['latency_ms'],0)
    def test_diagnostic_event_does_not_fabricate_zero_and_real_zero_is_valid(self):
        state=dict(node_trace=[])
        self.engine.trace(state,'Task','state change')
        self.engine.trace(state,'N3a','measured retrieval',latency_ms=0)
        self.assertIsNone(state['node_trace'][0]['latency_ms'])
        self.assertEqual(state['node_trace'][0]['timing_kind'],'diagnostic_event')
        self.assertEqual(state['node_trace'][1]['latency_ms'],0)
        self.assertEqual(state['node_trace'][1]['timing_kind'],'measured')
if __name__=='__main__':unittest.main()
