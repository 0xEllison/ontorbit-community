# Ontorbit Community

[English](README.en.md) · [版本发布](https://github.com/0xEllison/ontorbit-community/releases) · [问题反馈](https://github.com/0xEllison/ontorbit-community/issues)

Ontorbit Community 是一个可自托管的个人知识库。用本体描述你关心的对象和关系，把文档中的说法核对为事实，再从问答或知识图谱回到支持它的那一段原文。

例如，项目计划写着 6 月 30 日交付，补充协议改成了 7 月 15 日。你可以在同一份变更预览里核对两段原文，采用新日期，并在日后回答“现在以哪份文件为准”。

## 快速开始

准备 Git、Docker 和 Docker Compose 2.20.2 或更高版本。首次构建会联网下载镜像和依赖。模型密钥可稍后配置，仓库中的示例使用本地抽取与检索。[安装 Docker Compose](https://docs.docker.com/compose/install/)

```sh
git clone https://github.com/0xEllison/ontorbit-community.git
cd ontorbit-community
docker compose up -d --build --wait
```

服务就绪后打开工作台。初始知识库为空，内置「项目」「机构」两种对象和「负责」关系。这是本机单用户应用，默认只在 `127.0.0.1:4188` 提供网页访问。[打开本机工作台](http://127.0.0.1:4188)

## 用示例走通一次

以下步骤使用仓库自带的三份 Markdown 文件，保留默认的自动抽取设置即可。

1. 在「知识库」上传项目计划。处理完成后，打开「事实账本 → 待核对」，点击「核对变更」，确认原文后采用交付日期 **2026-06-30**。[项目计划.md](examples/项目计划.md)
2. 把补充协议作为**另一份资料**上传。核对新候选时，预览会同时列出此前采用的日期和拟采用的 **2026-07-15**。采用新值后，旧值及其出处可在「历史记录」查看。[补充协议.md](examples/补充协议.md)
3. 在「智能问答」输入 `星桥项目当前的交付日期是什么？`，回答应包含 `2026-07-15`。点击引用可打开补充协议的对应段落。
4. 上传项目协作备忘，采用其中两条「负责」关系，然后输入 `蓝港研究院与青浦实验室有什么关系？`。答案显示两家机构共同负责星桥项目，两跳各有自己的原文依据。[项目协作.md](examples/项目协作.md)

在「知识图谱」选择蓝港研究院，沿双向查看两跳，即可看到同一条路径。箭头保留「机构负责项目」的方向。

![知识图谱中的两跳关系，两家机构共同负责星桥项目，可点击每条关系查看原文](docs/images/knowledge-graph.png)

## 社区版包含什么

| 工作区 | 能做的事 |
| --- | --- |
| 知识库 | 上传、检索、换版和归档 PDF、DOCX、Markdown、TXT，下载历史原件。单文件上限 24 MiB。PDF 按物理页引用，扫描件须先做 OCR。 |
| 本体模型 | 在画布上编辑对象、属性、有向关系和基数。为对象定义生命周期、初始状态和转换，为转换关联前置规则、所需事件。AI 可以根据说明和参考资料生成草稿，供核对和发布。 |
| 事实账本 | 上传、换版或发布本体后可以自动生成候选，也可以从原文手工登记。采用前预览将替代的值，保留事实、本体版本和引文之间的关联。 |
| 知识图谱 | 从实体查看已采用的属性，沿出边、入边或双向查询 1 至 4 跳。资料换版或归档时，旧关系退出当前图谱。 |
| 智能问答 | 从原文和已采用事实中取证，保存会话和引用。可选择图谱路径，配置模型后还可沿 PageIndex 目录深读并生成回答。 |

<details>
<summary>用本体模型定义项目交付流程</summary>

1. 在「本体模型 → 生命周期」选择项目，添加「执行中」和「已交付」，将「执行中」设为起点，创建「完成交付」转换。
2. 在「业务规则」创建「交付日期已登记」，选择交付日期字段和「有值」条件。在「业务事件」创建「项目验收」，将它关联到「完成交付」。
3. 回到该转换，勾选前置规则和所需的已确认事件，发布本体。也可以请 AI 构建助手生成这组定义，预览后采纳到草稿。

</details>

生命周期、事件和规则目前支持**建模与发布**。对具体实例执行动作、确认事件和推进状态属于主项目的运行能力。社区版采用个人工作区、全文检索和单机 Docker 部署。共享权限、组合身份键、派生属性、向量召回与重排、第三方业务数据源和 Kubernetes 部署在当前版本范围之外。

## 检索与存储

| 组件 | 在知识库中的职责 |
| --- | --- |
| PostgreSQL | 保存本体版本、资料元数据、事实审核历史、待同步的图谱变更和会话。 |
| S3 对象存储 | 保存按资料版本寻址的原件及 PageIndex 目录、正文。默认由 SeaweedFS 提供，也可以连接自有存储桶。 |
| OpenSearch + PageIndex | OpenSearch 通过中日韩全文索引寻找段落，PageIndex 打开对应版本的章节或页，核验正文后返回引用。[PageIndex SDK](https://github.com/VectifyAI/PageIndex/tree/ae169566b3148792776531d987f543edcad92321) |
| Neo4j | 保存已采用的实体属性、事实节点和有向关系，供多跳检索。审核记录发生变化后自动同步，空图可从审核记录重建。 |

## 配置与维护

**模型渠道。** 在「设置 → 模型渠道」填写兼容 OpenAI Chat Completions 的接口根地址、模型名称和服务所需密钥。Docker Desktop 中访问宿主机模型的地址示例为 `http://host.docker.internal:11434/v1`。AI 建模、自由文本抽取和生成式问答会把所需原文或事实发往所选接口。使用内置规则核对示例、全文检索和图谱查询均可在本地完成。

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

## 许可证

本仓库源码采用 Apache License 2.0。[LICENSE](LICENSE)
