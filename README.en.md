# E-commerce Support Agent V1.9.1

**KK Agent Lab** · [中文](README.md) · [Retrieval setup](知识库/README.md) · [Full model setup](docs/full-mode.md)

“My refund was approved. Why hasn't the money arrived?” Try this question against a simulated order. The assistant checks the order, distinguishes approval from settlement, and explains what the buyer can verify next. The inspection panel shows the selected order, retrieved policies, handoff decisions and elapsed time for each step.

![Refund status conversation and the execution trace for a simulated order](docs/preview.png)

## Run locally

Use Python 3.10 or later. Tested on Windows with Python 3.12. The default demo uses only the standard library. No API key, model download or external database is required.

```bash
git clone https://github.com/kezhou-key/ecommerce-support-agent-v1.9.1.git
cd ecommerce-support-agent-v1.9.1
python run.py
```

Open [http://127.0.0.1:8890](http://127.0.0.1:8890) and choose **场景库** (Scenarios). Use `python run.py --port 8891` to change the port. Press Ctrl+C to stop. The interface and test conversations are in Chinese.

| Scenario | What to check |
| --- | --- |
| 退款到账追踪 · Refund status | See the difference between approval, processing and settlement. |
| 物流实时轨迹 · Shipment tracking | Compare the tracking number and events with the linked order. |
| 双11优惠与价保 · Promotions | Inspect which campaign rules apply and whether discounts can be combined. |
| 强烈投诉自动升级 · Escalation | Follow a complaint into a simulated handoff with order and conversation context. |

## Product decisions

- **Resolve the request and the order separately.** Six intent classes cover refunds, returns, shipping, promotions, human handoff and small talk. The conversation tracks the active task, pending requests and selected order across turns.
- **Use different sources for different questions.** The local order service supplies transaction facts. Policy questions use passages filtered by intent and campaign. Double 11, Double 12 and general policy have separate scopes.
- **Require confirmation for changes.** Return requests, cancellations and address changes affect simulated records only after confirmation. Handoff creates a local ticket.
- **Make replies inspectable.** Review node traces, dialogue state, matched passages, response sources, timing and provider-reported token usage. Mark incorrect answers and export a conversation as a regression case.

## Runtime modes

| | Demo · `python run.py` | Full · `python run.py --full` |
| --- | --- | --- |
| Routing | Rules plus complaint escalation | Local fine-tuned BERT, complaint rules and optional LLM clarification |
| Retrieval | Field-weighted BM25 with campaign and intent filters | Dense BGE search with Qdrant, BM25, reciprocal rank fusion and BGE reranking |
| Replies | Templates grounded in simulated data by default | Optional answer model, fact checks and template fallback |
| Setup | Standard library | [Local checkpoints, packages and indexes](docs/full-mode.md) |

The lightweight demo is an additional entry point in this public edition of v1.9.1. Do not use its results as a benchmark for BERT or dense retrieval. It ships with 3 fictional customers, 72 orders and 12 scenarios. Two fictional policy documents produce 57 source passages and 404 synthetic retrieval questions.

## Data and tests

The [intent dataset](意图识别/) contains 1,037 training examples, 174 development examples, 474 classification tests and 56 system scenarios. Split validation checks the data contract, not model quality. The [application](内测产品/) includes the UI, dialogue engine, model adapters, simulated services and tests. The [retrieval project](知识库/) includes the policies and build scripts.

Run the following checks from the repository root without downloading models.

```bash
python test_demo.py
python -m unittest discover -s "知识库/RAG工程"
python "意图识别/BERT model/validate_data.py"
```

## Boundaries

This is a loopback-only prototype. Use fictional data only. There are no live payments, refunds or human agents. The order snapshot is fixed at 15:30 on November 18, 2026 (UTC+8). Dates, discounts and return windows are test fixtures.

Sessions and manual exports are stored under `内测产品/data/` and excluded from Git. If you configure and enable an external LLM, relevant conversation and business context can be sent to the selected provider. Keep credentials outside the repository.
