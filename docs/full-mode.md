# 完整模型模式 / Full model mode

[中文介绍](../README.md) · [English overview](../README.en.md)

仅试用网页时运行 `python run.py`。下列步骤适用于需要本地 BERT 和混合检索的开发者。原始训练轮次权重不随 Git 发布，使用基础模型重训会产生新的结果。

For the web demo, use `python run.py`. Follow these steps for BERT and hybrid retrieval. Original trained checkpoints are excluded. Training from a base model produces a new run, not a reproduction of a historical score.

### 1. 环境与数据 / Environment and data

在仓库根目录创建并激活虚拟环境，再执行以下命令。建议使用 Python 3.12。

Create and activate a virtual environment at the repository root. Python 3.12 is recommended.

```bash
python -m pip install -r "内测产品/requirements.txt" -r "意图识别/BERT model/requirements.txt"
python "意图识别/BERT model/validate_data.py"
```

### 2. 意图模型 / Intent classifier

已有兼容的六分类模型时，将模型文件、标签映射、分词器及输入策略放入 `意图识别/BERT model/model/`。从头微调时，先将 [bert-base-chinese](https://huggingface.co/google-bert/bert-base-chinese) 的配置、词表和 safetensors 权重下载至本地。用环境变量 `INTENT_BASE_MODEL` 指定本地目录。训练需要额外的计算资源。

Supply a compatible six-class checkpoint, label map, tokenizer and encoding policy under `意图识别/BERT model/model/`, or fine-tune a local copy of the Chinese BERT model above. Set `INTENT_BASE_MODEL` to the local directory containing the model configuration, vocabulary and safetensors weights. Training is computationally expensive.

```powershell
# PowerShell · replace the path with your local base model
$env:INTENT_BASE_MODEL = (Resolve-Path "./bert-base-chinese").Path
$env:INTENT_TRAINING_ROUND = "1"
python "意图识别/BERT model/train.py"
python "意图识别/BERT model/run_test.py"
```

### 3. 检索模型与启动 / Retrieval and launch

按[知识库说明](../知识库/README.md)构建语料，准备清单指定版本的两个 BGE 模型，生成向量并导入本地 Qdrant。完成后执行以下命令。完整模式缺少模型时会报告加载错误，不会自动改用规则演示。

Follow the [knowledge base instructions](../知识库/README.md) to build the corpus, install both pinned BGE models, embed the queries and populate the local Qdrant index. Missing assets produce a load error in full mode. There is no silent fallback to demo routing.

```bash
python run.py --full
```

### 4. 可选语言模型 / Optional LLMs

在「工作台设置」分别配置快速模型与回答模型的服务地址、模型名和专用环境变量。默认变量是 `CS_AGENT_FAST_API_KEY` 与 `CS_AGENT_ANSWER_API_KEY`。未配置服务地址和模型名时，不会发送模型请求。Windows 可使用本机加密保存。测试请使用临时数据库，避免改变已有记录。

In **工作台设置** (Settings), configure the endpoint, model name and key environment variable for each role. The default variables are `CS_AGENT_FAST_API_KEY` and `CS_AGENT_ANSWER_API_KEY`. Requests require an endpoint and a model. Encrypted in-app storage is Windows-only. Use a dedicated test database for integration tests, which can change local records.
