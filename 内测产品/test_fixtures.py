import tempfile,unittest
from collections import Counter
from datetime import datetime
from pathlib import Path
from seed import fixtures,CLOCK
from store import Store

class FixtureTests(unittest.TestCase):
    def test_distinct_customer_catalogs_and_quantities(self):
        users,orders=fixtures();names={};quantities={}
        for user in users:
            owned=[o for o in orders if o['user_id']==user['id']]
            names[user['id']]={o['product_name'] for o in owned}
            quantities[user['id']]=Counter(o['quantity'] for o in owned)
            self.assertGreaterEqual(len(names[user['id']]),22)
            self.assertGreaterEqual(len(quantities[user['id']]),4)
            self.assertTrue(any(o['quantity']>=3 for o in owned))
        self.assertEqual(len(set.union(*names.values())),72)
        self.assertEqual(len({tuple(sorted(v.items())) for v in quantities.values()}),3)
        tom=[o for o in orders if o['user_id']=='u_tom']
        self.assertGreater(sum(o['quantity'] for o in tom),sum(o['quantity'] for o in orders if o['user_id']=='u_jack'))

    def test_tiered_promotion_and_split_package_units(self):
        _,orders=fixtures()
        for o in orders:
            if o['promotion_cents']:
                self.assertEqual(o['promotion_cents'],o['subtotal_cents']//30000*5000)
                self.assertFalse(o['custom_made'])
        wipes=next(o for o in orders if o['product_name']=='婴儿手口湿巾')
        self.assertEqual(wipes['quantity'],6)
        self.assertEqual([p['quantity'] for p in wipes['parcels']],[3,3])
        self.assertIn('80抽 / 包',wipes['sku'])

    def test_catalog_short_names_and_specificity(self):
        from engine import Engine
        with tempfile.TemporaryDirectory() as tmp:
            engine=Engine(Store(Path(tmp)/'test.sqlite'),None)
            state=dict(slots={},candidate_order_ids=[])
            order,candidates,_=engine.resolve_order('u_tom','查一下我的洗衣液',state)
            self.assertEqual(order['product_name'],'家庭装低泡洗衣液')
            order,candidates,_=engine.resolve_order('u_mary','化妆棉到了没',state)
            self.assertEqual(order['product_name'],'天然纯棉化妆棉')
            order,candidates,_=engine.resolve_order('u_jack','查一下咖啡滤纸的物流',state)
            self.assertEqual(order['product_name'],'锥形咖啡滤纸')
            order,candidates,_=engine.resolve_order('u_jack','耳机的快递',state)
            self.assertIsNone(order);self.assertEqual(len(candidates),2)
    def test_financial_and_fulfilment_consistency(self):
        users,orders=fixtures();self.assertEqual(Counter(o['user_id'] for o in orders),{u['id']:24 for u in users})
        self.assertEqual(len({o['id'] for o in orders}),72)
        for order in orders:
            self.assertEqual(order['subtotal_cents'],order['unit_price_cents']*order['quantity'])
            self.assertEqual(order['amount_due_cents'],order['subtotal_cents']-order['promotion_cents']-order['coupon_cents']+order['freight_cents'])
            self.assertEqual(order['paid_cents'],0 if order['paid_at'] is None else order['amount_due_cents'])
            for key in ['created_at','paid_at','shipped_at','signed_at']:
                if order.get(key):self.assertLessEqual(datetime.fromisoformat(order[key]),CLOCK,(order['id'],key))
            if order['shipped_at']:self.assertLess(datetime.fromisoformat(order['paid_at']),datetime.fromisoformat(order['shipped_at']))
            if order['signed_at']:self.assertLess(datetime.fromisoformat(order['shipped_at']),datetime.fromisoformat(order['signed_at']))
            for parcel in order['parcels']:
                times=[datetime.fromisoformat(e['time']) for e in parcel['events']]
                self.assertEqual(times,sorted(times));self.assertTrue(all(t<=CLOCK for t in times))
                if parcel['status']=='已签收':self.assertLessEqual(datetime.fromisoformat(parcel['estimated_delivery_at']),CLOCK)
            if order['parcels']:self.assertEqual(sum(p.get('quantity',0) for p in order['parcels'] if p['kind']=='purchase'),order['quantity'])
            if order['refund']:self.assertLessEqual(order['refund']['amount_cents'],order['paid_cents'])
    def test_ownership_and_session_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'test.sqlite');token,jack=store.login('jack');self.assertEqual(store.authenticate(token)['id'],jack['id'])
            tom=next(u for u in store.users() if u['name']=='tom');foreign=store.orders(tom['id'])[0]
            with self.assertRaises(LookupError):store.order(jack['id'],foreign['id'])
            session=store.new_session(jack['id']);store.message(jack['id'],session['id'],'user','测试消息')
            self.assertEqual(len(store.messages(jack['id'],session['id'])),1)
            with self.assertRaises(LookupError):store.session(tom['id'],session['id'])

if __name__=='__main__':unittest.main()
