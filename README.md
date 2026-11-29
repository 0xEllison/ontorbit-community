# Ontorbit Community

[English](README.en.md) · [版本发布](https://github.com/0xEllison/ontorbit-community/releases) · [问题反馈](https://github.com/0xEllison/ontorbit-community/issues)

Ontorbit Community 是一个可自托管的个人知识库。用本体描述你关心的对象和关系，把文档中的说法核对为事实，再从问答或知识图谱回到支持它的那一段原文。

例如，项目计划写着 6 月 30 日交付，补充协议改成了 7 月 15 日。你可以在同一份变更预览里核对两段原文，采用新日期，并在日后回答“现在以哪份文件为准”。

## 快速开始

准备 Git、Docker 和 Docker Compose 2.20.2 或更高版本。首次构建会联网下载镜像和依赖。下方三份 Markdown 示例可在本地核对。要处理自己的扫描件、做语义检索和使用 AI，请继续配置真实服务。[安装 Docker Compose](https://docs.docker.com/compose/install/)

```sh
git clone https://github.com/0xEllison/ontorbit-community.git
cd ontorbit-community
docker compose up -d --build --wait
```

服务就绪后打开工作台。初始知识库为空，内置「项目」「机构」两种对象和「负责」关系。这是本机单用户应用，默认只在 `127.0.0.1:4188` 提供网页访问。[打开本机工作台](http://127.0.0.1:4188)

## 首次处理自己的文件

1. 打开「设置」。在「对话模型」填写兼容 Chat Completions 的接口、模型和凭据。在「嵌入模型」填写支持 `/embeddings` 的模型，按服务要求选择维数。两类模型可共用同一渠道，也可分别设置。
2. 「OCR 服务」默认使用 Docker 中的中英文 Tesseract。使用 Tianshu / MinerU v2 时，填入 OCR 服务根地址和凭据。先保存，再分别测试三个服务。
3. 在「知识库」上传文件。扫描页会进入 OCR，正文建立 PageIndex 目录、全文和向量索引，然后按已发布本体抽取候选。文件行显示 OCR 页数、向量数、事实数和具体失败阶段。修正配置后可重试同一份资料。
4. 如果显示「待匹配本体」，点击文件旁的「从资料构建本体」。核对 AI 提议的对象、字段、关系、规则和事件，展开原文样例检查能登记哪些事实，再采纳到草稿并发布。建模建议可在同一资料版本下再次打开。发布会触发已有资料按新版重新抽取。在「事实账本」采用有依据的候选后，知识图谱会同步。
5. 在「智能问答」用自己的措辞提问。可展开处理过程查看 Agent 选择的工具，点击引用核对原文。仓库中的双页扫描件可用来问“移交设备前需要核对哪个标识？”，第二页包含可核对的 `HF-4827`。[下载扫描示例](tests/fixtures/asset-handover-scan.pdf)

## 用示例走通一次

以下步骤使用三份带有明确字段标签的 Markdown 文件。保留默认的自动抽取设置即可。未配置模型时，文件会显示「部分完成」，这些标签仍可生成可核对的候选。

1. 在「知识库」上传项目计划。处理完成后，打开「事实账本 → 待核对」，点击「核对变更」，确认原文后采用交付日期 **2026-06-30**。[项目计划.md](examples/项目计划.md)
2. 把补充协议作为**另一份资料**上传。核对新候选时，预览会同时列出此前采用的日期和拟采用的 **2026-07-15**。采用新值后，旧值及其出处可在「历史记录」查看。[补充协议.md](examples/补充协议.md)
3. 在「智能问答」输入 `星桥项目当前的交付日期是什么？`，回答应包含 `2026-07-15`。点击引用可打开补充协议的对应段落。
4. 上传项目协作备忘，采用其中两条「负责」关系，然后输入 `蓝港研究院与青浦实验室有什么关系？`。答案显示两家机构共同负责星桥项目，两跳各有自己的原文依据。[项目协作.md](examples/项目协作.md)

在「知识图谱」选择蓝港研究院，沿双向查看两跳，即可看到同一条路径。箭头保留「机构负责项目」的方向。

![知识图谱中的两跳关系，两家机构共同负责星桥项目，可点击每条关系查看原文](docs/images/knowledge-graph.png)

## 社区版包含什么

| 工作区 | 能做的事 |
| --- | --- |
| 知识库 | 上传、检索、换版和归档 PDF、DOCX、Markdown、TXT、PNG 和 JPEG，下载历史原件。单文件上限 24 MiB。PDF 识别保留物理页，Word 保留章节、表格和内嵌图片的识别内容。 |
| 本体模型 | 在画布上编辑对象、属性、有向关系和基数。为对象定义生命周期、初始状态和转换，为转换关联前置规则、所需事件。AI 可以根据说明和参考资料生成草稿，供核对和发布。 |
| 事实账本 | 上传、换版、发布本体、对话陈述和业务事件可进入同一候选队列。支持定时巡检、缺项补证和按投递编号去重的本机 Webhook。采用前预览将替代的值，保留事实、本体版本和引文之间的关联。 |
| 知识图谱 | 从实体查看已采用的属性，沿出边、入边或双向查询 1 至 4 跳。资料换版或归档时，旧关系退出当前图谱。 |
| 智能问答 | Agent 按问题选择原文混合检索、事实账本、图谱路径或 PageIndex 深读，依据不足时可补检。保存对话、工具记录和可打开的引文。 |

<details>
<summary>用本体模型定义项目交付流程</summary>

1. 在「本体模型 → 生命周期」选择项目，添加「执行中」和「已交付」，将「执行中」设为起点，创建「完成交付」转换。
2. 在「业务规则」创建「交付日期已登记」，选择交付日期字段和「有值」条件。在「业务事件」创建「项目验收」，将它关联到「完成交付」。
3. 回到该转换，勾选前置规则和所需的已确认事件，发布本体。也可以请 AI 构建助手生成这组定义，预览后采纳到草稿。

</details>

生命周期、事件和规则目前支持**建模与发布**。对具体实例执行动作、确认事件和推进状态属于主项目的运行能力。社区版使用个人工作区和单机 Docker。共享权限、组合身份键、派生属性、第三方业务数据源连接器和 Kubernetes 部署在当前版本范围之外。

## 检索与存储

| 组件 | 在知识库中的职责 |
| --- | --- |
| PostgreSQL | 保存本体版本、资料元数据、事实审核历史、待同步的图谱变更和会话。 |
| S3 对象存储 | 保存按资料版本寻址的原件及 PageIndex 目录、正文。默认由 SeaweedFS 提供，也可以连接自有存储桶。 |
| OCR | 内置 Tesseract 或外部 Tianshu / MinerU v2 识别图像与扫描页。Tianshu 任务和已识别结果可在重试时复用。要用其他 OCR 引擎重新识别已引用的正文，请上传新版本以保留历史引文。 |
| OpenSearch + PageIndex | 以全文与真实向量分别召回，再合并排名，可选重排模型。PageIndex 打开对应版本的章节或页，核验正文后返回引用。[PageIndex SDK](https://github.com/VectifyAI/PageIndex/tree/ae169566b3148792776531d987f543edcad92321) |
| Neo4j | 保存已采用的实体属性、事实节点和有向关系，供多跳检索。审核记录发生变化后自动同步，空图可从审核记录重建。 |

## 配置与维护

**模型渠道。** 在「设置」可为问题规划、回答生成、目录构建、目录深读、本体构建、事实抽取分别指定模型，还可启用检索重排。Docker Desktop 中访问宿主机模型的地址示例为 `http://host.docker.internal:11434/v1`。识别服务接收需要识别的页或图片。向量化、可选重排、AI 建模和问答分别向所选接口发送所需内容。使用内置规则核对示例、全文检索和图谱查询均可在本地完成。

**端口与运行状态。** 可在仓库根目录的 `.env` 中写入 `ONTORBIT_PORT=4288`，重新执行启动命令。通过「设置 → 处理记录」查看文档任务及失败原因。以下命令可查看服务和日志，或暂停工作台。

```sh
docker compose ps
docker compose logs --tail=80 app
docker compose stop
```

**使用已有 S3 桶。** 准备允许 `ListBucket`、`GetObject` 和 `PutObject` 的专用桶，把下面的配置填入本机 `.env`。从内置桶迁移时，先用 `docker compose stop app` 暂停写入，按原对象键复制并核对内容，再切换连接。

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

**升级与备份。** 默认部署使用命名卷。停机备份时，一起保留 `pg_data`、`object_data`、`graph_data`、`search_data`、`app_data` 和 `backend_keys`。外部 S3 部署还需备份所用的存储桶。`docker compose down` 保留数据卷，`down -v` 会删除卷。在原目录更新代码后，使用相同的 Compose 项目名和配置文件重新执行启动命令。早期本地版本的原件和 PageIndex 数据会在升级时迁入 S3。

## 参与贡献

欢迎提交可复现的问题、改善示例或贡献代码。报告问题时，请写明版本、操作系统、`docker compose version`、复现步骤和预期结果。附上的样例和日志请移除私人资料与密钥。[提交 Issue](https://github.com/0xEllison/ontorbit-community/issues/new)

从 fork 建立分支，完成一项改动后向 `main` 提交 Pull Request，并说明验证方式。在仓库根目录运行以下命令可构建前后端并执行后端测试。[后端源码](ontorbit/) · [前端源码](web/src/) · [测试](tests/)

```sh
docker compose build app
docker compose run --rm --no-deps -v "$PWD/tests:/checks:ro" app python -m unittest discover -s /checks
```

### 真实服务回归

使用独立、空白的测试工作台并配置真实对话模型、嵌入模型和 OCR。下面的命令会上传双页扫描件、发布测试本体、审核事实并验证问答引文、两跳图谱、换版撤回以及嵌入服务失败后的恢复。脚本会在非空工作台停止，完整测试包含对服务的实际调用。

```sh
python3 -m venv .venv
.venv/bin/pip install httpx
.venv/bin/python tools/verify_live.py --url http://127.0.0.1:4188
```

## 许可证

本仓库源码采用 Apache License 2.0。[LICENSE](LICENSE)
