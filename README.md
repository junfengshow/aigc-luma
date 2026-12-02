# GEO Studio

用商品 JSON 生成英文选购指南和产品详情页。工作台提供进度、页面预览、结构化数据、Agent 工具记录、运行历史和 ZIP 导出。

| 应用 | 技术 | 职责 |
| --- | --- | --- |
| `apps/web` | React、TypeScript、Vite | 商品输入、运行、预览与质检 |
| `apps/workflow` | Python、FastAPI、LangGraph | 内容生成、审稿 Agent、最终校验与归档 |

前端的 `src/app/` 管理导航和工作台布局，`src/features/` 按内容、图片、模型设置划分。通用请求与配置类型位于 `src/lib/`，样式位于 `src/styles/`。

后端的 `geo_workflow/api.py` 负责组装服务。`geo_workflow/content/` 包含内容工作流、审稿、事实核验与运行记录，`geo_workflow/images/` 包含图片工作流、方舟接口与图片版本管理，`geo_workflow/data/` 保存内置商品资料。

## 本地运行

需要 Node.js 22.12+、Python 3.12+ 和 `uv`。从仓库根目录分别启动两个终端。

```bash
cd apps/workflow
uv sync --python 3.12
uv run uvicorn geo_workflow.api:app --host 127.0.0.1 --port 8000
```

```bash
cd apps/web
npm ci
npm run dev
```

