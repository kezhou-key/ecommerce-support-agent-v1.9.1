import json,sqlite3,tempfile,unittest
from pathlib import Path
from fixture_upgrade import upgrade_orders
from seed import fixtures
from store import Store

class UpgradeTests(unittest.TestCase):
    def setup_legacy(self,tmp):
        path=Path(tmp)/'demo.sqlite';store=Store(path)
        _,orders=fixtures()
        with store.connect() as db:
            for new in orders:
                old=dict(new);old.pop('fixture_version')
                old.update(product_name='同质化旧商品',quantity=1,unit_price_cents=20000,subtotal_cents=20000,
                    amount_due_cents=20000,promotion_cents=0,coupon_cents=0,freight_cents=0,
                    paid_cents=20000 if old['paid_at'] else 0)
                if old['refund']:old['refund']['amount_cents']=old['paid_cents']
                for p in old['parcels']:
                    if p['kind']=='purchase':p['quantity']=1
                db.execute('UPDATE orders SET body=? WHERE id=?',(json.dumps(old,ensure_ascii=False),old['id']))
        return path,store

    def test_updates_existing_db_keeps_identity_history_and_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path,store=self.setup_legacy(tmp);session=store.new_session('u_jack')
            store.message('u_jack',session['id'],'user','保留的历史消息')
            store.settings({'fast_llm_model':'keep-fast','answer_llm_model':'keep-answer'})
            before_ids=[o['id'] for o in store.orders('u_jack')]
            result=upgrade_orders(path);self.assertEqual(result['changed_orders'],72)
            self.assertEqual(before_ids,[o['id'] for o in store.orders('u_jack')])
            self.assertEqual(store.messages('u_jack',session['id'])[0]['content'],'保留的历史消息')
            self.assertEqual(store.get_settings()['fast_llm_model'],'keep-fast')
            self.assertEqual(store.get_settings()['answer_llm_model'],'keep-answer')
            for uid in ['u_jack','u_tom','u_mary']:
                for order in store.orders(uid):
                    self.assertEqual(order['subtotal_cents'],order['quantity']*order['unit_price_cents'])
                    if order['refund']:self.assertLessEqual(order['refund']['amount_cents'],order['paid_cents'])
                    if order['shipped_at']:self.assertEqual(sum(p['quantity'] for p in order['parcels'] if p['kind']=='purchase'),order['quantity'])
            self.assertEqual(upgrade_orders(path)['changed_orders'],0)

    def test_nonstandard_partial_refund_rolls_back_all_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path,store=self.setup_legacy(tmp);order=store.orders('u_jack')[2]
            order['refund']['amount_cents']=10000;store.save_order('u_jack',order)
            with store.connect() as db:before=db.execute('SELECT body FROM orders ORDER BY id').fetchall()
            before=[r[0] for r in before]
            with self.assertRaises(ValueError):upgrade_orders(path)
            with store.connect() as db:after=[r[0] for r in db.execute('SELECT body FROM orders ORDER BY id')]
            self.assertEqual(before,after)

    def test_pending_confirmation_invalidated_and_slot_label_updated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path,store=self.setup_legacy(tmp);order=store.orders('u_tom')[1];session=store.new_session('u_tom')
            session['state']['slots']=dict(order_id=order['id'],product_name=order['product_name'])
            session['state']['pending_action']=dict(id='ACOLD',order_id=order['id'])
            session['state']['rag_cache']={'old':'result'};store.update_session('u_tom',session)
            result=upgrade_orders(path);state=store.session('u_tom',session['id'])['state']
            self.assertEqual(result['cleared_pending_actions'],1)
            self.assertIsNone(state['pending_action']);self.assertEqual(state['rag_cache'],{})
            self.assertEqual(state['slots']['product_name'],'儿童防风连帽外套')

if __name__=='__main__':unittest.main()
