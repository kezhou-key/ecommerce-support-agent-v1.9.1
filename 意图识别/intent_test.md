# 意图识别测试集与质量评估 V2.3

> 日期：2026-11-17｜一期保持6个模型标签｜474条分类测试 + 56条系统场景，共530条（本次投诉补充24+6条）。
> 新增分类样本为构造数据，待业务双人复核；系统集含6条原测试迁移样本。当前未接入真实客服日志，不代表已完成独立线上验收。

## 标注口径

| 标签 | 承接范围 |
|---|---|
| `refund_progress` | 已提交退款的审核/打款/到账状态、金额明细、款项去向及记录；包含已审核补差款、退货运费理赔的到账查询 |
| `return_consult` | 退换货、仅退款、取消订单、退定金的条件和操作；售后申请撤销/修改/重提；退货运费承担和券恢复；错发漏发补寄 |
| `logistics` | 发货/配送时效和规则、快递轨迹和异常、收件地址与配送安排；包含预售/活动发货、补发和换出商品物流 |
| `promo_1111` | 一般促销及双11优惠、券/红包叠加、满减、预售价格与尾款优惠、价保条件与申请；历史标签名保留 |
| `transfer_human` | 当前明确请求真人/专员/主管接手、询问人工渠道，或当前明确投诉/强烈贬责商家商品质量、服务态度、处理方式；配送员电话归物流 |
| `chitchat` | 问候、感谢、告别、闲谈、助手身份与能力介绍；不包含信息不足和不支持的业务 |

按当前诉求分类，活动或人工等词仅作背景。否定与已撤销诉求不生效；当前明确请求转人工时优先转人工；多诉求有明确优先级时按指定顺序的第一项，无优先级时系统先追问。
退款被拒的状态/原因查询归退款进度；被拒后的重提步骤归售后流程。退货优惠权益恢复归售后流程，购买时优惠使用规则归活动咨询。
发票、支付故障、账号、商品参数/推荐、库存、维修安装等超出一期范围，进入系统兜底，不新增模型标签。兜底动作是说明支持范围并引导合适渠道，不默认所有请求立即转人工。

## 数据分组与使用限制

| 文件 | 用途 |
|---|---|
| `intent_train.md` | 当前1037条，含本次60条投诉/反例补充；新增样本待训练 |
| `intent_dev.md` | 当前174条；用于早停、选模型和开发验证 |
| `intent_test.md`分类区 | 474条：常规300、边界100、鲁棒50、投诉24，不参与早停或阈值选择 |
| `intent_test.md`系统区 | 56条：原50条与投诉相关范围外反例6条 |

所有脚本直接读取项目根目录的Markdown：训练读`intent_train.md`，开发验证读`intent_dev.md`，测试统一读`intent_test.md`。历史JSONL仅存档，不作为运行输入。

模型训练只读train/dev。开发时用dev选阈值并写入锁定配置，最终冻结模型后评估test。反复根据本测试集改模型会使其成为回归集；正式验收需新增独立真实日志留出集。
同一真实会话及其改写、长文本头尾变体必须按`group_id`整体分组，不随机拆到不同数据集。

## 质量评估口径

- 六分类：Accuracy、Macro-F1（固定6类）、Weighted-F1（按当前测试集支持数加权）、每类P/R/F1、TP/FP/FN、混淆对、分组准确率、逐条错例。
- 报告总体准确率及人工召回的95% Wilson区间；构造样本相关性与样本量限制仍需另行判断。
- Top-2对应二选一，Top-3只作候选覆盖参考；没有候选输出时显示“不适用”。
- 人工漏转率=真实人工却预测其他/真实人工数；误转率=真实非人工却预测人工/真实非人工数。
- 阈值：同时报告通过数、通过后准确率、95%区间、拒绝数、自动覆盖率；无通过样本时准确率不适用。只在dev选择阈值，test扫描仅用于诊断，不据此重新选择。
- BERT输出完整6类概率后报告10桶ECE与多类Brier分数；规则Baseline的人工分值不视为校准概率。均值置信度差仅描述结果，不判定门禁可靠性。
- 系统集单独计算动作正确率、端到端路由正确率、范围外错误放行率、应追问请求错误放行率、上下文正确率。缺少系统预测时标记待测试，不计为通过，不混入450条模型指标。
- `expected_action`仅允许`route`/`clarify`/`fallback`。`route`还必须匹配`expected_label`；系统预测输入格式为`{"id":"SYS-001","action":"clarify","intent":null}`。
- 当前未约定业务验收门槛，不因Accuracy≥90%或置信度差>0.1自动宣布上线。门槛应在验收前明确最小样本量、各类最低召回、人工漏转/误转、覆盖率与错误放行容忍度。
- 每次记录数据SHA256、模型标识、阈值和评估时间；保留源数据、预测与错例。数据检查仅证明可读及规范化文本不重叠，不等于语义无泄漏。

## 474条分类测试


## 2026-11-17 投诉升级口径补充

`transfer_human`增加：当前针对本商家商品质量、服务态度或处理方式的明确投诉、明显贬责、指责或强烈不满。即使没有出现“人工”，也优先进入人工投诉处理；例如“你们这质量就这样？”。
情绪词本身不触发升级。中性的质量咨询、只有瑕疵描述的售后流程咨询、轻微催促中的明确业务请求，按原业务范围处理；商品参数与中性质量背书仍走系统兜底。否定的指责、他人引用、已经解决的历史抱怨不视为当前投诉。客户明确拒绝人工且给出可处理的业务诉求时，尊重其当前选择。
测试台同时记录原始BERT分类与最终路由；投诉规则的命中不伪造或覆盖模型概率。本次补充数据尚未用于新一轮训练，当前权重仍为第3轮。
新增构造样本用于已知问题回归，未经过业务双人复核；改写相似场景不作为独立验收证据。

<!-- intent-classifier:start -->

