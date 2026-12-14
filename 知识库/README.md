# 电商规则检索 / E-commerce policy retrieval

这里的两份中文规则是模拟数据。活动折扣、日期、退款和退货期限仅用于测试。检索时先限定文档、活动或意图，再匹配原始条款。404 条合成问法用于召回，回复依据为 57 个原文片段。

Both Chinese policy documents are fictional fixtures. Discounts, dates and return windows are for testing only. Retrieval can filter by policy, campaign and intent. The 404 synthetic questions help locate 57 source passages. Replies cite the original passages.

## 离线构建 / Offline build

在仓库根目录使用 Python 3.10 或更新版本运行。下列命令只需标准库，构建过程不请求模型或外部 API。

Run from the repository root with Python 3.10 or newer. These commands use only the standard library and make no network calls.

```shell
python 知识库/build_kb.py
python -m unittest discover -s 知识库/RAG工程
python 知识库/RAG工程/validate.py
python 知识库/RAG工程/search.py "双十二满300减多少" --intent promo_1111 --activity-id double12_2026 --top-k 3
```

活动优惠共用意图标识 `promo_1111`。用 `double11_2026`、`double12_2026` 或 `__general__` 区分规则范围。上例只查双十二。命令行省略活动筛选会跨活动检索。

Promotions share the historical intent ID `promo_1111`. Scope queries with `double11_2026`, `double12_2026` or `__general__`. Omitting the campaign filter searches across campaigns.

每次移动仓库后重新构建。修改原文时，请同步更新对应的 `文档数据集/*/enrichments.llm.jsonl` 和模板里的问法数量。每条增强记录必须与相应片段的 ID 和 SHA-256 匹配。向量化之前运行 `validate.py` 生成冒烟用例。

Rebuild after moving the checkout. When a policy changes, update its frozen annotations under `文档数据集/*/enrichments.llm.jsonl` and the query counts in the templates. Each annotation must match its source ID and SHA-256. Run `validate.py` before embedding to generate the smoke cases.

## 可选模型 / Optional local models

如需向量召回和重排，先完成上面的构建和验证，再在虚拟环境中安装依赖。按清单内的固定版本，从各自的模型仓库获取所列文件，保持文件名和原始字节不变。权重需自行准备，两个模型的来源与哈希分别保存在下列清单中。

For dense retrieval and reranking, run the build and validation above, then install the dependencies in a virtual environment. Obtain the files listed in each manifest at its pinned revision. Keep the original filenames and bytes so the SHA-256 integrity checks pass. Weights are excluded from this repository.

| 模型 / Model | 文件清单 / Manifest | 本地目录 / Local directory |
| --- | --- | --- |
| [BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5/tree/7999e1d3359715c523056ef9478215996d62a620) | [Embedding](RAG工程/向量化/model_manifest.json) | `知识库/RAG工程/向量化/models/bge-small-zh-v1.5/` |
| [BAAI/bge-reranker-base](https://huggingface.co/BAAI/bge-reranker-base/tree/2cfc18c9415c912f9d8155881c133215df768a70) | [Reranker](RAG工程/重排/model_manifest.json) | `知识库/RAG工程/重排/models/bge-reranker-base/` |

```shell
python -m pip install -r 知识库/RAG工程/向量数据库/requirements-qdrant.txt
python 知识库/RAG工程/向量化/embed_queries.py build
python 知识库/RAG工程/向量数据库/qdrant_rules.py ingest
python 知识库/RAG工程/向量数据库/qdrant_rules.py audit
python 知识库/RAG工程/向量数据库/qdrant_rules.py test
python 知识库/RAG工程/向量数据库/test_campaign_filters.py
python 知识库/RAG工程/向量化/test_embedding_normalization.py
```

`search.py` 单独验证 BM25。Qdrant 命令单独验证向量检索。完整服务将两路召回按加权 RRF 融合，交叉编码器从前 10 个候选中重排出前 3 个。构造问题上的召回测试只能验证检索组件，无法衡量实际客户问题解决率。

`search.py` exercises BM25. The Qdrant CLI tests vector retrieval separately. The full service uses weighted reciprocal rank fusion, then a cross-encoder reranks the top ten candidates and returns up to three passages. Synthetic retrieval tests do not measure end-to-end resolution rates.

本地生成的配置和索引含当前机器的文件路径，已加入忽略规则。请勿将整个工作目录打包发布。

Generated configs and indexes contain local paths. Git ignores them. Distribute tracked files only.
