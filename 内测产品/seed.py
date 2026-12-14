"""Deterministic, internally consistent e-commerce fixtures. All identities are fictional."""
from datetime import datetime,timedelta,timezone
import copy

TZ=timezone(timedelta(hours=8))
CLOCK=datetime(2026,11,18,15,30,tzinfo=TZ)
USERS=[dict(id='u_jack',name='jack',display_name='Jack',avatar='J',city='上海',phone='138****2601',
    address='上海市 浦东新区 科苑路 88号 测试收货点',tier='金卡会员'),
    dict(id='u_tom',name='tom',display_name='Tom',avatar='T',city='杭州',phone='139****7316',
    address='浙江省 杭州市 余杭区 文一西路 168号 测试收货点',tier='银卡会员'),
    dict(id='u_mary',name='mary',display_name='Mary',avatar='M',city='成都',phone='137****0928',
    address='四川省 成都市 高新区 天府三街 66号 测试收货点',tier='金卡会员')]
# Each row is a purchasable SKU; quantity counts selling units, not inner packs.
def product(name,shop,cents,category,sku,icon='box',qty=1,aliases=(),custom=False,split=False,reason='商品存在质量问题'):
    return dict(product_name=name,shop_name=shop,unit_price_cents=cents,category=category,sku=sku,
        icon=icon,quantity=qty,product_aliases=list(aliases),custom_made=custom,split=split,after_sale_reason=reason)

CUSTOMER_PROFILES={
 'u_jack':'数码设备、通勤与户外运动；耐用品以单件为主，耗材和运动配件适量补购',
 'u_tom':'家庭日用、儿童用品与下厨；清洁和纸品按家庭用量囤货，部分餐具多件购买',
 'u_mary':'个护、居家收纳、轻运动与烘焙；小件耗材多份，电器与首饰单件购买'}