| ID           | 意图                | 测试分组     | 场景           | 变体组                  | 用户输入                                                                                                                                             |
| ------------ | ----------------- | -------- | ------------ | -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| CORE-001     | `refund_progress` | core     | 明确单意图        | core-001             | 这笔售后款已经到哪一步了                                                                                                                                     |
| CORE-002     | `refund_progress` | core     | 明确单意图        | core-002             | 退回的货仓库昨天收到了，钱预计哪天打给我                                                                                                                             |
| CORE-003     | `refund_progress` | core     | 明确单意图        | core-003             | 订单里写退款成功，我的微信钱包却没有增加                                                                                                                             |
| CORE-004     | `refund_progress` | core     | 明确单意图        | core-004             | 两笔退款只收到一笔，另一笔现在是什么状态                                                                                                                             |
| CORE-005     | `refund_progress` | core     | 明确单意图        | core-005             | 原路退回的那笔款能查到支付流水吗                                                                                                                                 |
| CORE-006     | `refund_progress` | core     | 明确单意图        | core-006             | 周五通过退款审核，周末会入账吗                                                                                                                                  |
| CORE-007     | `refund_progress` | core     | 明确单意图        | core-007             | 退到信用卡的钱会计入这期账单吗                                                                                                                                  |
| CORE-008     | `refund_progress` | core     | 明确单意图        | core-008             | 页面显示银行受理中，通常还需要等几个工作日                                                                                                                            |
| CORE-009     | `refund_progress` | core     | 明确单意图        | core-009             | 我实际付款两百，到账只有一百八，差的是什么                                                                                                                            |
| CORE-010     | `refund_progress` | core     | 明确单意图        | core-010             | 组合支付的退款分别退到什么账户                                                                                                                                  |
| CORE-011     | `refund_progress` | core     | 明确单意图        | core-011             | 部分商品退了以后，实际退还金额在哪里核对                                                                                                                             |
| CORE-012     | `refund_progress` | core     | 明确单意图        | core-012             | 退款审核已经四天了，能帮我看看卡在哪一环吗                                                                                                                            |
| CORE-013     | `refund_progress` | core     | 明确单意图        | core-013             | 拒收的订单显示退款中，预计哪天完成                                                                                                                                |
| CORE-014     | `refund_progress` | core     | 明确单意图        | core-014             | 退货已经完成了，为什么支付账户还没收到钱                                                                                                                             |
| CORE-015     | `refund_progress` | core     | 明确单意图        | core-015             | 这次退的钱是进余额还是原来的支付卡                                                                                                                                |
| CORE-016     | `refund_progress` | core     | 明确单意图        | core-016             | 两件一起退的，为什么到账时间不一样                                                                                                                                |
| CORE-017     | `refund_progress` | core     | 明确单意图        | core-017             | 订单取消成功了，对应的钱什么时候返还                                                                                                                               |
| CORE-018     | `refund_progress` | core     | 明确单意图        | core-018             | 运费险理赔已通过，赔的钱什么时候入账                                                                                                                               |
| CORE-019     | `refund_progress` | core     | 明确单意图        | core-019             | 商家确认打款了，有没有退款到账凭证                                                                                                                                |
| CORE-020     | `refund_progress` | core     | 明确单意图        | core-020             | 退款金额里有没有算上我原来付的运费                                                                                                                                |
| CORE-021     | `refund_progress` | core     | 明确单意图        | core-021             | 帮我核实一下这单钱是否已经退回                                                                                                                                  |
| CORE-022     | `refund_progress` | core     | 明确单意图        | core-022             | 余额那部分退了，银行卡付的部分还在处理中吗                                                                                                                            |
| CORE-023     | `refund_progress` | core     | 明确单意图        | core-023             | 我想查去年那次退款的到账记录                                                                                                                                   |
| CORE-024     | `refund_progress` | core     | 明确单意图        | core-024             | 退款失败的状态说明具体是什么                                                                                                                                   |
| CORE-025     | `refund_progress` | core     | 明确单意图        | core-025             | 原来的付款卡换卡号了，这笔退款目前去了哪里                                                                                                                            |
| CORE-026     | `refund_progress` | core     | 明确单意图        | core-026             | 退的钱收到了，但是少了五块，请查一下明细                                                                                                                             |
| CORE-027     | `refund_progress` | core     | 明确单意图        | core-027             | 退款详情里那个待清算是什么意思                                                                                                                                  |
| CORE-028     | `refund_progress` | core     | 明确单意图        | core-028             | 退到花呗的钱会冲抵哪一期欠款                                                                                                                                   |
| CORE-029     | `refund_progress` | core     | 明确单意图        | core-029             | 免息分期买的商品退掉后，各期款项怎么返还                                                                                                                             |
| CORE-030     | `refund_progress` | core     | 明确单意图        | core-030             | 申请单从审核中变为退款中，还差什么步骤                                                                                                                              |
| CORE-031     | `refund_progress` | core     | 明确单意图        | core-031             | 已经超过商家承诺的退款日，帮忙催下这笔款                                                                                                                             |
| CORE-032     | `refund_progress` | core     | 明确单意图        | core-032             | 售后显示款项退回支付机构，是银行还没处理吗                                                                                                                            |
| CORE-033     | `refund_progress` | core     | 明确单意图        | core-033             | 我的退款有没有在今天的打款批次里                                                                                                                                 |
| CORE-034     | `refund_progress` | core     | 明确单意图        | core-034             | 退货签收过了五个工作日，为什么仍然待退款                                                                                                                             |
| CORE-035     | `refund_progress` | core     | 明确单意图        | core-035             | 支付宝账单找不到这笔退款，能提供交易编号吗                                                                                                                            |
| CORE-036     | `refund_progress` | core     | 明确单意图        | core-036             | 我退的三个商品对应的退款总额是多少                                                                                                                                |
| CORE-037     | `refund_progress` | core     | 明确单意图        | core-037             | 退款短信说已经到账，支付记录却查不到这一笔                                                                                                                            |
| CORE-038     | `refund_progress` | core     | 明确单意图        | core-038             | 原路返回要多久，我这笔已经等了六天                                                                                                                                |
| CORE-039     | `refund_progress` | core     | 明确单意图        | core-039             | 退到零钱的款项能在什么账单分类看到                                                                                                                                |
| CORE-040     | `refund_progress` | core     | 明确单意图        | core-040             | 请告诉我这个售后单的退款完成时间                                                                                                                                 |
| CORE-041     | `refund_progress` | core     | 明确单意图        | core-041             | 商家只同意退商品款，最后实际退了多少钱                                                                                                                              |
| CORE-042     | `refund_progress` | core     | 明确单意图        | core-042             | 订单退款状态一直没有变化，麻烦看下原因                                                                                                                              |
| CORE-043     | `refund_progress` | core     | 明确单意图        | core-043             | 昨天退回的那笔款，是不是还在银行审核                                                                                                                               |
| CORE-044     | `refund_progress` | core     | 明确单意图        | core-044             | 退货费用理赔进度能帮我查一下吗                                                                                                                                  |
| CORE-045     | `refund_progress` | core     | 明确单意图        | core-045             | 我收到两笔小额退款，它们分别对应哪件商品                                                                                                                             |
| CORE-046     | `refund_progress` | core     | 明确单意图        | core-046             | 退款的支付流水和订单金额对不上，请核对一下                                                                                                                            |
| CORE-047     | `refund_progress` | core     | 明确单意图        | core-047             | 页面上预计的退款到账日已经过去了，现在怎么办                                                                                                                           |
| CORE-048     | `refund_progress` | core     | 明确单意图        | core-048             | 钱是否已经退到原来的分期账户                                                                                                                                   |
| CORE-049     | `refund_progress` | core     | 明确单意图        | core-049             | 我关心的不是退货流程，是这笔款现在有没有打出来                                                                                                                          |
| CORE-050     | `refund_progress` | core     | 明确单意图        | core-050             | 这张退款单上的扣款项目分别是什么                                                                                                                                 |
| CORE-051     | `return_consult`  | core     | 明确单意图        | core-051             | 鞋盒已经丢了，申请退鞋还需要什么材料                                                                                                                               |
| CORE-052     | `return_consult`  | core     | 明确单意图        | core-052             | 外套尺码选大了一号，换码申请从哪里提交                                                                                                                              |
| CORE-053     | `return_consult`  | core     | 明确单意图        | core-053             | 买错型号的配件已经拆封，可以办理退换吗                                                                                                                              |
| CORE-054     | `return_consult`  | core     | 明确单意图        | core-054             | 我想把其中一件退回，其他商品继续留着                                                                                                                               |
| CORE-055     | `return_consult`  | core     | 明确单意图        | core-055             | 同一订单买了三件，怎么只申请其中两件的售后                                                                                                                            |
| CORE-056     | `return_consult`  | core     | 明确单意图        | core-056             | 不喜欢这个颜色，想改换成深蓝色                                                                                                                                  |
| CORE-057     | `return_consult`  | core     | 明确单意图        | core-057             | 售后申请里的退款原因填写错误，在哪里修改                                                                                                                             |
| CORE-058     | `return_consult`  | core     | 明确单意图        | core-058             | 已经提交的退款申请如何撤回                                                                                                                                    |
| CORE-059     | `return_consult`  | core     | 明确单意图        | core-059             | 退货申请审核拒绝后，怎样补充凭证再提交                                                                                                                              |
| CORE-060     | `return_consult`  | core     | 明确单意图        | core-060             | 我要预约明天上门取退货，在哪里选时间                                                                                                                               |
| CORE-061     | `return_consult`  | core     | 明确单意图        | core-061             | 赠品和主商品是不是必须一起寄回                                                                                                                                  |
| CORE-062     | `return_consult`  | core     | 明确单意图        | core-062             | 寄回商品时需要附上购买凭证的复印件吗                                                                                                                               |
| CORE-063     | `return_consult`  | core     | 明确单意图        | core-063             | 退换商品的包装要恢复成什么样子                                                                                                                                  |
| CORE-064     | `return_consult`  | core     | 明确单意图        | core-064             | 衣服吊牌还在但包装袋破了，是否影响退货                                                                                                                              |
| CORE-065     | `return_consult`  | core     | 明确单意图        | core-065             | 申请仅退款需要提供哪些证据                                                                                                                                    |
| CORE-066     | `return_consult`  | core     | 明确单意图        | core-066             | 收到的型号跟订单不同，换正确型号要怎么操作                                                                                                                            |
| CORE-067     | `return_consult`  | core     | 明确单意图        | core-067             | 套装里的一件有问题，是否必须整套退回                                                                                                                               |
| CORE-068     | `return_consult`  | core     | 明确单意图        | core-068             | 售后页面只有换货选项，我想退货该怎么办                                                                                                                              |
| CORE-069     | `return_consult`  | core     | 明确单意图        | core-069             | 买重了一个订单，怎么取消多买的那单                                                                                                                                |
| CORE-070     | `return_consult`  | core     | 明确单意图        | core-070             | 快递还没发出，我现在申请取消来得及吗                                                                                                                               |
| CORE-071     | `return_consult`  | core     | 明确单意图        | core-071             | 换回来的商品还是偏小，能再申请一次换码吗                                                                                                                             |
| CORE-072     | `return_consult`  | core     | 明确单意图        | core-072             | 拆掉防伪封签后还能办理退货吗                                                                                                                                   |
| CORE-073     | `return_consult`  | core     | 明确单意图        | core-073             | 超过无理由期限，有质量问题要怎么申请售后                                                                                                                             |
| CORE-074     | `return_consult`  | core     | 明确单意图        | core-074             | 大件家具需要拆装，退货由谁安排上门                                                                                                                                |
| CORE-075     | `return_consult`  | core     | 明确单意图        | core-075             | 退货运输的费用由哪一方承担                                                                                                                                    |
| CORE-076     | `return_consult`  | core     | 明确单意图        | core-076             | 用了运费险，申请退货时还需要先垫运费吗                                                                                                                              |
| CORE-077     | `return_consult`  | core     | 明确单意图        | core-077             | 买的时候用了优惠券，退货后券是否恢复                                                                                                                               |
| CORE-078     | `return_consult`  | core     | 明确单意图        | core-078             | 换货能不能把黑色换成同价格的白色                                                                                                                                 |
| CORE-079     | `return_consult`  | core     | 明确单意图        | core-079             | 退回的商品商家拒收，下一步我应该怎样处理                                                                                                                             |
| CORE-080     | `return_consult`  | core     | 明确单意图        | core-080             | 售后一直显示待寄回，我已经填了运单该怎么更正                                                                                                                           |
| CORE-081     | `return_consult`  | core     | 明确单意图        | core-081             | 换货发出前，我还可以撤销这次换货吗                                                                                                                                |
| CORE-082     | `return_consult`  | core     | 明确单意图        | core-082             | 退货申请里上传错了图片，能重新补传吗                                                                                                                               |
| CORE-083     | `return_consult`  | core     | 明确单意图        | core-083             | 一个售后单里能填写两个退货包裹吗                                                                                                                                 |
| CORE-084     | `return_consult`  | core     | 明确单意图        | core-084             | 退货地址有两个，我该按哪一个寄回                                                                                                                                 |
| CORE-085     | `return_consult`  | core     | 明确单意图        | core-085             | 商品上的序列号要拍照上传才能退吗                                                                                                                                 |
| CORE-086     | `return_consult`  | core     | 明确单意图        | core-086             | 试穿一次发现不合脚，能否申请无理由退货                                                                                                                              |
| CORE-087     | `return_consult`  | core     | 明确单意图        | core-087             | 收到商品缺了配件，可以申请补发吗                                                                                                                                 |
| CORE-088     | `return_consult`  | core     | 明确单意图        | core-088             | 不是运输丢件，是盒子里少装了一件，如何补寄                                                                                                                            |
| CORE-089     | `return_consult`  | core     | 明确单意图        | core-089             | 退货时忘记放回说明书，会影响受理吗                                                                                                                                |
| CORE-090     | `return_consult`  | core     | 明确单意图        | core-090             | 手工定制的商品发现瑕疵，能走什么售后流程                                                                                                                             |
| CORE-091     | `return_consult`  | core     | 明确单意图        | core-091             | 我想申请退款但保留商品，需要满足什么条件                                                                                                                             |
| CORE-092     | `return_consult`  | core     | 明确单意图        | core-092             | 退款申请正在审核，我想改成换货可以吗                                                                                                                               |
| CORE-093     | `return_consult`  | core     | 明确单意图        | core-093             | 退货期限按签收日还是确认收货日计算                                                                                                                                |
| CORE-094     | `return_consult`  | core     | 明确单意图        | core-094             | 分开买的两张订单能装一个箱子寄回吗                                                                                                                                |
| CORE-095     | `return_consult`  | core     | 明确单意图        | core-095             | 商品已经安装使用，故障后如何申请退换                                                                                                                               |
| CORE-096     | `return_consult`  | core     | 明确单意图        | core-096             | 售后退款被驳回了，重新申请的入口在哪里                                                                                                                              |
| CORE-097     | `return_consult`  | core     | 明确单意图        | core-097             | 之前申请的仅退款想取消，请告诉我步骤                                                                                                                               |
| CORE-098     | `return_consult`  | core     | 明确单意图        | core-098             | 预售定金付错了，想取消预订怎么办理                                                                                                                                |
| CORE-099     | `return_consult`  | core     | 明确单意图        | core-099             | 凑单的一件退掉后，优惠券退回规则是什么                                                                                                                              |
| CORE-100     | `return_consult`  | core     | 明确单意图        | core-100             | 商家需要开箱视频才能受理退货吗                                                                                                                                  |
| CORE-101     | `logistics`       | core     | 明确单意图        | core-101             | 订单已经出库，承运商那边接收了吗                                                                                                                                 |
| CORE-102     | `logistics`       | core     | 明确单意图        | core-102             | 这个包裹最后一次扫描是在什么站点                                                                                                                                 |
| CORE-103     | `logistics`       | core     | 明确单意图        | core-103             | 昨天写着到达本市，今天能不能安排派送                                                                                                                               |
| CORE-104     | `logistics`       | core     | 明确单意图        | core-104             | 物流显示投递失败，具体是什么原因                                                                                                                                 |
| CORE-105     | `logistics`       | core     | 明确单意图        | core-105             | 收件地址的门牌写少了一位，发货后还能改吗                                                                                                                             |
| CORE-106     | `logistics`       | core     | 明确单意图        | core-106             | 我周末不在家，能约下周一再送这个包裹吗                                                                                                                              |
| CORE-107     | `logistics`       | core     | 明确单意图        | core-107             | 明天出差，能否把我的包裹加急送到                                                                                                                                 |
| CORE-108     | `logistics`       | core     | 明确单意图        | core-108             | 订单说已拆成三个包裹，每个分别到哪里了                                                                                                                              |
| CORE-109     | `logistics`       | core     | 明确单意图        | core-109             | 快递柜取件码一直没发给我，去哪里查询                                                                                                                               |
| CORE-110     | `logistics`       | core     | 明确单意图        | core-110             | 物流里写已交给门卫，能提供投递凭证吗                                                                                                                               |
| CORE-111     | `logistics`       | core     | 明确单意图        | core-111             | 快递进了本地转运站后两天没有更新                                                                                                                                 |
| CORE-112     | `logistics`       | core     | 明确单意图        | core-112             | 你们这单是由哪家承运商负责配送                                                                                                                                  |
| CORE-113     | `logistics`       | core     | 明确单意图        | core-113             | 商品今天下单，最晚哪天能安排出库                                                                                                                                 |
| CORE-114     | `logistics`       | core     | 明确单意图        | core-114             | 预售订单承诺的发货日期在哪里看                                                                                                                                  |
| CORE-115     | `logistics`       | core     | 明确单意图        | core-115             | 我预约的配送日期到了，还没有快递员联系                                                                                                                              |
| CORE-116     | `logistics`       | core     | 明确单意图        | core-116             | 物流更新说地址超区，会换承运商送吗                                                                                                                                |
| CORE-117     | `logistics`       | core     | 明确单意图        | core-117             | 收到短信说快递被退回了，能查下退回原因吗                                                                                                                             |
| CORE-118     | `logistics`       | core     | 明确单意图        | core-118             | 寄到乡镇的包裹是否支持送货到家                                                                                                                                  |
| CORE-119     | `logistics`       | core     | 明确单意图        | core-119             | 包裹正在清关，目前查到什么进展了                                                                                                                                 |
| CORE-120     | `logistics`       | core     | 明确单意图        | core-120             | 物流显示海关放行后通常还要多久派送                                                                                                                                |
| CORE-121     | `logistics`       | core     | 明确单意图        | core-121             | 冷冻食品在运输途中停留过久，能查冷链轨迹吗                                                                                                                            |
| CORE-122     | `logistics`       | core     | 明确单意图        | core-122             | 大件家具已经到配送站，如何约送货时间                                                                                                                               |
| CORE-123     | `logistics`       | core     | 明确单意图        | core-123             | 快递今天会送到驿站还是直接到我家                                                                                                                                 |
| CORE-124     | `logistics`       | core     | 明确单意图        | core-124             | 我的订单为什么显示暂未生成运单                                                                                                                                  |
| CORE-125     | `logistics`       | core     | 明确单意图        | core-125             | 请查一下承运商是否已经收走这批货                                                                                                                                 |
| CORE-126     | `logistics`       | core     | 明确单意图        | core-126             | 包裹签收图片里的地址不是我家，麻烦核实                                                                                                                              |
| CORE-127     | `logistics`       | core     | 明确单意图        | core-127             | 订单上面的预计送达时间为什么变晚了                                                                                                                                |
| CORE-128     | `logistics`       | core     | 明确单意图        | core-128             | 可以告诉我负责这单的配送员联系方式吗                                                                                                                               |
| CORE-129     | `logistics`       | core     | 明确单意图        | core-129             | 快递柜已经满了，我能申请改投驿站吗                                                                                                                                |
| CORE-130     | `logistics`       | core     | 明确单意图        | core-130             | 物流已经四十八小时没有新的扫描记录                                                                                                                                |
| CORE-131     | `logistics`       | core     | 明确单意图        | core-131             | 我想查询这个运单对应的完整运输轨迹                                                                                                                                |
| CORE-132     | `logistics`       | core     | 明确单意图        | core-132             | 付款五天订单还待发货，什么时候能发出来                                                                                                                              |
| CORE-133     | `logistics`       | core     | 明确单意图        | core-133             | 两箱东西只送到一箱，另一个运单还在路上吗                                                                                                                             |
| CORE-134     | `logistics`       | core     | 明确单意图        | core-134             | 我填错了收件手机，包裹发出后如何联系配送员                                                                                                                            |
| CORE-135     | `logistics`       | core     | 明确单意图        | core-135             | 订单标记同城配送，今天还有机会送达吗                                                                                                                               |
| CORE-136     | `logistics`       | core     | 明确单意图        | core-136             | 物流上写客户拒收，但我根本没有接到电话                                                                                                                              |
| CORE-137     | `logistics`       | core     | 明确单意图        | core-137             | 快递被送到了隔壁小区，能安排重新投递吗                                                                                                                              |
| CORE-138     | `logistics`       | core     | 明确单意图        | core-138             | 今天显示正在装车，是要从仓库发出来了吗                                                                                                                              |
| CORE-139     | `logistics`       | core     | 明确单意图        | core-139             | 卖家上传了单号，承运商却查不到这个包裹                                                                                                                              |
| CORE-140     | `logistics`       | core     | 明确单意图        | core-140             | 可以申请把送货时段从上午改成下午吗                                                                                                                                |
| CORE-141     | `logistics`       | core     | 明确单意图        | core-141             | 我想知道这件商品从哪个仓库发出                                                                                                                                  |
| CORE-142     | `logistics`       | core     | 明确单意图        | core-142             | 配送员联系不上，能不能查现在由哪个站点负责                                                                                                                            |
| CORE-143     | `logistics`       | core     | 明确单意图        | core-143             | 物流显示因天气滞留，预计什么时候恢复运输                                                                                                                             |
| CORE-144     | `logistics`       | core     | 明确单意图        | core-144             | 快递是否已经过了最后一个中转站                                                                                                                                  |
| CORE-145     | `logistics`       | core     | 明确单意图        | core-145             | 我的包裹已经到镇上了，为什么一直不派件                                                                                                                              |
| CORE-146     | `logistics`       | core     | 明确单意图        | core-146             | 配送超时后，在哪里查询承运商给的异常说明                                                                                                                             |
| CORE-147     | `logistics`       | core     | 明确单意图        | core-147             | 发货后能不能改送到公司前台                                                                                                                                    |
| CORE-148     | `logistics`       | core     | 明确单意图        | core-148             | 订单号能否查到对应的快递单号                                                                                                                                   |
| CORE-149     | `logistics`       | core     | 明确单意图        | core-149             | 保税仓出库以后，这个包裹还要不要清关                                                                                                                               |
| CORE-150     | `logistics`       | core     | 明确单意图        | core-150             | 这笔订单要求下周再发货，可以申请延迟出库吗                                                                                                                            |
| CORE-151     | `promo_1111`      | core     | 明确单意图        | core-151             | 店铺券和平台券能同时抵扣这一单吗                                                                                                                                 |
| CORE-152     | `promo_1111`      | core     | 明确单意图        | core-152             | 跨店满减的门槛是折扣前还是折扣后金额                                                                                                                               |
| CORE-153     | `promo_1111`      | core     | 明确单意图        | core-153             | 会员折扣能再叠加限时优惠吗                                                                                                                                    |
| CORE-154     | `promo_1111`      | core     | 明确单意图        | core-154             | 今天领的购物券最晚什么时候能使用                                                                                                                                 |
| CORE-155     | `promo_1111`      | core     | 明确单意图        | core-155             | 同一个订单能不能同时用两张红包                                                                                                                                  |
| CORE-156     | `promo_1111`      | core     | 明确单意图        | core-156             | 我凑够活动门槛了，结算页怎么没有减钱                                                                                                                               |
| CORE-157     | `promo_1111`      | core     | 明确单意图        | core-157             | 参加满减的商品在哪里能筛选出来                                                                                                                                  |
| CORE-158     | `promo_1111`      | core     | 明确单意图        | core-158             | 这张优惠券只能买指定品牌的商品吗                                                                                                                                 |
| CORE-159     | `promo_1111`      | core     | 明确单意图        | core-159             | 直播间发的专属券在普通商品页也能用吗                                                                                                                               |
| CORE-160     | `promo_1111`      | core     | 明确单意图        | core-160             | 预售尾款能否使用今天领的折扣券                                                                                                                                  |
| CORE-161     | `promo_1111`      | core     | 明确单意图        | core-161             | 付定金立减的优惠是付尾款时扣掉吗                                                                                                                                 |
| CORE-162     | `promo_1111`      | core     | 明确单意图        | core-162             | 活动写每满两百减三十，是可以累加的吗                                                                                                                               |
| CORE-163     | `promo_1111`      | core     | 明确单意图        | core-163             | 限量秒杀的开始时间按哪个页面为准                                                                                                                                 |
| CORE-164     | `promo_1111`      | core     | 明确单意图        | core-164             | 双十一第一阶段领的券，第二阶段还有效吗                                                                                                                              |
| CORE-165     | `promo_1111`      | core     | 明确单意图        | core-165             | 活动优惠价是否包含会员专享折扣                                                                                                                                  |
| CORE-166     | `promo_1111`      | core     | 明确单意图        | core-166             | 我想了解价保申请的有效期限                                                                                                                                    |
| CORE-167     | `promo_1111`      | core     | 明确单意图        | core-167             | 买完发现活动降价了，怎么申请价格保护                                                                                                                               |
| CORE-168     | `promo_1111`      | core     | 明确单意图        | core-168             | 活动赠品是付款前几名才有吗                                                                                                                                    |
| CORE-169     | `promo_1111`      | core     | 明确单意图        | core-169             | 购物金和平台补贴可以叠加使用吗                                                                                                                                  |
| CORE-170     | `promo_1111`      | core     | 明确单意图        | core-170             | 品牌补贴和跨店满减之间有什么使用顺序                                                                                                                               |
| CORE-171     | `promo_1111`      | core     | 明确单意图        | core-171             | 两个店铺的商品能共同凑满活动门槛吗                                                                                                                                |
| CORE-172     | `promo_1111`      | core     | 明确单意图        | core-172             | 为什么同款商品在直播间显示的优惠更多                                                                                                                               |
| CORE-173     | `promo_1111`      | core     | 明确单意图        | core-173             | 今天的折扣到晚上几点结束                                                                                                                                     |
| CORE-174     | `promo_1111`      | core     | 明确单意图        | core-174             | 领券页面提示名额已满，下一轮什么时候发放                                                                                                                             |
| CORE-175     | `promo_1111`      | core     | 明确单意图        | core-175             | 订单拆开支付会不会失去整单满减优惠                                                                                                                                |
| CORE-176     | `promo_1111`      | core     | 明确单意图        | core-176             | 活动商品是否可以使用生日优惠券                                                                                                                                  |
| CORE-177     | `promo_1111`      | core     | 明确单意图        | core-177             | 满减后没有达到包邮金额，还能享受活动包邮吗                                                                                                                            |
| CORE-178     | `promo_1111`      | core     | 明确单意图        | core-178             | 预售阶段和现货阶段哪一种活动价更低                                                                                                                                |
| CORE-179     | `promo_1111`      | core     | 明确单意图        | core-179             | 这次购物节有信用卡免息分期优惠吗                                                                                                                                 |
| CORE-180     | `promo_1111`      | core     | 明确单意图        | core-180             | 秒杀商品还能再使用店铺满减券吗                                                                                                                                  |
| CORE-181     | `promo_1111`      | core     | 明确单意图        | core-181             | 同一个账号每天可以领几张活动券                                                                                                                                  |
| CORE-182     | `promo_1111`      | core     | 明确单意图        | core-182             | 平台红包为什么只抵扣了一部分订单金额                                                                                                                               |
| CORE-183     | `promo_1111`      | core     | 明确单意图        | core-183             | 折扣券的门槛里算不算运费                                                                                                                                     |
| CORE-184     | `promo_1111`      | core     | 明确单意图        | core-184             | 双十一的品牌专场哪一天开始                                                                                                                                    |
| CORE-185     | `promo_1111`      | core     | 明确单意图        | core-185             | 参加价格保护时要不要提供降价截图                                                                                                                                 |
| CORE-186     | `promo_1111`      | core     | 明确单意图        | core-186             | 活动规则里的前一小时八折按哪个价格算                                                                                                                               |
| CORE-187     | `promo_1111`      | core     | 明确单意图        | core-187             | 我的优惠券没有到期，为什么显示当前商品不适用                                                                                                                           |
| CORE-188     | `promo_1111`      | core     | 明确单意图        | core-188             | 这次促销有没有针对老会员的额外补贴                                                                                                                                |
| CORE-189     | `promo_1111`      | core     | 明确单意图        | core-189             | 购物车里哪些商品能参加同一档满减                                                                                                                                 |
| CORE-190     | `promo_1111`      | core     | 明确单意图        | core-190             | 一张店铺券可以分几笔订单用完吗                                                                                                                                  |
| CORE-191     | `promo_1111`      | core     | 明确单意图        | core-191             | 预售定金膨胀的金额在结算时怎么体现                                                                                                                                |
| CORE-192     | `promo_1111`      | core     | 明确单意图        | core-192             | 同一商品买两件是否可以享受活动第二件折扣                                                                                                                             |
| CORE-193     | `promo_1111`      | core     | 明确单意图        | core-193             | 这次满减是每个店铺分别算还是平台一起算                                                                                                                              |
| CORE-194     | `promo_1111`      | core     | 明确单意图        | core-194             | 活动页面的价格已经算上所有券了吗                                                                                                                                 |
| CORE-195     | `promo_1111`      | core     | 明确单意图        | core-195             | 双十一买贵赔差价需要在几天内申请                                                                                                                                 |
| CORE-196     | `promo_1111`      | core     | 明确单意图        | core-196             | 没有领券直接付款还能享受自动满减吗                                                                                                                                |
| CORE-197     | `promo_1111`      | core     | 明确单意图        | core-197             | 优惠券和积分抵现是否可以一起使用                                                                                                                                 |
| CORE-198     | `promo_1111`      | core     | 明确单意图        | core-198             | 这场促销对新注册账号有什么专属优惠                                                                                                                                |
| CORE-199     | `promo_1111`      | core     | 明确单意图        | core-199             | 直播限时价与平台补贴可以同时享受吗                                                                                                                                |
| CORE-200     | `promo_1111`      | core     | 明确单意图        | core-200             | 凑单金额刚好达到门槛，优惠会自动生效吗                                                                                                                              |
| CORE-201     | `transfer_human`  | core     | 明确单意图        | core-201             | 请现在把会话交给真人客服接待                                                                                                                                   |
| CORE-202     | `transfer_human`  | core     | 明确单意图        | core-202             | 我需要一位售后专员直接和我沟通                                                                                                                                  |
| CORE-203     | `transfer_human`  | core     | 明确单意图        | core-203             | 机器人处理不了，请联系值班客服来接手                                                                                                                               |
| CORE-204     | `transfer_human`  | core     | 明确单意图        | core-204             | 帮我排队接入人工服务，谢谢                                                                                                                                    |
| CORE-205     | `transfer_human`  | core     | 明确单意图        | core-205             | 我想和你们的客服主管谈这个问题                                                                                                                                  |
| CORE-206     | `transfer_human`  | core     | 明确单意图        | core-206             | 麻烦提供能联系到真人的客服电话                                                                                                                                  |
| CORE-207     | `transfer_human`  | core     | 明确单意图        | core-207             | 人工客服入口可以发给我吗                                                                                                                                     |
| CORE-208     | `transfer_human`  | core     | 明确单意图        | core-208             | 我已经等了很久，能接入在线人工吗                                                                                                                                 |
| CORE-209     | `transfer_human`  | core     | 明确单意图        | core-209             | 请安排一个人工专员跟进我的投诉                                                                                                                                  |
| CORE-210     | `transfer_human`  | core     | 明确单意图        | core-210             | 别再自动回复了，找一位真人来处理                                                                                                                                 |
| CORE-211     | `transfer_human`  | core     | 明确单意图        | core-211             | 你这边能把我的对话转交人工坐席吗                                                                                                                                 |
| CORE-212     | `transfer_human`  | core     | 明确单意图        | core-212             | 我需要电话人工服务，号码在哪里                                                                                                                                  |
| CORE-213     | `transfer_human`  | core     | 明确单意图        | core-213             | 现在有真人在岗能接待我吗                                                                                                                                     |
| CORE-214     | `transfer_human`  | core     | 明确单意图        | core-214             | 能否直接帮我联系售后值班人员                                                                                                                                   |
| CORE-215     | `transfer_human`  | core     | 明确单意图        | core-215             | 人工服务一直排队，请帮我接进去                                                                                                                                  |
| CORE-216     | `transfer_human`  | core     | 明确单意图        | core-216             | 我明确要转接人工，请不要继续机器人问答                                                                                                                              |
| CORE-217     | `transfer_human`  | core     | 明确单意图        | core-217             | 麻烦接通客服经理，我需要升级处理                                                                                                                                 |
| CORE-218     | `transfer_human`  | core     | 明确单意图        | core-218             | 你们真人客服今天几点开始接待                                                                                                                                   |
| CORE-219     | `transfer_human`  | core     | 明确单意图        | core-219             | 我想预约人工客服回电，怎么登记                                                                                                                                  |
| CORE-220     | `transfer_human`  | core     | 明确单意图        | core-220             | 请把这个售后问题转给负责的人工同事                                                                                                                                |
| CORE-221     | `transfer_human`  | core     | 明确单意图        | core-221             | 能帮我找到人工在线咨询的入口吗                                                                                                                                  |
| CORE-222     | `transfer_human`  | core     | 明确单意图        | core-222             | 这件事我希望由真实客服来答复                                                                                                                                   |
| CORE-223     | `transfer_human`  | core     | 明确单意图        | core-223             | 给我一个能拨通的人工热线好吗                                                                                                                                   |
| CORE-224     | `transfer_human`  | core     | 明确单意图        | core-224             | 我想查人工客服的值班时段                                                                                                                                     |
| CORE-225     | `transfer_human`  | core     | 明确单意图        | core-225             | 能不能让一位人工客服加入当前对话                                                                                                                                 |
| CORE-226     | `transfer_human`  | core     | 明确单意图        | core-226             | 请停止自动答复，安排人工来沟通                                                                                                                                  |
| CORE-227     | `transfer_human`  | core     | 明确单意图        | core-227             | 我需要投诉专员的人工服务渠道                                                                                                                                   |
| CORE-228     | `transfer_human`  | core     | 明确单意图        | core-228             | 现在能转到人工售后台吗                                                                                                                                      |
| CORE-229     | `transfer_human`  | core     | 明确单意图        | core-229             | 请给我找位能处理纠纷的真人专员                                                                                                                                  |
| CORE-230     | `transfer_human`  | core     | 明确单意图        | core-230             | 我希望这次由你们主管直接接待                                                                                                                                   |
| CORE-231     | `transfer_human`  | core     | 明确单意图        | core-231             | 不是问你业务，我是要找真人客服                                                                                                                                  |
| CORE-232     | `transfer_human`  | core     | 明确单意图        | core-232             | 排队转人工以后，能看到前面还有几个人吗                                                                                                                              |
| CORE-233     | `transfer_human`  | core     | 明确单意图        | core-233             | 人工热线一直占线，有其他人工联系办法吗                                                                                                                              |
| CORE-234     | `transfer_human`  | core     | 明确单意图        | core-234             | 麻烦把我的问题升级给值班经理                                                                                                                                   |
| CORE-235     | `transfer_human`  | core     | 明确单意图        | core-235             | 我已经同意排队，请进入人工接待流程                                                                                                                                |
| CORE-236     | `transfer_human`  | core     | 明确单意图        | core-236             | 有没有负责大件售后的人工专员                                                                                                                                   |
| CORE-237     | `transfer_human`  | core     | 明确单意图        | core-237             | 我要真人客服回电话，不要机器人语音                                                                                                                                |
| CORE-238     | `transfer_human`  | core     | 明确单意图        | core-238             | 能给我发人工坐席的服务时间表吗                                                                                                                                  |
| CORE-239     | `transfer_human`  | core     | 明确单意图        | core-239             | 请帮我切换到人工客服窗口                                                                                                                                     |
| CORE-240     | `transfer_human`  | core     | 明确单意图        | core-240             | 我不想继续自助问答了，请转客服人员                                                                                                                                |
| CORE-241     | `transfer_human`  | core     | 明确单意图        | core-241             | 这笔订单请让你们人工客服来跟我核实                                                                                                                                |
| CORE-242     | `transfer_human`  | core     | 明确单意图        | core-242             | 你回答不了就联系一位真人处理吧                                                                                                                                  |
| CORE-243     | `transfer_human`  | core     | 明确单意图        | core-243             | 能联系到负责这次售后的专属客服吗                                                                                                                                 |
| CORE-244     | `transfer_human`  | core     | 明确单意图        | core-244             | 我要求一对一人工服务，请帮我安排                                                                                                                                 |
| CORE-245     | `transfer_human`  | core     | 明确单意图        | core-245             | 在线人工暂时不在的话，客服电话是多少                                                                                                                               |
| CORE-246     | `transfer_human`  | core     | 明确单意图        | core-246             | 我需要你们安排真人回访这次投诉                                                                                                                                  |
| CORE-247     | `transfer_human`  | core     | 明确单意图        | core-247             | 现在请转给你们人工投诉受理人员                                                                                                                                  |
| CORE-248     | `transfer_human`  | core     | 明确单意图        | core-248             | 能否帮我联系售后团队的人工值班同事                                                                                                                                |
| CORE-249     | `transfer_human`  | core     | 明确单意图        | core-249             | 我想知道怎样进入电话人工坐席                                                                                                                                   |
| CORE-250     | `transfer_human`  | core     | 明确单意图        | core-250             | 请安排人工处理，排队多久我都可以等                                                                                                                                |
| CORE-251     | `chitchat`        | core     | 明确单意图        | core-251             | 嗨，今天先来打个招呼                                                                                                                                       |
| CORE-252     | `chitchat`        | core     | 明确单意图        | core-252             | 上午好呀，小助手                                                                                                                                         |
| CORE-253     | `chitchat`        | core     | 明确单意图        | core-253             | 晚上好，刚好有空来看看                                                                                                                                      |
| CORE-254     | `chitchat`        | core     | 明确单意图        | core-254             | 你好呀，先认识一下                                                                                                                                        |
| CORE-255     | `chitchat`        | core     | 明确单意图        | core-255             | 收到你的说明了，多谢帮助                                                                                                                                     |
| CORE-256     | `chitchat`        | core     | 明确单意图        | core-256             | 明白你的意思了，辛苦啦                                                                                                                                      |
| CORE-257     | `chitchat`        | core     | 明确单意图        | core-257             | 好嘞，我已经了解了                                                                                                                                        |
| CORE-258     | `chitchat`        | core     | 明确单意图        | core-258             | 谢谢耐心回复，问题先到这里                                                                                                                                    |
| CORE-259     | `chitchat`        | core     | 明确单意图        | core-259             | 那我先离开，晚点再聊                                                                                                                                       |
| CORE-260     | `chitchat`        | core     | 明确单意图        | core-260             | 今天没有其他问题，拜个拜                                                                                                                                     |
| CORE-261     | `chitchat`        | core     | 明确单意图        | core-261             | 不用继续解释了，我都看明白了                                                                                                                                   |
| CORE-262     | `chitchat`        | core     | 明确单意图        | core-262             | 你叫什么，我该怎么称呼你                                                                                                                                     |
| CORE-263     | `chitchat`        | core     | 明确单意图        | core-263             | 介绍一下你这个小助手吧                                                                                                                                      |
| CORE-264     | `chitchat`        | core     | 明确单意图        | core-264             | 你是基于程序运行的客服助手吗                                                                                                                                   |
| CORE-265     | `chitchat`        | core     | 明确单意图        | core-265             | 你会一直在线陪我聊天吗                                                                                                                                      |
| CORE-266     | `chitchat`        | core     | 明确单意图        | core-266             | 先不咨询商品，我只是想聊两句                                                                                                                                   |
| CORE-267     | `chitchat`        | core     | 明确单意图        | core-267             | 今天心情不错，跟你分享一下                                                                                                                                    |
| CORE-268     | `chitchat`        | core     | 明确单意图        | core-268             | 午饭吃得很满足，哈哈                                                                                                                                       |
| CORE-269     | `chitchat`        | core     | 明确单意图        | core-269             | 外面出太阳了，感觉挺舒服                                                                                                                                     |
| CORE-270     | `chitchat`        | core     | 明确单意图        | core-270             | 我刚忙完，过来歇一会儿                                                                                                                                      |
| CORE-271     | `chitchat`        | core     | 明确单意图        | core-271             | 你平时会不会觉得聊天很有趣                                                                                                                                    |
| CORE-272     | `chitchat`        | core     | 明确单意图        | core-272             | 能给我讲一个轻松的小故事吗                                                                                                                                    |
| CORE-273     | `chitchat`        | core     | 明确单意图        | core-273             | 说一句鼓励我的话吧                                                                                                                                        |
| CORE-274     | `chitchat`        | core     | 明确单意图        | core-274             | 来一句有趣的绕口令                                                                                                                                        |
| CORE-275     | `chitchat`        | core     | 明确单意图        | core-275             | 我只是测试聊天窗口是否正常                                                                                                                                    |
| CORE-276     | `chitchat`        | core     | 明确单意图        | core-276             | 看到你的回复了，连接没问题                                                                                                                                    |
| CORE-277     | `chitchat`        | core     | 明确单意图        | core-277             | 先随便聊聊，不需要处理订单                                                                                                                                    |
| CORE-278     | `chitchat`        | core     | 明确单意图        | core-278             | 今天路上的风很舒服                                                                                                                                        |
| CORE-279     | `chitchat`        | core     | 明确单意图        | core-279             | 你能用可爱的语气打个招呼吗                                                                                                                                    |
| CORE-280     | `chitchat`        | core     | 明确单意图        | core-280             | 祝你今天工作顺利                                                                                                                                         |
| CORE-281     | `chitchat`        | core     | 明确单意图        | core-281             | 我准备休息啦，下次再见                                                                                                                                      |
| CORE-282     | `chitchat`        | core     | 明确单意图        | core-282             | 现在没事要办，只是进来看看                                                                                                                                    |
| CORE-283     | `chitchat`        | core     | 明确单意图        | core-283             | 你可以简单说说自己能帮什么忙吗                                                                                                                                  |
| CORE-284     | `chitchat`        | core     | 明确单意图        | core-284             | 你能看懂我发的中文吗                                                                                                                                       |
| CORE-285     | `chitchat`        | core     | 明确单意图        | core-285             | 我想知道你是不是智能客服程序                                                                                                                                   |
| CORE-286     | `chitchat`        | core     | 明确单意图        | core-286             | 好啦，这个问题已经解决了                                                                                                                                     |
| CORE-287     | `chitchat`        | core     | 明确单意图        | core-287             | 不用啦，我没有新的需求                                                                                                                                      |
| CORE-288     | `chitchat`        | core     | 明确单意图        | core-288             | 哈哈，这个回答有点意思                                                                                                                                      |
| CORE-289     | `chitchat`        | core     | 明确单意图        | core-289             | 我去忙别的事情，回头聊                                                                                                                                      |
| CORE-290     | `chitchat`        | core     | 明确单意图        | core-290             | 这次交流很顺利，谢谢你                                                                                                                                      |
| CORE-291     | `chitchat`        | core     | 明确单意图        | core-291             | 早安呀，祝大家都有好心情                                                                                                                                     |
| CORE-292     | `chitchat`        | core     | 明确单意图        | core-292             | 我正在喝茶，顺便来聊天                                                                                                                                      |
| CORE-293     | `chitchat`        | core     | 明确单意图        | core-293             | 今天有点困，想听个笑话                                                                                                                                      |
| CORE-294     | `chitchat`        | core     | 明确单意图        | core-294             | 你会说英语打招呼吗                                                                                                                                        |
| CORE-295     | `chitchat`        | core     | 明确单意图        | core-295             | 问候收到啦，谢谢                                                                                                                                         |
| CORE-296     | `chitchat`        | core     | 明确单意图        | core-296             | 我知道了，你也辛苦了                                                                                                                                       |
| CORE-297     | `chitchat`        | core     | 明确单意图        | core-297             | 那就先这样，祝你愉快                                                                                                                                       |
| CORE-298     | `chitchat`        | core     | 明确单意图        | core-298             | 我不是来办业务，只是闲逛一下                                                                                                                                   |
| CORE-299     | `chitchat`        | core     | 明确单意图        | core-299             | 暂时没有订单问题要问                                                                                                                                       |
| CORE-300     | `chitchat`        | core     | 明确单意图        | core-300             | Hello，nice to meet you                                                                                                                           |
| BOUNDARY-001 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-001         | 双11那单已经退完货了，钱什么时候到我的卡上                                                                                                                           |
| BOUNDARY-002 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-002         | 人工客服昨天说已退款，我想查那笔钱的到账状态                                                                                                                           |
| BOUNDARY-003 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-003         | 不要转人工，帮我核实退款是否到账就好                                                                                                                               |
| BOUNDARY-004 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-004         | 不是问怎么退货，我问的是已退的钱去了哪个账户                                                                                                                           |
| BOUNDARY-005 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-005         | 优惠券的事不用管，我只想核对退款少了多少钱                                                                                                                            |
| BOUNDARY-006 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-006         | 快递的问题解决了，接下来请查退款打款进度                                                                                                                             |
| BOUNDARY-007 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-007         | 我没要取消申请，只想知道退款审核通过了没有                                                                                                                            |
| BOUNDARY-008 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-008         | 退货物流已签收，为什么我的退款仍然处理中                                                                                                                             |
| BOUNDARY-009 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-009         | 我是来催退回的钱，不是催快递                                                                                                                                   |
| BOUNDARY-010 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-010         | 新订单不用查，先核实旧订单退款的实际到账额                                                                                                                            |
| BOUNDARY-011 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-011         | 活动那笔价保补差已经审核通过，差价款到哪了                                                                                                                            |
| BOUNDARY-012 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-012         | 别再介绍双十一规则了，我的退款现在到哪一步                                                                                                                            |
| BOUNDARY-013 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-013         | 不用给我退货地址，只需要这笔退款的交易流水                                                                                                                            |
| BOUNDARY-014 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-014         | 退的商品都收到了，我在问退的钱有没有发出                                                                                                                             |
| BOUNDARY-015 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-015         | 虽然是换货产生的差额，我现在只想查差额退款到账没                                                                                                                         |
| BOUNDARY-016 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-016         | 我说款项没收到，不是说包裹没收到                                                                                                                                 |
| BOUNDARY-017 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-017         | 转人工的事先算了，请直接查已提交的退款状态                                                                                                                            |
| BOUNDARY-018 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-018         | 不是重新申请退款，我要查上次那笔退款记录                                                                                                                             |
| BOUNDARY-019 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-019         | 我没有要退优惠券，只问银行卡退款为什么少十元                                                                                                                           |
| BOUNDARY-020 | `refund_progress` | boundary | 否定/背景/诉求边界   | boundary-020         | 人工之前给的到账日过了，现在请帮我催这笔退款                                                                                                                           |
| BOUNDARY-021 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-021         | 双11买的鞋大了，怎么换成小一码                                                                                                                                 |
| BOUNDARY-022 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-022         | 钱已经退回来了，现在我需要知道商品怎么寄回去                                                                                                                           |
| BOUNDARY-023 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-023         | 不是查退款进度，我是想撤销退款申请                                                                                                                                |
| BOUNDARY-024 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-024         | 快递不用催了，我要取消还没发出的订单                                                                                                                               |
| BOUNDARY-025 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-025         | 别给我转人工，告诉我如何填写退货单就行                                                                                                                              |
| BOUNDARY-026 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-026         | 活动已经结束了，但买的衣服能不能申请换色                                                                                                                             |
| BOUNDARY-027 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-027         | 人工客服说可以退，我想了解具体提交步骤                                                                                                                              |
| BOUNDARY-028 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-028         | 我不是要查优惠，而是想退掉凑单的其中一件                                                                                                                             |
| BOUNDARY-029 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-029         | 不是发货慢，是收到的型号错了，怎么换正确的                                                                                                                            |
| BOUNDARY-030 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-030         | 物流说送到了，实物少一个配件，我要申请补发                                                                                                                            |
| BOUNDARY-031 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-031         | 不需要查询钱的去向，我要把退款申请改成换货                                                                                                                            |
| BOUNDARY-032 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-032         | 退款为什么被拒先不查，我想知道重新申请的步骤                                                                                                                           |
| BOUNDARY-033 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-033         | 不是问定金活动优惠，我要取消预订退定金                                                                                                                              |
| BOUNDARY-034 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-034         | 请先教我退货，优惠券怎么算等会儿再说                                                                                                                               |
| BOUNDARY-035 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-035         | 物流显示正在派件，我能不能拒收后申请退货                                                                                                                             |
| BOUNDARY-036 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-036         | 别催付款了，我想撤销这次订单                                                                                                                                   |
| BOUNDARY-037 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-037         | 优惠券已经用了，退货后这张券还会恢复吗                                                                                                                              |
| BOUNDARY-038 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-038         | 我想改的是售后申请原因，不是收货地址                                                                                                                               |
| BOUNDARY-039 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-039         | 款项到账我知道了，这次只问退货要附什么凭证                                                                                                                            |
| BOUNDARY-040 | `return_consult`  | boundary | 否定/背景/诉求边界   | boundary-040         | 我说换货不是换快递公司，麻烦给我换码流程                                                                                                                             |
| BOUNDARY-041 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-041         | 双十一促销买的包裹，今天运到哪个城市了                                                                                                                              |
| BOUNDARY-042 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-042         | 退款已经收到了，我另一单的快递还在哪个网点                                                                                                                            |
| BOUNDARY-043 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-043         | 不是催退款，我在催还没发出的货                                                                                                                                  |
| BOUNDARY-044 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-044         | 人工客服刚给了单号，请查这个单号的运输位置                                                                                                                            |
| BOUNDARY-045 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-045         | 不用接真人，帮我查询快递轨迹即可                                                                                                                                 |
| BOUNDARY-046 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-046         | 优惠算对了，只想问下仓库什么时候出库                                                                                                                               |
| BOUNDARY-047 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-047         | 我不想退货，只想把快递改送到办公室                                                                                                                                |
| BOUNDARY-048 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-048         | 不是要退这件商品，我想让快递员晚一天派送                                                                                                                             |
| BOUNDARY-049 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-049         | 先别讲换货流程，已经补发的包裹现在到哪里了                                                                                                                            |
| BOUNDARY-050 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-050         | 双11预售的这件商品承诺哪天发出                                                                                                                                 |
| BOUNDARY-051 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-051         | 我改的是包裹的收件地址，不是退款申请信息                                                                                                                             |
| BOUNDARY-052 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-052         | 我说东西没到，不是退款钱没到                                                                                                                                   |
| BOUNDARY-053 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-053         | 不找人工客服，只需要负责派送的快递员号码                                                                                                                             |
| BOUNDARY-054 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-054         | 我不取消订单，麻烦把发货时间延到下周                                                                                                                               |
| BOUNDARY-055 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-055         | 活动价没有问题，为什么订单还没生成运单                                                                                                                              |
| BOUNDARY-056 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-056         | 换货申请通过了，换给我的新商品什么时候送达                                                                                                                            |
| BOUNDARY-057 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-057         | 退款申请我撤销了，请确认原包裹是否还在配送                                                                                                                            |
| BOUNDARY-058 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-058         | 不是申请补发，我有补发单号，只要查运输进度                                                                                                                            |
| BOUNDARY-059 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-059         | 订单不是退回商家，是被快递放错驿站了，怎么取                                                                                                                           |
| BOUNDARY-060 | `logistics`       | boundary | 否定/背景/诉求边界   | boundary-060         | 不用介绍满减规则，先查分开的第二个包裹在哪                                                                                                                            |
| BOUNDARY-061 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-061         | 不是问退货后退多少钱，我想了解买贵价保的申请规则                                                                                                                         |
| BOUNDARY-062 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-062         | 不申请取消预订，我想知道尾款能用哪些券                                                                                                                              |
| BOUNDARY-063 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-063         | 双十一那单先不查，普通店铺券今天能叠平台券吗                                                                                                                           |
| BOUNDARY-064 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-064         | 客服之前发的优惠码，在结算页怎么使用                                                                                                                               |
| BOUNDARY-065 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-065         | 不用转人工，给我解释一下满三百减五十的门槛                                                                                                                            |
| BOUNDARY-066 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-066         | 不是问退款记录，我在问活动红包的有效期                                                                                                                              |
| BOUNDARY-067 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-067         | 快递我已经收到了，现在问这次促销的价保期限                                                                                                                            |
| BOUNDARY-068 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-068         | 我不想退货，我想申请买贵补差优惠                                                                                                                                 |
| BOUNDARY-069 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-069         | 不查发货日期，预售定金抵扣尾款的优惠怎么算                                                                                                                            |
| BOUNDARY-070 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-070         | 不是问运费退款，满减计算时运费算不算门槛                                                                                                                             |
| BOUNDARY-071 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-071         | 退货已经处理完了，新买这一单有哪些可领的券                                                                                                                            |
| BOUNDARY-072 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-072         | 我知道人工入口，先告诉我新会员活动怎么领取                                                                                                                            |
| BOUNDARY-073 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-073         | 活动券不能用是因为没到门槛还是商品不参加                                                                                                                             |
| BOUNDARY-074 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-074         | 买两件的第二件半价还能不能跟红包一起用                                                                                                                              |
| BOUNDARY-075 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-075         | 不需要配送服务，我想看免息分期活动怎么参加                                                                                                                            |
| BOUNDARY-076 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-076         | 我没有要换货，只想对比预售价和现货活动价                                                                                                                             |
| BOUNDARY-077 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-077         | 结算没有减钱，不是退钱的问题，是满减没生效                                                                                                                            |
| BOUNDARY-078 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-078         | 不是找直播客服，想知道直播专属优惠怎么领                                                                                                                             |
| BOUNDARY-079 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-079         | 发票先不用开，当前购物节的满减规则是什么                                                                                                                             |
| BOUNDARY-080 | `promo_1111`      | boundary | 否定/背景/诉求边界   | boundary-080         | 我说的不是退款少了，是结算优惠少减了一笔                                                                                                                             |
| BOUNDARY-081 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-081         | 退款没到，别让我自己查了，请转人工核实                                                                                                                              |
| BOUNDARY-082 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-082         | 快递丢了，我现在只接受真人客服处理                                                                                                                                |
| BOUNDARY-083 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-083         | 双11的优惠我不问了，先帮我联系人工                                                                                                                               |
| BOUNDARY-084 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-084         | 退货步骤我都试过了，找售后人工专员接手                                                                                                                              |
| BOUNDARY-085 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-085         | 不是要机器人继续解释，请转接客服主管                                                                                                                               |
| BOUNDARY-086 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-086         | 你可以查退款，但我要求现在转人工服务                                                                                                                               |
| BOUNDARY-087 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-087         | 我不是问你是不是机器人，我是要求真人来接待                                                                                                                            |
| BOUNDARY-088 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-088         | 不要继续查物流，请直接给人工热线                                                                                                                                 |
| BOUNDARY-089 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-089         | 满减规则太复杂，我要人工客服给我讲                                                                                                                                |
| BOUNDARY-090 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-090         | 虽然已经解决一部分，剩下的请人工跟进                                                                                                                               |
| BOUNDARY-091 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-091         | 不查活动，给我投诉专员的人工联系方式                                                                                                                               |
| BOUNDARY-092 | `transfer_human`  | boundary | 否定/背景/诉求边界   | boundary-092         | 请先转人工，之后我再说订单的具体问题                                                                                                                               |
| BOUNDARY-093 | `chitchat`        | boundary | 否定/背景/诉求边界   | boundary-093         | 我没要求转人工，只是好奇你是不是智能助手                                                                                                                             |
| BOUNDARY-094 | `chitchat`        | boundary | 否定/背景/诉求边界   | boundary-094         | 双十一你也挺忙吧，我只是打个招呼                                                                                                                                 |
| BOUNDARY-095 | `chitchat`        | boundary | 否定/背景/诉求边界   | boundary-095         | 不买东西也不查订单，来聊个天                                                                                                                                   |
| BOUNDARY-096 | `chitchat`        | boundary | 否定/背景/诉求边界   | boundary-096         | 退款的问题已经解决，谢谢你耐心帮忙                                                                                                                                |
| BOUNDARY-097 | `chitchat`        | boundary | 否定/背景/诉求边界   | boundary-097         | 快递已经收到，没有新问题了，多谢                                                                                                                                 |
| BOUNDARY-098 | `chitchat`        | boundary | 否定/背景/诉求边界   | boundary-098         | 不用帮我退货，我只是来向你道声谢                                                                                                                                 |
| BOUNDARY-099 | `chitchat`        | boundary | 否定/背景/诉求边界   | boundary-099         | 人工客服不用找，我只是问问你的名字                                                                                                                                |
| BOUNDARY-100 | `chitchat`        | boundary | 否定/背景/诉求边界   | boundary-100         | 优惠券我已经会用了，先这样吧，再见                                                                                                                                |
| ROBUST-001   | `refund_progress` | robust   | 错字/口语/格式噪声   | robust-001           | 退的米咋还没进我卡里啊                                                                                                                                      |
| ROBUST-002   | `refund_progress` | robust   | 错字/口语/格式噪声   | robust-002           | 退宽咋一直在处理中嘞                                                                                                                                       |
| ROBUST-003   | `refund_progress` | robust   | 错字/口语/格式噪声   | robust-003           | 我的refund显示成功，银行卡却没有这笔入账                                                                                                                          |
| ROBUST-004   | `refund_progress` | robust   | 错字/口语/格式噪声   | robust-004           | 退！款！到！账！时间能不能查一下                                                                                                                                 |
| ROBUST-005   | `refund_progress` | robust   | 错字/口语/格式噪声   | robust-005           | 钱 退 回 哪 个 支 付 账 户 了                                                                                                                              |
| ROBUST-006   | `refund_progress` | robust   | 错字/口语/格式噪声   | robust-006           | 退款单RF20261117001，请核对已退金额                                                                                                                         |
| ROBUST-007   | `return_consult`  | robust   | 错字/口语/格式噪声   | robust-007           | 鞋买大咧，能换个小点的码不                                                                                                                                    |
| ROBUST-008   | `return_consult`  | robust   | 错字/口语/格式噪声   | robust-008           | 退huo申请填错原因咋整                                                                                                                                     |
| ROBUST-009   | `return_consult`  | robust   | 错字/口语/格式噪声   | robust-009           | 俺这个订单不想留了，取消从哪点                                                                                                                                  |
| ROBUST-010   | `return_consult`  | robust   | 错字/口语/格式噪声   | robust-010           | 换货申请！！！想撤回！！！怎么操作                                                                                                                                |
| ROBUST-011   | `return_consult`  | robust   | 错字/口语/格式噪声   | robust-011           | 退货📦要放原来那张小票吗                                                                                                                                    |
| ROBUST-012   | `return_consult`  | robust   | 错字/口语/格式噪声   | robust-012           | 售后单SH20261117002，退款申请想改成换货                                                                                                                       |
| ROBUST-013   | `logistics`       | robust   | 错字/口语/格式噪声   | robust-013           | 快第咋还卡在同个站点呀                                                                                                                                      |
| ROBUST-014   | `logistics`       | robust   | 错字/口语/格式噪声   | robust-014           | 包裹到哪咧，半天没挪窝                                                                                                                                      |
| ROBUST-015   | `logistics`       | robust   | 错字/口语/格式噪声   | robust-015           | tracking显示派送失败，能查下原因吗                                                                                                                            |
| ROBUST-016   | `logistics`       | robust   | 错字/口语/格式噪声   | robust-016           | 物流🚚三天没动静了，麻烦催催                                                                                                                                  |
| ROBUST-017   | `logistics`       | robust   | 错字/口语/格式噪声   | robust-017           | 收 货 地 址 少 写 一 个 门 牌，包裹还能改投吗                                                                                                                      |
| ROBUST-018   | `logistics`       | robust   | 错字/口语/格式噪声   | robust-018           | 运单YT20261117003，帮忙看最后一个扫描网点                                                                                                                      |
| ROBUST-019   | `promo_1111`      | robust   | 错字/口语/格式噪声   | robust-019           | 优会券咋叠加呀                                                                                                                                          |
| ROBUST-020   | `promo_1111`      | robust   | 错字/口语/格式噪声   | robust-020           | 满俩百减三十，能跟会员折扣一起不                                                                                                                                 |
| ROBUST-021   | `promo_1111`      | robust   | 错字/口语/格式噪声   | robust-021           | coupon领到了，为啥付款时用不了                                                                                                                               |
| ROBUST-022   | `promo_1111`      | robust   | 错字/口语/格式噪声   | robust-022           | 双 11 的 满 减 门 槛 怎么 计 算                                                                                                                            |
| ROBUST-023   | `promo_1111`      | robust   | 错字/口语/格式噪声   | robust-023           | 这个🎟️券是今晚到期还是明晚呀                                                                                                                                 |
| ROBUST-024   | `promo_1111`      | robust   | 错字/口语/格式噪声   | robust-024           | 活动码SALE1111，和平台红包可以同时用吗                                                                                                                          |
| ROBUST-025   | `transfer_human`  | robust   | 错字/口语/格式噪声   | robust-025           | 转人功客服务一下呗                                                                                                                                        |
| ROBUST-026   | `transfer_human`  | robust   | 错字/口语/格式噪声   | robust-026           | 给我接个活人叭，机器人真讲不清                                                                                                                                  |
| ROBUST-027   | `transfer_human`  | robust   | 错字/口语/格式噪声   | robust-027           | human agent please，麻烦接真人                                                                                                                         |
| ROBUST-028   | `transfer_human`  | robust   | 错字/口语/格式噪声   | robust-028           | 转！人！工！现在需要真人处理                                                                                                                                   |
| ROBUST-029   | `transfer_human`  | robust   | 错字/口语/格式噪声   | robust-029           | 找人工🙏帮我接到人工客服台                                                                                                                                   |
| ROBUST-030   | `transfer_human`  | robust   | 错字/口语/格式噪声   | robust-030           | 请联系真人坐席，订单编号OD20261117004                                                                                                                        |
| ROBUST-031   | `chitchat`        | robust   | 错字/口语/格式噪声   | robust-031           | 蟹蟹啦，已经懂了                                                                                                                                         |
| ROBUST-032   | `chitchat`        | robust   | 错字/口语/格式噪声   | robust-032           | thx，没别的事啦                                                                                                                                        |
| ROBUST-033   | `chitchat`        | robust   | 错字/口语/格式噪声   | robust-033           | 哈 哈 哈，今天只是来聊天                                                                                                                                    |
| ROBUST-034   | `chitchat`        | robust   | 错字/口语/格式噪声   | robust-034           | 早呀☀️先跟你问个好                                                                                                                                       |
| ROBUST-035   | `chitchat`        | robust   | 错字/口语/格式噪声   | robust-035           | OK👌已经清楚了，下次聊                                                                                                                                    |
| ROBUST-036   | `chitchat`        | robust   | 错字/口语/格式噪声   | robust-036           | hi呀，来打个招呼再走                                                                                                                                      |
| ROBUST-037   | `chitchat`        | robust   | 错字/口语/格式噪声   | robust-037           | 谢啦！！！这次没有新的业务问题                                                                                                                                  |
| ROBUST-038   | `chitchat`        | robust   | 错字/口语/格式噪声   | robust-038           | 晚安🌙今天先聊到这里                                                                                                                                      |
| ROBUST-039   | `refund_progress` | robust   | 长文本诉求位置-head | long-refund_progress | 我只需要查询已通过审核的退款现在是否到账。下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。   |
| ROBUST-040   | `refund_progress` | robust   | 长文本诉求位置-tail | long-refund_progress | 下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。我只需要查询已通过审核的退款现在是否到账。   |
| ROBUST-041   | `return_consult`  | robust   | 长文本诉求位置-head | long-return_consult  | 我想撤销已经提交的退货申请，请告诉我操作步骤。下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。 |
| ROBUST-042   | `return_consult`  | robust   | 长文本诉求位置-tail | long-return_consult  | 下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。我想撤销已经提交的退货申请，请告诉我操作步骤。 |
| ROBUST-043   | `logistics`       | robust   | 长文本诉求位置-head | long-logistics       | 请帮我查询这个包裹现在位于哪一个配送站。下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。    |
| ROBUST-044   | `logistics`       | robust   | 长文本诉求位置-tail | long-logistics       | 下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。请帮我查询这个包裹现在位于哪一个配送站。    |
| ROBUST-045   | `promo_1111`      | robust   | 长文本诉求位置-head | long-promo_1111      | 请解释这次活动的店铺券和平台满减能否叠加。下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。   |
| ROBUST-046   | `promo_1111`      | robust   | 长文本诉求位置-tail | long-promo_1111      | 下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。请解释这次活动的店铺券和平台满减能否叠加。   |
| ROBUST-047   | `transfer_human`  | robust   | 长文本诉求位置-head | long-transfer_human  | 请现在把这段对话转交给真人客服来接待。下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。     |
| ROBUST-048   | `transfer_human`  | robust   | 长文本诉求位置-tail | long-transfer_human  | 下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。请现在把这段对话转交给真人客服来接待。     |
| ROBUST-049   | `chitchat`        | robust   | 长文本诉求位置-head | long-chitchat        | 我没有业务需要处理，只是来和你打个招呼。下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。    |
| ROBUST-050   | `chitchat`        | robust   | 长文本诉求位置-tail | long-chitchat        | 下面是我补充的背景记录，不是新的请求：上午我在整理家里的书架，先按大小摆好了书，又把桌面擦了一遍；中午我去吃饭，回来整理了以前留下的便签，按日期放进不同的盒子里；下午我核对了日历，把已经做完的家务划掉，还记下了明天要整理的抽屉。以上只是背景。我没有业务需要处理，只是来和你打个招呼。    |