打开 [GEO 内容工作台](http://127.0.0.1:5173)。开发和构建预览都通过 Vite 将 `/api` 转发给工作流服务。若后端监听其他地址，启动 Vite 时设置 `GEO_WORKFLOW_URL`。运行历史默认保存在后端启动目录的 `.runs/`，可用 `AIGC_RUN_DIR` 指定目录。服务以单进程运行。

## 模型配置

点击左侧栏底部的「设置」，可选择 DeepSeek V4.1 Flash（默认，`deepseek-flash`）或 DeepSeek V4 Pro（`deepseek-v4-pro`）。模型选择和 API Key 按模型接口保存在当前浏览器，切换模型时可沿用已保存的 Key。保存后，下一次运行会使用所选模型。 [DeepSeek API 文档](https://api-docs.deepseek.com/)

也可以通过启动后端时的环境变量提供凭据或替换模型。模型需支持 OpenAI 兼容的 Chat Completions 和工具调用。

| 环境变量 | 用途 |
| --- | --- |
| `AIGC_LLM_MODEL` | 模型 ID，默认 `deepseek-flash` |
| `AIGC_LLM_API_KEY` | 模型 API Key。默认 DeepSeek 接口也支持 `DEEPSEEK_API_KEY` |
| `AIGC_LLM_BASE_URL` | 模型接口地址，默认 `https://api.deepseek.com` |
| `AIGC_WORKFLOW_MODE` | 设为 `local` 可回放 LUMA 与 ORBIT 的预置内容，用于本地调试 |
| `AIGC_SITE_URL` | 可选的站点源地址，用于生成绝对 JSON-LD 页面 URL |

## 工作流

1. 产品解析和规划。读取品类、受众、场景和动态事实字段，建立 JSON 路径索引。根据笔试 PDF，Blog 使用 1200–1500 词，详情页使用 250–400 词。附件的原始字数保留在输入文件中。
2. 双页初稿和独立核查。模型生成 Markdown 正文、FAQ 与 Meta，检查器核对结构、字数、站内链接，并审核各条商品主张的引用。
3. 审稿 Agent。模型根据问题选择查询商品 JSON、发起定向修订或完成本轮审稿。查询工具返回所选字段和值。LangGraph 保存动作记录，并最多进行两次修订。
4. 英文润色和最终门槛。模型输出至少两组可从实际文案核验的润色前后对比。系统复检，程序从确认字段构建 JSON-LD。核验通过的运行可下载正文、Meta、JSON-LD、输入、大纲和质量报告。

### 第一题 Prompt

各阶段共用一份事实约束。商品主张必须有输入 JSON 支持，使用场景只用于说明预期用途。选购维度随品类变化，LUMA 可以讨论面料和版型，ORBIT 可以讨论容量、杯盖和清洁。

| 阶段 | Prompt 要点 |
| --- | --- |
| `plan` 内容规划 | 按品类、受众和场景分别规划选购指南与购买决策页，列出 H2 和读者问题。 |
| `draft` 双页初稿 | Blog 给出比较步骤、选购清单和商品链接。详情页围绕已确认规格帮助读者做决策。两页各写三组 FAQ。 |
| `audit` 事实核查 | 摘录正文、FAQ 或 Meta 中的商品主张，用 `F001` 等事实编号定位依据。一般选购建议和询问商家政策的提醒可以标为 `not_claim`。 |
| `decide`、`repair`、`revise` 审稿修订 | 根据问题查询事实、发起修订或结束核查。优先替换被驳回的原句，保留已核实的主张和未受影响的页面。 |
| `polish` 英文润色 | 在不同段落提出 3–5 组可定位的短改写，保留原意、事实和 Markdown 结构。 |

完整英文提示词见 [内容 Prompt 模板](apps/workflow/geo_workflow/content/prompts.py)。

## 测试与操作流程

```bash
cd apps/workflow
uv run pytest
```

```bash
cd apps/web
npm run build
```

选择 LUMA 正常生成，在「英文 Blog」和「产品详情页」展开大纲。切换 ORBIT 后重跑，打开「Meta / JSON-LD」和「质量检查」。使用「诱导虚构卖点」查看查证和修订记录，使用「缺失价格与洗护」检查最终的 Product 层级和缺失字段报告。

## 图片工作台

在左侧「设置」的「图像模型」填写火山方舟 API Key。Key 保存在当前浏览器的 localStorage，按生图接口区分。后端也支持 `ARK_API_KEY` 或 `AIGC_IMAGE_API_KEY`，可用 `AIGC_IMAGE_MODEL`、`AIGC_IMAGE_BASE_URL` 覆盖模型和接口。默认使用 Seedream 5.5。方舟明确返回模型未开通或不可用时，未指定型号的首版会尝试 Seedream 4.0。可以在「图像模型」填写已开通的型号或 ep- 开头的推理接入点 ID。 [火山方舟 API 文档](https://docs.volcengine.com/docs/ark/image-generation-api?lang=zh&redirect=1)

1. 在「图片工作台」选择一条已通过质检的 LUMA 内容运行，生成浅蓝色 `1536×1536` 详情图。
2. 查看首版，填写实际发现的问题和改法。用首版生成优化图，对照比较后选一个版本定稿，核对英文图注和 Alt Text。
3. 用定稿详情图作参考，生成白色 `1920×1080` 通勤或旅行横幅。审核定稿后下载配图 ZIP。

图片和生成记录保存在 `AIGC_RUN_DIR` 所指目录下的 `images/<内容运行 ID>/`。ZIP 包含两张定稿、优化前后两版、英文图注与 Alt Text，以及带模型、Prompt、尺寸和参考图关系的 `image-manifest.json`。没有实物图的资产标注「AI 视觉示意」。程序核对格式和尺寸，颜色、款式和材质表现由人工确认。

### 第二题 Prompt 与生成结果

以下为 LUMA 的一次实际生成。三张图均使用火山方舟模型 `doubao-seedream-5-5-261028`，输出为带 AI 标识的 PNG。Prompt 使用商品 JSON 中确认的长袖、宽松版型和 100% 亚麻，并要求画面避免添加额外文字和标志。 [生图 Prompt 模板](apps/workflow/geo_workflow/images/prompts.py)

| 输出 | Prompt 要点 | 生成记录 |
| --- | --- | --- |
| 详情图 V1 | 浅蓝色衬衫，正面棚拍，中性背景，完整展示轮廓和面料纹理。 | 1536 × 1536，作为 V2 的参考图。 |
| 详情图 V2 | 保留 V1 的版型、颜色和构图，在胸袋加一朵小花。 | 1536 × 1536，已在工作台定稿。花饰来自编辑指令，商品 JSON 未列出该装饰。 |
| Blog 横幅 | 以 V2 为参考，将衬衫改为白色，放入通勤场景，使用自然光并留出裁切空间。 | 1920 × 1080，已生成、待审核。成图带有模型生成的错拼文字。 |

| 详情图 V1 · 优化前 | 详情图 V2 · 优化后 |
| --- | --- |
| ![Light blue linen shirt on a hanger against a neutral background](docs/images/luma-detail-v1.png) | ![Light blue linen shirt with a small white flower on its chest pocket](docs/images/luma-detail-v2.png) |

**Blog 横幅 · 白色衬衫通勤场景（待审核）**

![White linen shirt on a hanger near a transit stop, with generated lettering on the right](docs/images/luma-blog-banner.png)

<details>
<summary>三张图的实际发送 Prompt</summary>

#### 详情图 V1

```text
Create a 1:1 ecommerce studio image for 'Everyday Linen Shirt: 100% Linen for Commute, Travel and
Weekends'. Item: Everyday Linen Shirt. Category: apparel/shirt. Confirmed visual specifications:
type: gender-neutral long-sleeve shirt, material: 100% linen, fit: relaxed fit. The item must be
Light Blue. Show one item. Do not add logos, lettering, unlisted accessories, certifications, or
performance claims. Use a restrained neutral background, even lighting and a clear front-facing
view. Show the entire item with space at all edges and render the material texture clearly.
```

#### 详情图 V2

```text
Edit the supplied AI reference image. Item: Everyday Linen Shirt. Category: apparel/shirt. Confirmed
visual specifications: type: gender-neutral long-sleeve shirt, material: 100% linen, fit: relaxed
fit. The item must be Light Blue. Show one item. Do not add logos, lettering, unlisted accessories,
certifications, or performance claims. Preserve the design, silhouette, material appearance, and
studio framing. Review finding: 胸口口袋太单调. Requested visual correction: 胸口口袋加朵小花. Apply the correction
without changing the confirmed specifications. Keep the entire item in the square frame.
```

#### Blog 横幅

```text
Create a 16:9 editorial hero for 'How to Choose a Linen Shirt for Work, Travel, and Everyday Wear'
in this setting: work and commute. Editorial section: What to look for in a linen shirt for work,
travel, and weekends. Item: Everyday Linen Shirt. Category: apparel/shirt. Confirmed visual
specifications: type: gender-neutral long-sleeve shirt, material: 100% linen, fit: relaxed fit. The
item must be White. Show one item. Do not add logos, lettering, unlisted accessories,
certifications, or performance claims. Use the supplied approved image as the design reference.
Match the visible construction, silhouette and material appearance. Change the color and setting as
specified. Use natural light, an uncluttered composition, and space for an editorial crop.
```

</details>

### 扩展到 100 个 SKU

每个 SKU 使用对应的内容运行和商品 JSON，分别提交详情图、参考图修改和横幅任务。任务按用途和参考图版本保存，同一内容运行串行生成，服务同时处理至多两个生图任务。连接失败或模型限流等临时错误会限次重试，其他失败可在对应版本上单独重试。批量调度可按 SKU、输入版本、用途和参考版本去重，已完成的图片直接进入人工审核队列。一个 SKU 确认详情图后再生成它的横幅，各 SKU 的参考链独立保存。
