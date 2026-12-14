"""One-time, transactionally upgrade existing demo order merchandise to catalog v2."""
import copy,json,sqlite3
from contextlib import closing
from seed import fixtures,CATALOGS

FIELDS=['product_name','shop_name','category','sku','icon','product_aliases','fixture_version',
        'quantity','unit_price_cents','subtotal_cents','promotion_cents','coupon_cents','freight_cents',
        'amount_due_cents','promotion_label','custom_made']


def upgrade_orders(db_path):
    _,fresh=fixtures();catalog={o['id']:o for o in fresh}
    specs={o['id']:CATALOGS[o['user_id']][int(o['id'][-3:])-1] for o in fresh}
    changed=[];cleared=0
    with closing(sqlite3.connect(db_path)) as db, db:
        for oid,uid,body in db.execute('SELECT id,user_id,body FROM orders').fetchall():
            old=json.loads(body)
            if old.get('fixture_version',1)>=2:continue
            if oid not in catalog or catalog[oid]['user_id']!=uid:
                raise ValueError('订单不属于本次模拟样本，停止迁移：'+oid)
            new=catalog[oid];order=copy.deepcopy(old)
            order.update({key:new[key] for key in FIELDS})
            order['paid_cents']=new['amount_due_cents'] if old['paid_cents'] else 0
            if order.get('refund'):
                amount=old['refund']['amount_cents']
                if amount==old['paid_cents']:
                    order['refund']['amount_cents']=order['paid_cents']
                elif amount==old['paid_cents']-old['freight_cents']:
                    order['refund']['amount_cents']=order['paid_cents']-order['freight_cents']
                else:
                    raise ValueError('已有非标准部分退款，需保留原业务事实，停止迁移：'+oid)
            if order.get('after_sale') and order['after_sale'].get('reason')=='商品功能异常':
                order['after_sale']['reason']=specs[oid]['after_sale_reason']
            purchase=[p for p in order['parcels'] if p['kind']=='purchase']
            returns=[p for p in order['parcels'] if p['kind']!='purchase']
            if purchase:
                # Retain existing split tracking and partial-delivery facts.
                count=2 if (specs[oid]['split'] or len(purchase)>1) and new['quantity']>1 else 1
                purchase=purchase[:count]
                if count==2 and len(purchase)==1:
                    second=copy.deepcopy(purchase[0]);second['id']+='B';second['tracking_number']+='B'
                    purchase.append(second)
                quantities=[new['quantity']] if count==1 else [new['quantity']-new['quantity']//2,new['quantity']//2]
                for index,parcel in enumerate(purchase):
                    parcel['quantity']=quantities[index]
                    parcel['kind_label']='购买包裹'+(str(index+1) if count>1 else '')
                for parcel in returns:parcel['quantity']=new['quantity']
                order['parcels']=purchase+returns
            db.execute('UPDATE orders SET body=? WHERE id=? AND user_id=?',
                       (json.dumps(order,ensure_ascii=False),oid,uid));changed.append(oid)
        # Historical messages and memories stay intact; active order labels follow the new catalog.
        for sid,body in db.execute('SELECT id,state FROM sessions').fetchall():
            state=json.loads(body);oid=state.get('slots',{}).get('order_id')
            if oid in changed:state['slots']['product_name']=catalog[oid]['product_name']
            if changed:
                state['rag_cache']={}
                if (state.get('pending_action') or {}).get('order_id') in changed:
                    state['pending_action']=None;cleared+=1
                db.execute('UPDATE sessions SET state=? WHERE id=?',(json.dumps(state,ensure_ascii=False),sid))
        db.execute('INSERT OR REPLACE INTO settings(key,body) VALUES(?,?)',('fixture_catalog_version','2'))
    return dict(changed_orders=len(changed),cleared_pending_actions=cleared,fixture_catalog_version=2)