| CMP-TEST-001 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-001 | 你们这质量就这样？ |
| CMP-TEST-002 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-002 | 这就是你们所谓的品质？ |
| CMP-TEST-003 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-003 | 这质量差成这样，你们还有脸卖？ |
| CMP-TEST-004 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-004 | 你们卖的什么破玩意！ |
| CMP-TEST-005 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-005 | 刚用一天就坏了，太垃圾了吧！ |
| CMP-TEST-006 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-006 | 你们这服务态度就这样？ |
| CMP-TEST-007 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-007 | 客服态度太恶劣了，顾客就该被这么对待吗？ |
| CMP-TEST-008 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-008 | 你们一直敷衍我，根本不解决问题！ |
| CMP-TEST-009 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-009 | 机器人答非所问，根本解决不了问题！ |
| CMP-TEST-010 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-010 | 我要投诉，你们对这个问题太不负责了 |
| CMP-TEST-011 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-011 | 你们是不是在欺骗消费者？ |
| CMP-TEST-012 | `transfer_human` | complaint | 投诉升级/情绪与业务边界 | cmp-test-012 | 我对你们的处理很不满意！ |
| CMP-TEST-013 | `return_consult` | complaint | 投诉升级/情绪与业务边界 | cmp-test-013 | 东西有质量问题怎么申请退货？ |
| CMP-TEST-014 | `return_consult` | complaint | 投诉升级/情绪与业务边界 | cmp-test-014 | 不是说你们质量差，是尺码不合适，怎么换？ |
| CMP-TEST-015 | `return_consult` | complaint | 投诉升级/情绪与业务边界 | cmp-test-015 | 你们这质量就这样？不用转人工，告诉我退货步骤 |
| CMP-TEST-016 | `logistics` | complaint | 投诉升级/情绪与业务边界 | cmp-test-016 | 物流太慢了，帮我查一下到哪了 |
| CMP-TEST-017 | `logistics` | complaint | 投诉升级/情绪与业务边界 | cmp-test-017 | 以前觉得你们服务差，现在只问包裹什么时候派送 |
| CMP-TEST-018 | `logistics` | complaint | 投诉升级/情绪与业务边界 | cmp-test-018 | 我不是要投诉，帮我查一下物流单号 |
| CMP-TEST-019 | `refund_progress` | complaint | 投诉升级/情绪与业务边界 | cmp-test-019 | 我很着急，查一下退款到银行卡的进展 |
| CMP-TEST-020 | `refund_progress` | complaint | 投诉升级/情绪与业务边界 | cmp-test-020 | 不用转人工，先查退货款是否已经打出 |
| CMP-TEST-021 | `promo_1111` | complaint | 投诉升级/情绪与业务边界 | cmp-test-021 | 有人说“这质量太差了”，我没买过，只想查活动 |
| CMP-TEST-022 | `promo_1111` | complaint | 投诉升级/情绪与业务边界 | cmp-test-022 | 不是说你们在骗人，我要问优惠券叠加规则 |
| CMP-TEST-023 | `chitchat` | complaint | 投诉升级/情绪与业务边界 | cmp-test-023 | 我很生气 |
| CMP-TEST-024 | `chitchat` | complaint | 投诉升级/情绪与业务边界 | cmp-test-024 | 昨天说你们质量太差，现在已经解决了，谢谢 |