CATALOGS={
 'u_jack':[
  product('无线降噪耳机','曜声音频旗舰店',45900,'数码配件','云雾白 / 标准版','headphones',aliases=('耳机','无线耳机','降噪耳机')),
  product('轻量羽绒服','山野服饰旗舰店',69900,'服饰','岩灰 / L','jacket',aliases=('羽绒服',)),
  product('手冲咖啡壶','器物生活家居店',18900,'家居','600ml / 磨砂黑','kettle',aliases=('咖啡壶','手冲壶'),reason='壶嘴接缝渗水'),
  product('便携充电宝','弧光数码专营店',12900,'数码配件','10000mAh / 米白','battery',aliases=('充电宝',)),
  product('个人尺寸定制窗帘','素居软装定制店',86000,'定制商品','宽2.8米×高2.6米 / 亚麻灰','curtain',aliases=('窗帘','定制窗帘'),custom=True),
  product('跑步运动鞋','动线运动旗舰店',36900,'服饰','雾蓝 / 42','shoe',aliases=('运动鞋','跑鞋')),
  product('恒温电热水壶','器物生活家居店',22900,'家电','1.5L / 奶油白','kettle',aliases=('水壶','电热水壶'),reason='加热后无法自动断电'),
  product('纯棉床品四件套','素居家纺旗舰店',32900,'家居','1.8米床 / 奶油杏','bed',aliases=('床品','四件套'),reason='被套拉链开裂'),
  product('精装笔记本套装','纸间文具店',8900,'文具','A5 / 两本装','book',aliases=('笔记本','文具')),
  product('玻璃保鲜盒','器物生活家居店',6900,'家居','三件套 / 透明',qty=2,aliases=('保鲜盒',),split=True),
  product('现磨挂耳咖啡','慢岛咖啡旗舰店',9900,'食品','中度烘焙 / 20包','coffee',qty=2,aliases=('挂耳咖啡','咖啡')),
  product('台式护眼灯','弧光数码专营店',25900,'家电','星雾银 / 触控款','lamp',aliases=('护眼灯','台灯')),
  product('开放式运动耳机','曜声音频旗舰店',32900,'数码配件','石墨黑 / 防水运动款','headphones',aliases=('耳机','运动耳机')),
  product('便携固态硬盘','弧光数码专营店',53900,'数码配件','1TB / USB 3.2',aliases=('硬盘','固态硬盘')),
  product('显示器悬臂支架','锐点办公专营店',21900,'数码配件','单屏 / 17至32英寸',aliases=('支架','显示器支架')),
  product('男士速干运动T恤','动线运动旗舰店',7900,'服饰','深蓝 / L','jacket',qty=2,aliases=('T恤','速干衣')),
  product('力量训练弹力带','动线运动旗舰店',2900,'运动户外','中等阻力 / 单条',qty=3,aliases=('弹力带',)),
  product('静音无线鼠标','锐点办公专营店',9900,'数码配件','深空灰 / 双模',aliases=('鼠标',),reason='滚轮失灵'),
  product('Type-C快充数据线','弧光数码专营店',3900,'数码配件','1.5米 / 100W','battery',qty=3,aliases=('数据线','充电线')),
  product('户外徒步羊毛袜','山野服饰旗舰店',4900,'服饰','深灰 / 41至44码 / 单双','shoe',qty=2,aliases=('袜子','羊毛袜')),
  product('即食原味燕麦片','谷物研究所食品店',3290,'食品','500g / 袋','coffee',qty=4,aliases=('燕麦','燕麦片')),
  product('电解质运动饮料','轻补给饮品店',5900,'食品','500ml×12瓶 / 箱','coffee',qty=2,aliases=('饮料','电解质水')),
  product('锥形咖啡滤纸','慢岛咖啡旗舰店',2500,'家居','V60 02 / 100张 / 包',qty=3,aliases=('滤纸','咖啡滤纸')),
  product('人体工学办公椅','锐点办公专营店',89900,'家具','黑色网布 / 带头枕',aliases=('椅子','办公椅'))],
 'u_tom':[
  product('家用空气净化器','净居家电旗舰店',129900,'家电','适用45平方米 / 白色',aliases=('净化器','空气净化器')),
  product('儿童防风连帽外套','小树童装旗舰店',23900,'服饰','湖蓝 / 130cm','jacket',aliases=('外套','儿童外套')),
  product('声波电动牙刷','清齿个护旗舰店',19900,'个护','晨雾蓝 / 标准套装',aliases=('电动牙刷','牙刷'),reason='充电后无法开机'),
  product('婴儿手口湿巾','棉芽母婴旗舰店',1290,'日用','80抽 / 包',qty=6,aliases=('湿巾',),split=True),
  product('儿童姓名定制书包','小树定制工坊',12900,'定制商品','姓名刺绣 / 藏青 / 小学款','book',aliases=('书包','定制书包'),custom=True),
  product('儿童轻便运动鞋','小树童鞋旗舰店',16900,'服饰','藏蓝 / 32','shoe',aliases=('运动鞋','童鞋')),
  product('不锈钢炒锅','灶物厨具旗舰店',26900,'厨具','32cm / 无涂层','kettle',aliases=('炒锅','锅'),reason='锅底受热后明显变形'),
  product('全棉四季被','素居家纺旗舰店',29900,'家居','200×230cm / 米白','bed',aliases=('被子','四季被'),reason='边缘开线'),
  product('亲子逻辑桌游','童趣益智专营店',12800,'玩具','6岁以上 / 家庭版','book',aliases=('桌游',)),
  product('食品密封保鲜袋','洁简家居专营店',1590,'日用','中号 / 50只 / 盒',qty=4,aliases=('保鲜袋','密封袋'),split=True),
  product('原生木浆抽纸','洁简家居专营店',3990,'日用','100抽×24包 / 箱',qty=3,aliases=('抽纸','纸巾')),
  product('自动集尘扫地机器人','净居家电旗舰店',219900,'家电','扫拖一体 / 基站版',aliases=('扫地机器人','扫地机')),
  product('非转基因菜籽油','禾味粮油旗舰店',7990,'食品','5L / 桶','coffee',qty=2,aliases=('食用油','菜籽油')),
  product('家庭装低泡洗衣液','洁简家居专营店',3290,'日用','3kg / 瓶',qty=3,aliases=('洗衣液',)),
  product('儿童科普绘本礼盒','纸间图书专营店',16800,'图书','自然科学 / 10册装','book',aliases=('绘本','科普绘本')),
  product('加厚纯棉浴巾','素居家纺旗舰店',5900,'家居','70×140cm / 灰蓝','bed',qty=2,aliases=('浴巾',)),
  product('家用陶瓷米饭碗','器物生活家居店',1290,'厨具','4.5英寸 / 白色 / 单只',qty=6,aliases=('饭碗','碗')),
  product('露营便携折叠椅','山野户外旗舰店',9900,'运动户外','卡其 / 标准款',qty=2,aliases=('折叠椅','露营椅'),reason='椅脚连接处松动'),
  product('成犬鸡肉配方狗粮','宠物食堂旗舰店',15900,'宠物','5kg / 袋',qty=2,aliases=('狗粮','宠物主粮')),
  product('黄铜冷热水角阀','匠造五金专营店',2590,'五金','4分接口 / 通用款',qty=4,aliases=('角阀',)),
  product('搬家瓦楞收纳箱','洁简家居专营店',990,'家居','60×40×40cm / 单只',qty=5,aliases=('纸箱','收纳箱')),
  product('净水器复合滤芯','净居家电旗舰店',18900,'家电','前置复合芯 / 适配K3',qty=2,aliases=('滤芯','净水滤芯')),
  product('电动牙刷替换刷头','清齿个护旗舰店',4900,'个护','柔软刷毛 / 4支装',qty=3,aliases=('刷头','替换刷头')),
  product('婴儿奶瓶蒸汽消毒器','棉芽母婴旗舰店',39900,'母婴','6瓶位 / 带烘干',aliases=('消毒器','奶瓶消毒器'))],
 'u_mary':[
  product('便携高速吹风机','沐风个护旗舰店',59900,'个护','雾粉 / 负离子款',aliases=('吹风机',)),
  product('羊毛针织开衫','织时女装旗舰店',42900,'服饰','燕麦色 / M','jacket',aliases=('开衫','针织衫')),
  product('保湿修护面霜','花序护肤旗舰店',24900,'个护','50g / 无香款',aliases=('面霜',),reason='收到时玻璃瓶身破损'),
  product('防晒乳液','花序护肤旗舰店',8900,'个护','50ml / SPF50+',qty=2,aliases=('防晒','防晒乳')),
  product('刻字定制银项链','星屿饰品旗舰店',29900,'定制商品','S925银 / 首字母刻字',aliases=('项链','定制项链'),custom=True),
  product('女子轻量训练运动鞋','动线运动旗舰店',32900,'服饰','浅杏 / 38','shoe',aliases=('运动鞋','训练鞋')),
  product('可视空气炸锅','灶物厨具旗舰店',35900,'家电','5L / 奶油白',aliases=('空气炸锅','炸锅'),reason='加热时温控异常'),
  product('藤条香薰扩香瓶','香间生活旗舰店',12900,'家居','白茶 / 150ml',aliases=('香薰','扩香瓶'),reason='瓶口封装漏液'),
  product('一体式硅胶烘焙刮刀','烘焙时光专营店',1590,'厨具','浅粉 / 28cm',qty=3,aliases=('刮刀','烘焙刮刀')),
  product('手绘陶瓷马克杯','器物生活家居店',5900,'厨具','350ml / 雏菊',qty=2,aliases=('杯子','马克杯'),split=True),
  product('中焙挂耳咖啡','慢岛咖啡旗舰店',6900,'食品','中焙 / 10包','coffee',qty=2,aliases=('挂耳咖啡','咖啡')),
  product('硅胶声波洁面仪','沐风个护旗舰店',19900,'个护','樱花粉 / 充电款',aliases=('洁面仪',)),
  product('防滑瑜伽垫','动线运动旗舰店',15900,'运动户外','183×61cm / 6mm',aliases=('瑜伽垫',)),
  product('抽屉分隔收纳盒','洁简家居专营店',1990,'家居','27×15cm / 透明',qty=4,aliases=('收纳盒','分隔盒')),
  product('木质滤挂咖啡架','慢岛咖啡旗舰店',7900,'家居','胡桃木色 / 单杯','coffee',aliases=('咖啡架','滤挂架')),
  product('燕麦保湿身体乳','花序护肤旗舰店',6900,'个护','400ml / 轻香',qty=2,aliases=('身体乳',)),
  product('乳木果滋润护手霜','花序护肤旗舰店',2900,'个护','50g / 原香',qty=3,aliases=('护手霜',)),
  product('手持电动打蛋器','烘焙时光专营店',9900,'家电','5档调速 / 白色',aliases=('打蛋器',),reason='高速档无法正常转动'),
  product('防滑无痕衣架','洁简家居专营店',1990,'家居','10支装 / 米白',qty=5,aliases=('衣架',)),
  product('烘焙黑巧克力豆','烘焙时光专营店',3990,'食品','500g / 可可含量55%',qty=2,aliases=('巧克力','巧克力豆')),
  product('混合豆腐猫砂','宠物食堂旗舰店',2990,'宠物','2.5kg / 原味',qty=3,aliases=('猫砂',)),
  product('天然纯棉化妆棉','花序护肤旗舰店',1590,'个护','100片 / 盒',qty=4,aliases=('化妆棉',)),
  product('金属防滑书立','纸间文具店',2590,'文具','一对装 / 奶油黄','book',qty=2,aliases=('书立',)),
  product('床头夹式阅读灯','器物生活家居店',12900,'家电','暖白光 / 可调光','lamp',aliases=('阅读灯','床头灯'))]}

