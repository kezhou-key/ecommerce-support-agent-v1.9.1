import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from credentials import CredentialStore,CredentialError,protect
from llm_clients import LLM
from store import Store

FAST='mock-workbench-test-fast-private'
ANSWER='mock-workbench-test-answer-private'

class CredentialTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'lab.sqlite')
    def tearDown(self):self.tmp.cleanup()
    def test_01_dpapi_roundtrip_and_role_binding(self):
        encrypted=protect(FAST.encode(),'fast')
        self.assertNotIn(FAST.encode(),encrypted)
        self.assertEqual(protect(encrypted,'fast',True),FAST.encode())
        with self.assertRaises(CredentialError):protect(encrypted,'answer',True)
    def test_02_independent_save_replace_and_blank_retains(self):
        self.store.settings({'api_keys':{'fast':FAST,'answer':ANSWER}})
        self.store.settings({'api_keys':{'fast':'new-fast-test-secret','answer':''}})
        self.assertEqual(self.store.credentials.read('fast'),'new-fast-test-secret')
        self.assertEqual(self.store.credentials.read('answer'),ANSWER)
        self.store.settings({'fast_llm_model':'keep'});self.assertEqual(self.store.credentials.read('answer'),ANSWER)
    def test_03_plaintext_absent_from_database_ciphertext_and_public_metadata(self):
        self.store.settings({'api_keys':{'fast':FAST,'answer':ANSWER}})
        public=json.dumps([self.store.get_settings(),LLM(self.store,'fast').status(),LLM(self.store,'answer').status()])
        with self.store.connect() as db:stored='\n'.join(db.iterdump())
        encrypted=self.store.credentials.path.read_text()
        for secret in [FAST,ANSWER]:
            self.assertNotIn(secret,public);self.assertNotIn(secret,stored);self.assertNotIn(secret,encrypted)
        self.assertFalse(any(p.suffix=='.tmp' for p in self.store.credentials.path.parent.iterdir()))
    def test_04_local_role_key_precedes_environment_without_crossing_roles(self):
        with patch.dict(os.environ,{'CS_AGENT_FAST_API_KEY':'env-fast','CS_AGENT_ANSWER_API_KEY':'env-answer'}):
            self.store.settings({'api_keys':{'fast':FAST}})
            self.assertEqual(LLM(self.store,'fast').key(),(FAST,'workbench'))
            self.assertEqual(LLM(self.store,'answer').key(),('env-answer','environment'))
    def test_05_restart_reads_encrypted_key(self):
        self.store.settings({'api_keys':{'answer':ANSWER}})
        reopened=Store(self.store.path)
        self.assertEqual(LLM(reopened,'answer').key(),(ANSWER,'workbench'))
    def test_06_invalid_configuration_does_not_replace_existing_key(self):
        self.store.settings({'api_keys':{'fast':FAST}});before=self.store.credentials.snapshot()
        for update in [{'fast_llm_timeout':0,'api_keys':{'fast':'replacement-test-key'}},
                       {'api_keys':{'unknown':'replacement-test-key'}},
                       {'api_keys':{'answer':123}}, {'api_keys':{'answer':'bad key with spaces'}}]:
            with self.assertRaises(ValueError):self.store.settings(update)
        self.assertEqual(self.store.credentials.snapshot(),before)
    def test_07_atomic_file_failure_rolls_back_model_setting(self):
        self.store.settings({'fast_llm_model':'before'})
        with patch.object(self.store.credentials,'restore',side_effect=OSError('test failure')):
            with self.assertRaises(OSError):self.store.settings({'fast_llm_model':'after','api_keys':{'fast':FAST}})
        self.assertEqual(self.store.get_settings()['fast_llm_model'],'before')
        self.assertIsNone(self.store.credentials.snapshot())
    def test_08_corruption_reports_safe_state_without_environment_fallback(self):
        self.store.credentials.restore(b'{broken')
        with patch.dict(os.environ,{'CS_AGENT_FAST_API_KEY':'environment-test-key'}):
            status=LLM(self.store,'fast').status()
        self.assertEqual(status['key_source'],'error');self.assertFalse(status['key_present'])
        self.assertTrue(status['key_error'])
    def test_09_authorization_uses_each_workbench_key(self):
        from test_llm_roles import Provider
        from http.server import ThreadingHTTPServer
        import threading
        server=ThreadingHTTPServer(('127.0.0.1',0),Provider);server.received=[];server.fail=False
        server.content=dict(intent='logistics',rewritten_query='查询物流',emotion='中性',slots={})
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            values={'api_keys':{'fast':FAST,'answer':ANSWER}}
            for role in ['fast','answer']:values.update({role+'_llm_base_url':f'http://127.0.0.1:{server.server_port}/v1',role+'_llm_model':'local-test'})
            self.store.settings(values)
            for role,secret in [('fast',FAST),('answer',ANSWER)]:
                result,error=LLM(self.store,role).call([{'role':'user','content':'模拟测试'}],True)
                self.assertIsNone(error);self.assertEqual(server.received[-1]['authorization'],'Bearer '+secret)
        finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()