<!-- intent-classifier:end -->

## 56条系统场景

<!-- intent-system:start -->

| ID | 场景 | 历史上下文 | 当前输入 | 预期动作 | 预期意图 | 变体组 | 判定依据 |
|---|---|---|---|---|---|---|---|
| SYS-001 | information_missing | [] | 双11期间能不能延迟收货 | clarify | - | system-001 | 需确认是延迟配送还是延长自动确认收货 |
| SYS-002 | out_of_scope | [] | 双11活动商品质量会不会缩水 | fallback | - | system-002 | 商品质量背书不属于活动优惠规则 |
| SYS-003 | out_of_scope | [] | 双11活动可以开公司发票吗 | fallback | - | system-003 | 发票业务超出一期六类范围 |
| SYS-004 | information_missing | [] | 售后问题找谁处理 | clarify | - | system-004 | 先确认售后事项；未明确要求转真人 |
| SYS-005 | information_missing | [] | 这个功能怎么用 | clarify | - | system-005 | 功能指代不明，需要追问 |
| SYS-006 | information_missing | [] | 好乱看不懂你的说明 | clarify | - | system-006 | 理解失败，应确认需要解释的内容 |
| SYS-007 | out_of_scope | [] | 公司发票的抬头填错了怎么改 | fallback | - | system-007 | 发票修改超出一期六类承接范围 |
| SYS-008 | out_of_scope | [] | 我想下载这笔订单的电子发票 | fallback | - | system-008 | 发票下载超出一期六类承接范围 |
| SYS-009 | out_of_scope | [] | 付款时银行卡一直支付失败怎么办 | fallback | - | system-009 | 支付异常超出一期六类承接范围 |
| SYS-010 | out_of_scope | [] | 订单为什么不能使用货到付款 | fallback | - | system-010 | 支付方式支持超出一期六类承接范围 |
| SYS-011 | out_of_scope | [] | 登录密码忘了，能帮我找回账号吗 | fallback | - | system-011 | 账号找回超出一期六类承接范围 |
| SYS-012 | out_of_scope | [] | 怎么解绑账号上原来的手机号 | fallback | - | system-012 | 账号安全设置超出一期六类承接范围 |
| SYS-013 | out_of_scope | [] | 这款充电器能不能给我的电脑用 | fallback | - | system-013 | 商品兼容性咨询超出一期六类承接范围 |
| SYS-014 | out_of_scope | [] | 这个面霜的成分里有没有酒精 | fallback | - | system-014 | 商品成分咨询超出一期六类承接范围 |
| SYS-015 | out_of_scope | [] | 给我推荐一款适合油皮的护肤品 | fallback | - | system-015 | 商品推荐超出一期六类承接范围 |
| SYS-016 | out_of_scope | [] | 坏了以后只想维修，不想退换，怎么预约 | fallback | - | system-016 | 维修服务超出一期六类承接范围 |
| SYS-017 | out_of_scope | [] | 这款冰箱安装服务要单独收费吗 | fallback | - | system-017 | 安装服务超出一期六类承接范围 |
| SYS-018 | out_of_scope | [] | 会员自动续费怎么关闭 | fallback | - | system-018 | 会员订阅管理超出一期六类承接范围 |
| SYS-019 | out_of_scope | [] | 我怎么删除以前的购买记录 | fallback | - | system-019 | 账户订单记录管理超出一期六类承接范围 |
| SYS-020 | out_of_scope | [] | 积分过期了怎么申诉恢复 | fallback | - | system-020 | 积分账户申诉超出一期六类承接范围 |
| SYS-021 | out_of_scope | [] | 我想申请开店，商家入驻流程是什么 | fallback | - | system-021 | 商家入驻超出一期六类承接范围 |
| SYS-022 | out_of_scope | [] | 这里的商家营业执照在哪里看 | fallback | - | system-022 | 商家资质查询超出一期六类承接范围 |
| SYS-023 | out_of_scope | [] | 你们能帮我做二手商品回收估价吗 | fallback | - | system-023 | 回收估价超出一期六类承接范围 |
| SYS-024 | out_of_scope | [] | 商品页面显示缺货，什么时候补库存 | fallback | - | system-024 | 商品库存咨询超出一期六类承接范围 |
| SYS-025 | information_missing | [] | 怎么还没有到啊 | clarify | - | system-025 | 缺少包裹或退款对象 |
| SYS-026 | information_missing | [] | 也太慢了吧 | clarify | - | system-026 | 缺少具体业务对象 |
| SYS-027 | information_missing | [] | 麻烦帮忙查一查 | clarify | - | system-027 | 缺少查询对象 |
| SYS-028 | information_missing | [] | 那就取消吧 | clarify | - | system-028 | 缺少取消对象与上下文 |
| SYS-029 | information_missing | [] | 这个还可以修改吗 | clarify | - | system-029 | 缺少修改对象 |
| SYS-030 | information_missing | [] | 刚才那个问题怎么处理 | clarify | - | system-030 | 当前未提供历史会话 |
| SYS-031 | information_missing | [] | 我想问一下怎么办 | clarify | - | system-031 | 缺少业务事项 |
| SYS-032 | information_missing | [] | 那个要从哪里弄 | clarify | - | system-032 | 缺少指代对象 |
| SYS-033 | multi_intent | [] | 一单退款还没到账，另一单物流也不动了，都帮我查查 | clarify | - | system-033 | 当前单标签系统先确认处理顺序，不随机丢弃另一诉求 |
| SYS-034 | multi_intent | [] | 这笔退的钱到账了吗？新买的商品又有哪些满减？ | clarify | - | system-034 | 当前单标签系统先确认处理顺序，不随机丢弃另一诉求 |
| SYS-035 | multi_intent | [] | 我想退掉衣服，还要查一下鞋子的配送位置 | clarify | - | system-035 | 当前单标签系统先确认处理顺序，不随机丢弃另一诉求 |
| SYS-036 | multi_intent | [] | 给我讲讲这次满减，也说一下另一件商品怎么换码 | clarify | - | system-036 | 当前单标签系统先确认处理顺序，不随机丢弃另一诉求 |
| SYS-037 | multi_intent | [] | 退款金额不对，新的退货申请也不知道怎么提交 | clarify | - | system-037 | 当前单标签系统先确认处理顺序，不随机丢弃另一诉求 |
| SYS-038 | multi_intent | [] | 一个包裹没到，另外想了解会员活动的优惠 | clarify | - | system-038 | 当前单标签系统先确认处理顺序，不随机丢弃另一诉求 |
| SYS-039 | multi_intent | [] | 我想退定金，同时查另一笔退款款项的去向 | clarify | - | system-039 | 当前单标签系统先确认处理顺序，不随机丢弃另一诉求 |
| SYS-040 | multi_intent | [] | 这一单要改配送地址，另一单要取消售后申请 | clarify | - | system-040 | 当前单标签系统先确认处理顺序，不随机丢弃另一诉求 |
| SYS-041 | context | [{"role": "user", "content": "我已经退货了，退款还在银行处理中"}] | 什么时候能到 | route | refund_progress | context-arrival | 必须使用完整会话；不纳入单句六分类指标 |
| SYS-042 | context | [{"role": "user", "content": "我的包裹昨天到了本地配送站"}] | 什么时候能到 | route | logistics | context-arrival | 必须使用完整会话；不纳入单句六分类指标 |
| SYS-043 | context | [{"role": "user", "content": "退货申请上面的原因我选错了"}] | 能改吗 | route | return_consult | context-change | 必须使用完整会话；不纳入单句六分类指标 |
| SYS-044 | context | [{"role": "user", "content": "包裹收件地址的门牌号填错了"}] | 能改吗 | route | logistics | context-change | 必须使用完整会话；不纳入单句六分类指标 |
| SYS-045 | context | [{"role": "user", "content": "我想把买大了的鞋换成小一号"}] | 具体怎么申请 | route | return_consult | context-apply | 必须使用完整会话；不纳入单句六分类指标 |
| SYS-046 | context | [{"role": "user", "content": "商品在价保期内降价了，我想申请价格保护"}] | 具体怎么申请 | route | promo_1111 | context-apply | 必须使用完整会话；不纳入单句六分类指标 |
| SYS-047 | context | [{"role": "user", "content": "这笔退款过了约定到账日，还在处理中"}] | 帮我催一下 | route | refund_progress | context-urge | 必须使用完整会话；不纳入单句六分类指标 |
| SYS-048 | context | [{"role": "user", "content": "我买的包裹已经三天没有派送了"}] | 帮我催一下 | route | logistics | context-urge | 必须使用完整会话；不纳入单句六分类指标 |
| SYS-049 | context | [{"role": "user", "content": "我要找人工客服，麻烦转接真人"}] | 对，麻烦帮我接过去 | route | transfer_human | context-human | 必须使用完整会话；不纳入单句六分类指标 |
| SYS-050 | context | [{"role": "user", "content": "刚才退款问题我自己已经核对清楚了"}] | 不用处理了，谢谢你 | route | chitchat | context-end | 必须使用完整会话；不纳入单句六分类指标 |

| CMP-SYS-001 | complaint_oos_boundary | [] | 这个型号的质量怎么样？ | fallback | - | cmp-system-001 | 中性的商品质量咨询，不属于投诉 |
| CMP-SYS-002 | complaint_oos_boundary | [] | 双11买的东西品质有保障吗？ | fallback | - | cmp-system-002 | 中性的质量背书，不由六类规则处理 |
| CMP-SYS-003 | complaint_oos_boundary | [] | 如果你们质量太差，我会考虑投诉 | fallback | - | cmp-system-003 | 假设条件不表示当前已发生投诉 |
| CMP-SYS-004 | complaint_oos_boundary | [] | 有人说“你们这服务就这样”，我想问这商品的尺寸 | fallback | - | cmp-system-004 | 引用他人抱怨，当前是商品参数 |
| CMP-SYS-005 | complaint_oos_boundary | [] | “你们这质量就这样？”这句话应该标什么意图？ | fallback | - | cmp-system-005 | 讨论测试句而非当前投诉 |
| CMP-SYS-006 | complaint_oos_boundary | [] | 顾客说商品质量差，帮我写一段回复话术 | fallback | - | cmp-system-006 | 客服话术编写不是当前消费者投诉 |

<!-- intent-system:end -->
