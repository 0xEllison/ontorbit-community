# Ontorbit Community

[简体中文](README.md) · [Releases](https://github.com/0xEllison/ontorbit-community/releases) · [Issues](https://github.com/0xEllison/ontorbit-community/issues)

Ontorbit Community is a self-hosted personal knowledge base. Define the entities and relationships you care about, review facts extracted from your documents, and follow an answer or a graph edge back to the passage that supports it.

Suppose a project plan gives June 30 as the delivery date and an amendment moves it to July 15. You can review both passages, accept the revised date, and later see which document supports the current value and what it replaced.

## Quick start

Install Git and Docker with Docker Compose 2.20.2 or later. The first build downloads public images and dependencies. You can run the examples without a model or an API key. [Install Docker Compose](https://docs.docker.com/compose/install/)

```sh
git clone https://github.com/0xEllison/ontorbit-community.git
cd ontorbit-community
docker compose up -d --build --wait
```

Open the workbench once the services are healthy. It starts with an empty library and a small ontology for projects, organizations, and the relationship between them. The interface is in Chinese. The default deployment serves a single user on the host's loopback address. [Open the local workbench](http://127.0.0.1:4188)

## Process your own file

1. Open Settings (**设置**). Configure a chat model and an embedding model that serves `/embeddings`. Set a dimension if your provider requires it. They can share the same endpoint and credentials or use separate ones.
2. OCR defaults to Chinese and English Tesseract in Docker. To use Tianshu / MinerU v2, enter its endpoint and key. Save, then test each of the three services.
3. Upload a file. The workbench recognizes scanned pages, builds a PageIndex directory and lexical and vector indexes, then extracts facts against the published ontology. The file row shows recognized pages/images, vector count, fact count and failed stages.
4. If the file shows **待匹配本体**, choose **从资料构建本体** to propose an ontology from its contents. Review the objects, properties, relationships, rules and events along with the verified source examples before publishing. You can reopen a suggestion for the same source revision. Publication re-runs extraction. Review a candidate in the ledger to make it available in the graph.
5. Ask a question and open its tool trace and source citation. For the included scan, ask `移交设备前需要核对哪个标识？` and check page 2 for `HF-4827`. [Two-page scan](tests/fixtures/asset-handover-scan.pdf)

## Try the sample documents

Leave automatic extraction enabled and use the three Markdown files in the repository. The sample text has explicit field labels that the built-in extractor can read locally. Without configured models the file reports **部分完成** (partially complete), and those candidates can still be reviewed.

1. In the library (**知识库**), upload the project plan. When processing finishes, open the fact ledger (**事实账本 → 待核对**), choose **核对变更**, review the quotation, and accept **2026-06-30** as the delivery date. [Project plan](examples/项目计划.md)
2. Upload the amendment as **a separate document**. The review dialog shows the previous date alongside the proposed **2026-07-15**. Accept the new date. The old value and its citation remain available under **历史记录**. [Amendment](examples/补充协议.md)
3. In the Q&A workspace (**智能问答**), paste `星桥项目当前的交付日期是什么？` (“What is the current delivery date for the Xingqiao project?”). The answer should contain `2026-07-15`. Open its citation to read the amendment.
4. Upload the collaboration memo and accept both **负责** (“is responsible for”) relationships. Ask `蓝港研究院与青浦实验室有什么关系？` (“How are these two organizations connected?”). Both organizations are responsible for the same project. Each hop has a citation. [Collaboration memo](examples/项目协作.md)

Open the knowledge graph (**知识图谱**), select **蓝港研究院** as the starting entity, and explore two hops in both directions. The arrows retain the direction of the relationship.

![The graph connects two organizations through their shared project. Each relationship opens its supporting passage.](docs/images/knowledge-graph.png)

## Features

| Workspace | What you can do |
| --- | --- |
| Document library | Upload, search, version, archive, and download PDF, DOCX, Markdown, plain text, PNG and JPEG. The upload limit is 24 MiB. OCR preserves physical PDF pages. Word indexing handles sections, tables and embedded images. |
| Ontology editor | Model objects, typed properties, directed relationships, and cardinality. Define lifecycle states and transitions, prerequisite rules, and required events. The AI assistant can propose a draft from instructions and reference material for review and publication. |
| Fact ledger | Generate candidates on upload, revision, ontology publication, dialogue statements and business events. Inspect rules on a schedule, search for missing evidence or submit a local webhook with a stable delivery ID. Review the value it would replace and keep the evidence and ontology version for each decision. |
| Knowledge graph | Explore accepted properties and follow incoming, outgoing, or bidirectional paths from one to four hops. Revising or archiving a document retires its old relationships from the current graph. |
| Q&A | The agent selects hybrid document retrieval, reviewed records, graph paths or PageIndex deep reading. It can search again when evidence is insufficient. Reopen the tool trace and cited pages with the conversation. |

<details>
<summary>Model a project delivery workflow</summary>

1. In **本体模型 → 生命周期**, select the project type. Add an in-progress state (**执行中**) and a delivered state (**已交付**). Set the first state as the starting point and add a delivery transition (**完成交付**).
2. Under **业务规则**, create a rule that requires the delivery date field to have a value (**有值**). Under **业务事件**, create an acceptance event (**项目验收**) and attach it to the delivery transition.
3. Return to the transition, select the prerequisite rule and required confirmed event, then publish the ontology. You can also ask the AI assistant to propose these definitions and review them in a draft.

</details>

Lifecycle, event, and rule definitions can be edited and published. Executing actions, confirming event instances, and advancing an individual entity's state are capabilities of the main project. This edition uses a personal workspace and Docker on one host. Shared-user permissions, composite identity keys, derived properties, third-party business data connectors and Kubernetes deployments are outside the current scope.

## Architecture

| Component | Responsibility |
| --- | --- |
| PostgreSQL | Ontology versions, document metadata, fact review history, pending graph updates, and conversations. |
| S3 object storage | Versioned originals, PageIndex trees, and page content. The default stack uses SeaweedFS. An existing S3-compatible bucket can also be used. |
| OCR | Bundled Tesseract or Tianshu / MinerU v2 recognizes scan pages and images. Reprocessing can resume a Tianshu task or reuse its stored result. To recognize cited text with a different OCR engine, upload a new revision to preserve the historical citations. |
| OpenSearch + PageIndex | OpenSearch combines CJK full-text and vector retrieval, with optional model reranking. PageIndex opens the matching version and text is verified before it is returned as evidence. [PageIndex SDK](https://github.com/VectifyAI/PageIndex/tree/ae169566b3148792776531d987f543edcad92321) |
| Neo4j | Accepted facts, entity properties, and directed relationships for multi-hop queries. Review decisions update the graph, and an empty graph can be rebuilt from the ledger. |

## Configuration and maintenance

**Model connection.** In **设置**, you can route query planning, answer generation, directory construction, deep reading, ontology discovery and fact extraction to distinct models. A reranker is optional. A host model on Docker Desktop might use `http://host.docker.internal:11434/v1`. OCR sends scan pages or images to the selected service. Embedding, reranking and chat send the relevant text to their respective endpoints. The sample review, full-text search, and graph queries run locally.

**Port and status.** To use a different port, set `ONTORBIT_PORT=4288` in a local `.env` in the repository root and run the start command again. Document processing status, error details, and retries are available in **设置 → 处理记录**.

```sh
docker compose ps
docker compose logs --tail=80 app
docker compose stop
```

**Bring your own S3 bucket.** Prepare a dedicated bucket with `ListBucket`, `GetObject`, and `PutObject` permissions. Set these values in your local `.env`. When migrating existing content, pause writes with `docker compose stop app`, copy and verify the objects under their original keys, then switch the endpoint.

```dotenv
ONTORBIT_S3_ENDPOINT=https://s3.example.com
ONTORBIT_S3_REGION=us-east-1
ONTORBIT_S3_BUCKET=my-ontorbit
ONTORBIT_S3_ACCESS_KEY=your-access-key
ONTORBIT_S3_SECRET_KEY=your-secret-key
```

```sh
docker compose -f compose.yaml -f compose.external-s3.yaml up -d --build --wait
```

**Backups and upgrades.** Stop the stack for a consistent backup of `pg_data`, `object_data`, `graph_data`, `search_data`, `app_data`, and `backend_keys`. Back up your bucket separately when using external S3. `docker compose down` preserves named volumes. Adding `-v` removes them. After updating the source in place, run the start command with the same Compose project name and files. Earlier local installations migrate their originals and PageIndex data to S3 on upgrade.

## Contributing

Bug reports, improvements to the examples, and code contributions are welcome. Include the release or commit, operating system, `docker compose version`, reproduction steps, and expected result. Remove private documents and credentials from any shared logs or samples. [Open an issue](https://github.com/0xEllison/ontorbit-community/issues/new)

Create a branch in your fork and open a pull request against `main`. Describe the change and how you verified it. Run the commands below from the repository root to build the frontend and backend and run the backend tests. [Backend](ontorbit/) · [Frontend](web/src/) · [Tests](tests/)

```sh
docker compose build app
docker compose run --rm --no-deps -v "$PWD/tests:/checks:ro" app python -m unittest discover -s /checks
```

### Live service regression

Use an empty test workspace configured with a real chat model, embedding model and OCR service. This command uploads the scan, publishes a test ontology, reviews facts, and verifies cited answers, graph paths, revision withdrawal and recovery after an embedding failure. It refuses a populated workspace and makes actual requests to the configured providers.

```sh
python3 -m venv .venv
.venv/bin/pip install httpx
.venv/bin/python tools/verify_live.py --url http://127.0.0.1:4188
```

## License

The source in this repository is licensed under the Apache License, Version 2.0. [LICENSE](LICENSE)
