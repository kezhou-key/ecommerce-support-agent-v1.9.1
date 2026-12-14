"""Existing conversations keep their task and timestamps during schema upgrade."""
import copy, json, tempfile, unittest
from pathlib import Path
from store import Store, dumps


class DialogueMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'migration.sqlite')
        self.uid = self.store.users()[0]['id']
        self.session = self.store.new_session(self.uid)

    def tearDown(self):
        self.temp.cleanup()

    def legacy(self, query, pending=None, status='ongoing'):
        state = copy.deepcopy(self.session['state'])
        for key in ['dialogue_state_version', 'active_task', 'task_history']:
            state.pop(key, None)
        state.update(current_intent='return_consult', awaiting_order=True,
                     history=[{'role': 'user', 'content': query},
                              {'role': 'assistant', 'content': '请提供订单号'},
                              {'role': 'user', 'content': '这笔'}],
                     pending_action=pending)
        with self.store.connect() as db:
            db.execute('UPDATE sessions SET state=?,status=? WHERE id=?',
                       (dumps(state), status, self.session['id']))

    def test_original_question_and_last_input_survive_migration(self):
        self.legacy('退货要什么条件')
        current = self.store.session(self.uid, self.session['id'])
        self.assertEqual(current['state']['active_task']['original_query'], '退货要什么条件')
        self.assertEqual(current['state']['active_task']['phase'], 'awaiting_order')
        self.assertEqual(current['last_input'], self.session['last_input'])
        repeated = self.store.session(self.uid, self.session['id'])
        self.assertEqual(repeated['state'], current['state'])

    def test_reported_quality_is_recovered_before_slot_only_reply(self):
        self.legacy('收到的商品质量有问题')
        current = self.store.session(self.uid, self.session['id'])
        self.assertEqual(current['state']['active_task']['quality_context']['kind'], 'reported')

    def test_legacy_unbound_confirmation_is_invalidated(self):
        self.legacy('我要退货', {'id': 'AC_LEGACY', 'kind': 'return', 'order_id': 'legacy'})
        current = self.store.session(self.uid, self.session['id'])
        self.assertIsNone(current['state']['pending_action'])

    def test_migration_preserves_status_messages_and_orders(self):
        order_before = self.store.orders(self.uid)
        message = self.store.message(self.uid, self.session['id'], 'user', '退货要什么条件')
        self.legacy('退货要什么条件', status='closed')
        current = self.store.session(self.uid, self.session['id'])
        self.assertEqual(current['status'], 'closed')
        self.assertEqual(self.store.messages(self.uid, self.session['id']), [message])
        self.assertEqual(self.store.orders(self.uid), order_before)


if __name__ == '__main__':
    unittest.main()
