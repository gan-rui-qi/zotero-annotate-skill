# zotero-annotate-skill

把「页号 + 原文句子 + 批注」写成 **Zotero 原生高亮**的 agent skill。适合让 AI 读完论文后，把重点直接标进你的 Zotero 阅读器，而不是丢给你一份 Markdown 摘要。

```text
JSON 计划  →  逐词定位坐标  →  Zotero 本地 API  →  阅读器里出现高亮 + 批注
```

![demo](docs/demo.gif)

> 动图由真实批注坐标渲染（`docs/make_demo.py`），不是录屏。
>
> 示例论文：*Attention Is All You Need*（arXiv:1706.03762）。

## 为什么需要它

读完一篇论文，把重点导回 Zotero 有三条路：

| 做法 | 问题 |
|---|---|
| 手动高亮 | 论文一多就放弃 |
| 让 AI 输出摘要 | 和原文脱节，回头找不到出处 |
| 本工具 | 高亮落在原文上，带中文批注，可搜索可导出 |

Zotero 的批注存在 `zotero.sqlite` 里，不是 PDF 内嵌对象。所以不能靠"改 PDF"实现，必须走本地 API。

## 环境要求

- Zotero **10.x**（本地 API + 写入权限是较新版本才有的）
- Zotero 设置 → 高级 → 勾选「允许其他应用与本机 Zotero 通信」
- Python 3.10+
- `pip install pymupdf`

## 快速开始

```bash
git clone <your-repo-url>
cd zotero-annotate-skill
pip install pymupdf

# 1. 找到 PDF 在库里的 attachment key
python scripts/zotero_annotate.py items --query "FM-Agent"

# 2. 写一份计划
cp examples/example.plan.json /tmp/plan.json

# 3. 干跑：只定位，不写库
python scripts/zotero_annotate.py plan --pdf /path/to/paper.pdf --plan /tmp/plan.json

# 4. 授权（Zotero 会弹窗，点“允许”）
KEY=$(python scripts/zotero_annotate.py authorize)

# 5. 写入
python scripts/zotero_annotate.py write \
  --pdf /path/to/paper.pdf --plan /tmp/plan.json --key "$KEY"

# 6. 核对
python scripts/zotero_annotate.py verify --attachment EG86P5HN
```

## 计划文件

```json
{
  "attachment": "EG86P5HN",
  "annotations": [
    {"page": 1, "quote": "imposing a heavy human burden", "color": "red",
     "comment": "核心问题：规约成本才是形式化验证的瓶颈"},
    {"page": 8, "quote": "implies the post-condition of the function", "color": "yellow",
     "comment": "推理核心：末句后置条件能否蕴含规约后置条件"}
  ]
}
```

- `page` 从 1 开始
- `quote` 尽量选**一行以内**的短语：跨行时 PDF 会断字（`im-posing`），匹配会失败
- `color`：`red` / `yellow` / `green` / `blue` / `purple` / `orange` / `gray`
- `comment` 一句话说清标注理由

## 配色约定（推荐）

| 颜色 | 语义 | 条数 |
|---|---|---|
| 红 `#ff6666` | 全文重点：核心主张、核心洞察、核心局限 | 3–4 条 |
| 黄 `#ffd400` | 章节重点：关键机制、数字、结论 | 8–12 条 |
| 蓝 `#2ea8e5` | 关键公式与定义：模型等式、符号定义 | 2–5 条 |
| 绿 `#5fb236` | 图表与正文呼应：图注 + 引用处成对 | 图数 × 2 |

红色超过 5 条等于没有重点。**重要章节可以给多条黄**：方法节与实验节每节 2–3 条，过场节可以不给。

## 排错

| 现象 | 原因 | 解法 |
|---|---|---|
| `cannot reach Zotero at 127.0.0.1:23119` | Zotero 没开，或未勾选「允许其他应用通信」 | 开 Zotero；设置 → 高级 → 勾选 |
| `API key required` | 没带 key，或 key 用 header 传递 | 用 `?key=` 查询参数（脚本已处理） |
| `Invalid or expired API key` | 授权时 `remember: false`，进程退出即失效 | 用 `remember: true`，且授权与写入在同一进程 |
| HTTP 200 但条目消失 | 缺 `annotationSortIndex` | 脚本已自动生成 |
| 高亮位置上下翻转 | 坐标系不同 | PyMuPDF 左上，Zotero 左下；`y' = 页高 - y` |
| `quote not found` | 跨行断字或引号差异 | 换更短的短语，或去掉首尾词 |
| 两栏论文高亮错位 | 跨栏匹配 | 脚本按文本块匹配，已避免 |

## 已知边界

- 只写高亮（`highlight`）；下划线、便签、图片未实现
- 依赖 Zotero 本地 API，因此只能在本机跑，不能远程
- 需要 PDF 已经在 Zotero 库里（拖进去即可）
- 不支持 Zotero < 10

## 作为 DSH skill 使用

把本仓库放到 `~/.dsh/skills/zotero-annotate/`，agent 就会在「给论文加批注」类任务里自动触发。`SKILL.md` 的 `description` 决定触发时机，正文是执行步骤。

## 生成演示 GIF

```bash
python docs/make_demo.py --pdf paper.pdf --plan docs/demo.plan.json --out docs/demo.gif
```

帧由 `za.locate()` 算出的真实矩形绘制，所以演示里的高亮位置和实际写入的一致。

## 测试

```bash
pip install pymupdf pytest
python -m pytest tests -v
```

纯逻辑测试不需要 Zotero；`tests/test_live.py` 需要本机 Zotero，默认跳过，设置 `ZOTERO_LIVE=1` 才运行。

## 许可

MIT