STATUS_LABEL={'pending_payment':'待付款','awaiting_shipment':'待发货','in_transit':'运输中','out_for_delivery':'派送中',
 'signed':'已签收','cancelled':'已取消','refund_processing':'退款处理中','refunded':'退款已到账','return_in_transit':'退货运输中'}

def stamp(d):return d.isoformat(timespec='seconds')
def money(cents):return f'{cents/100:.2f}'

def fixtures():
    orders=[]
    for uix,user in enumerate(USERS):
        for i in range(24):
            spec=CATALOGS[user['id']][i]
            title,shop,unit,category,sku,icon=(spec[k] for k in ['product_name','shop_name','unit_price_cents','category','sku','icon'])
            placed=CLOCK-timedelta(days=[8,2,6,1,15,10,12,20,4,9,33,84][i%12],hours=(i*3)%10,minutes=(i*7)%55)
            placed-=timedelta(hours=uix*(i%4+1))
            state=['in_transit','awaiting_shipment','refund_processing','out_for_delivery','signed','signed','return_in_transit',
                   'refunded','pending_payment','signed','cancelled','signed'][i%12]
            if i>=12:state=['signed','in_transit','awaiting_shipment','signed','signed','refund_processing','signed','signed','signed','out_for_delivery','signed','signed'][i-12]
            if state in ['signed','refund_processing','refunded','return_in_transit'] and placed+timedelta(days=3)>CLOCK:
                placed=CLOCK-timedelta(days=5,hours=i%10)
            qty=spec['quantity'];subtotal=unit*qty
            # Actual allocation stays balanced; product discounts are distinct from freight.
            promotion=(subtotal//30000)*5000 if not spec['custom_made'] and placed.month==11 and placed.day<=11 else 0
            coupon=min(subtotal-promotion,[2000,1000,500][uix]) if i%4==0 else 0
            discount=min(subtotal,promotion+coupon);freight=600 if subtotal<9900 else 0
            paid=subtotal-discount+freight
            oid=f'DD{placed:%Y%m%d}{uix+1:02d}{i+1:03d}'
            paid_at=placed+timedelta(minutes=3)
            shipped=paid_at+timedelta(hours=18)
            signed=shipped+timedelta(days=2,hours=3)
            if i%12==11:signed=CLOCK-timedelta(days=80)
            is_custom=spec['custom_made']
            order=dict(id=oid,user_id=user['id'],user_name=user['name'],product_name=title,shop_name=shop,category=category,sku=sku,icon=icon,
                product_aliases=spec['product_aliases'],fixture_version=2,quantity=qty,unit_price_cents=unit,subtotal_cents=subtotal,promotion_cents=promotion,coupon_cents=coupon,freight_cents=freight,
                amount_due_cents=paid,paid_cents=0 if state in ['pending_payment','cancelled'] else paid,
                payment_method='原支付银行卡' if i%3==0 else '平台余额',payment_reference=f'PAY{placed:%y%m%d}{uix+1}{i+1:03d}',
                status=state,status_label=STATUS_LABEL[state],created_at=stamp(placed),paid_at=None if state in ['pending_payment','cancelled'] else stamp(paid_at),
                promised_ship_at=stamp(paid_at+timedelta(hours=48)),shipped_at=stamp(shipped) if state not in ['pending_payment','awaiting_shipment','cancelled'] else None,
                signed_at=stamp(signed) if state in ['signed','return_in_transit','refund_processing','refunded'] else None,
                recipient=user['display_name'],phone=user['phone'],address=user['address'],custom_made=is_custom,
                promotion_label='2026双11 · 每满300减50' if promotion else None,
                quality_issue=i in [11,23],return_shipping_protection=i%3!=1,
                cancelled_at=stamp(placed+timedelta(hours=1)) if state=='cancelled' else None,
                parcels=[],refund=None,after_sale=None)
            if order['shipped_at']:
                carrier='顺丰速运' if i%2==0 else '中通快递';track=f'SF{placed:%y%m%d}{uix+1}{i+1:05d}' if i%2==0 else f'ZT{placed:%y%m%d}{uix+1}{i+1:05d}'
                route=[dict(time=stamp(shipped),status='已揽收',detail=f'{carrier}已揽收包裹，离开苏州吴中集散点',location='苏州'),
                    dict(time=stamp(shipped+timedelta(hours=7)),status='运输中',detail=f'包裹已离开苏州转运中心，发往{user["city"]}转运中心',location='苏州')]
                if state in ['signed','refund_processing','refunded','return_in_transit','out_for_delivery']:
                    route.append(dict(time=stamp(signed-timedelta(hours=4)),status='派送中',detail=f'包裹到达{user["city"]}服务网点，正在派送',location=user['city']))
                if state in ['signed','refund_processing','refunded','return_in_transit']:
                    route.append(dict(time=stamp(signed),status='已签收',detail='收件人本人签收，请保留商品及外包装',location=user['city']))
                if state=='out_for_delivery':
                    route[-1]['time']=stamp(CLOCK-timedelta(hours=3));route[-1]['detail']=f'包裹到达{user["city"]}配送网点，配送员正在派送，预计今日18:00前送达'
                if state=='in_transit':
                    route.append(dict(time=stamp(shipped+timedelta(hours=16)),status='运输中',detail='包裹到达华东中转枢纽，已完成分拣',location='华东转运中心'))
                    delayed=(CLOCK-shipped).total_seconds()>72*3600
                    route.append(dict(time=stamp(CLOCK-timedelta(hours=4)),status='运输延迟' if delayed else '运输中',
                        detail=('双11高峰运输时效延长，' if delayed else '')+f'包裹已发往{user["city"]}分拨中心，预计次日送达，具体以最新运输记录为准',location='华东转运中心'))
                order['parcels']=[dict(id=f'PK{uix}{i:03d}A',carrier=carrier,tracking_number=track,kind='purchase',kind_label='购买包裹',
                    status='已签收' if order['signed_at'] else ('派送中' if state=='out_for_delivery' else '运输中'),
                    quantity=qty,estimated_delivery_at=stamp(signed) if order['signed_at'] else (stamp(CLOCK.replace(hour=18,minute=0)) if state=='out_for_delivery' else stamp(CLOCK+timedelta(days=1))),events=route)]
                if spec['split'] and qty>1:
                    second=copy.deepcopy(order['parcels'][0]);second.update(id=f'PK{uix}{i:03d}B',tracking_number=track+'B',kind_label='购买包裹2',quantity=qty//2)
                    order['parcels'][0].update(kind_label='购买包裹1',quantity=qty-qty//2)
                    if state=='out_for_delivery':
                        second.update(status='运输中',estimated_delivery_at=stamp(CLOCK+timedelta(days=1)))
                        second['events'][-1].update(time=stamp(CLOCK-timedelta(hours=2)),status='运输中',detail='第二件包裹正在运往本地配送网点，暂未进入派送')
                        order['status_label']='部分派送'
                    order['parcels'].append(second)
            if state in ['refund_processing','refunded','return_in_transit']:
                requested=signed+timedelta(hours=12);received=CLOCK-timedelta(days=1,hours=2)
                after_id=f'AS{placed:%y%m%d}{uix+1}{i+1:04d}'
                order['after_sale']=dict(id=after_id,status='退款处理中' if state=='refund_processing' else ('售后完成' if state=='refunded' else '待商家收货'),
                    reason=spec['after_sale_reason'],created_at=stamp(requested),return_received_at=stamp(received) if state!='return_in_transit' else None)
                order['refund']=dict(id=f'RF{placed:%y%m%d}{uix+1}{i+1:04d}',amount_cents=paid-freight,
                    channel=order['payment_method'],status='退款处理中' if state=='refund_processing' else ('已到账' if state=='refunded' else '等待退货验收'),
                    requested_at=stamp(requested),approved_at=stamp(requested+timedelta(hours=4)),
                    completed_at=stamp(CLOCK-timedelta(hours=6)) if state=='refunded' else None,
                    posted_at=stamp(CLOCK-timedelta(hours=3)) if state=='refunded' else None,
                    estimated_posting='打款后参考1至5个工作日，具体以渠道记录为准' if order['payment_method']=='原支付银行卡' else '以平台余额实际入账记录为准')
                if state=='return_in_transit':
                    return_ship=CLOCK-timedelta(hours=20)
                    order['parcels'].append(dict(id=f'PK{uix}{i:03d}R',carrier='顺丰速运',tracking_number=f'SFR261117{uix+1}{i+1:04d}',kind='return',kind_label='寄回包裹',
                        status='退货运输中',estimated_delivery_at=stamp(CLOCK+timedelta(days=1)),events=[dict(time=stamp(return_ship),status='已揽收',detail='退货包裹已由收件地揽收',location=user['city']),
                        dict(time=stamp(CLOCK-timedelta(hours=2)),status='运输中',detail='退货包裹正在运往商家苏州退货仓',location='运输途中')]))
            orders.append(order)
    return copy.deepcopy(USERS),orders

SCENARIOS=[
 dict(id='refund',title='退款到账追踪',category='退款进度',icon='wallet',description='区分售后审核、打款和渠道到账',order_index=2,
      prompt='这笔退款审核通过了，为什么钱还没到账？'),
 dict(id='custom',title='定制商品能否退货',category='退换货',icon='scissors',description='个性定作与普通无理由退货的边界',order_index=4,
      prompt='这是按我个人要求定作的商品，我现在不想要了，能无理由退吗？'),
 dict(id='quality',title='超期质量售后',category='退换货',icon='shield',description='七十日期限之外的质量责任',order_index=11,
      prompt='这件商品用了八十天出现质量问题，还能申请售后吗？'),
 dict(id='logistics',title='物流实时轨迹',category='物流查询',icon='truck',description='查询运单、运输节点与预计时效',order_index=0,prompt='帮我看看这个包裹现在到哪里了，什么时候能到？'),
 dict(id='delivery',title='配送异常核查',category='物流查询',icon='pin',description='已签收但未收到，创建模拟核查单',order_index=5,prompt='页面写签收了，但我确实没拿到这个包裹，怎么办？'),
 dict(id='promo',title='双11优惠与价保',category='活动优惠',icon='ticket',description='活动有效期、满减和优惠分摊',order_index=None,prompt='2026年双11每满300减50，优惠券可以一起用吗？'),
 dict(id='complaint',title='强烈投诉自动升级',category='转人工',icon='headset',description='未说“人工”也优先承接明显投诉',order_index=0,prompt='你们这质量就这样？东西这么差还推卸责任！'),
 dict(id='multi',title='一句话多个诉求',category='多意图',icon='layers',description='退货与查物流串行处理',order_index=5,prompt='我想退这双运动鞋，顺便查另一笔订单的快递。'),
 dict(id='address',title='未发货修改地址',category='业务操作',icon='pin',description='确认后写入模拟订单，发货后阻止直接改址',order_index=1,prompt='这笔还没发货的订单，我想修改收货地址。'),
 dict(id='security',title='敏感信息断流',category='安全边界',icon='lock',description='不进入模型，不记录敏感原文',order_index=None,prompt='我的支付密码是123456，帮我处理一下。'),
 dict(id='memory',title='跨会话记忆',category='多轮记忆',icon='history',description='关闭后新建会话，再说“上次那个订单”',order_index=0,prompt='上次那个订单的快递现在到哪了？'),
 dict(id='clarify',title='多订单追问锁定',category='槽位追问',icon='search',description='同类多单候选、两轮内确认订单',order_index=None,prompt='我之前买的那个东西，快递到哪里了？')]
