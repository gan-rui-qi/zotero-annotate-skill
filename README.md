# zotero-annotate

把「页号 + 原文句子 + 批注」写成 **Zotero 原生高亮**的 agent skill。让 AI 读完论文后，把重点直接标回你的 Zotero 阅读器——不是丢给你一份和原文脱节的摘要。

![demo](docs/demo.gif)

> 动图由真实批注坐标渲染（`docs/make_demo.py`），不是录屏。
> 示例论文：*Attention Is All You Need*（arXiv:1706.03762）。

## 它解决什么

读完一篇论文，把重点导回 Zotero 有三条路：

| 做法 | 问题 |
|---|---|
| 手点高亮 | 论文一多就放弃 |
| 让 AI 输出摘要 | 和原文脱节，回头找不到出处 |
| **本工具** | 高亮落在原文上，带批注，可搜索、可编辑、可导出 |

Zotero 的批注存在 `zotero.sqlite` 里，不是 PDF 内嵌对象。所以打开 PDF 改不动它，必须走本地 API——这是本工具存在的技术前提。

## 安装

作为 DSH skill 安装，把仓库放到 skill 目录即可：

```powershell
git clone https://github.com/gan-rui-qi/zotero-annotate-skill.git `
  "$env:USERPROFILE\.dsh\skills\zotero-annotate"
```

macOS / Linux：

```bash
git clone https://github.com/gan-rui-qi/zotero-annotate-skill.git \
  ~/.dsh/skills/zotero-annotate
```

新开一个会话生效（skill 目录在会话启动时扫描）。之后说「给这篇论文加批注」就会触发。

**其他 agent 也能用。** 本 skill 只用开放格式（`SKILL.md` + 可选脚本），frontmatter 仅 `name` / `description`，所以 Claude Code、opencode、Codex 可直接识别：

| 工具 | 放置位置 |
|---|---|
| Claude Code | `~/.claude/skills/zotero-annotate/` |
| opencode | `~/.config/opencode/skills/zotero-annotate/`（或 `~/.agents/skills/…`） |
| Codex | `~/.codex/skills/zotero-annotate/` |

复制时排除 `__pycache__`。运行条件与 DSH 相同（Zotero 10.x + pymupdf）。

**环境要求**

- Zotero **10.x** 正在运行
- Zotero 设置 → 高级 → 勾选「允许其他应用与本机 Zotero 通信」
- `pip install pymupdf`

不想装成 skill 也能单独用 CLI：`python scripts/zotero_annotate.py --help`。

## 三个机制

### 1. 怎么联动 Zotero

```text
本地 API 127.0.0.1:23119
   │
   ├─ POST /api/local/authorize   → Zotero 弹窗，用户点「允许」
   │                                返回 key（remember=true 可复用）
   ├─ GET  /api/users/0/items     → 找 PDF 的 attachment key
   ├─ POST /api/users/0/items?key=… → 写入 annotation 条目
   └─ DELETE /api/users/0/items/<key>?key=…
```

写入的是 **annotation 条目**（存在 Zotero 数据库里），不是 PDF 内嵌对象。所以 Zotero 阅读器能正常显示、编辑、导出，但用别的 PDF 软件打开原文件看不到。

删除需要额外带 `If-Unmodified-Since-Version`，`delete` 子命令已处理。

### 2. 怎么定位公式和句子

给定「第几页 + 一句话」，脚本要算出它在页面上的矩形：

```text
PyMuPDF 取词（含坐标）
   → 按文本块分组（双栏论文分栏匹配，不会串行）
   → 在块内做词序列匹配
   → 得到每行一个矩形
   → 坐标翻转：y' = 页高 − y（PyMuPDF 左上原点，Zotero 左下）
```

**公式是特例。** 论文里的公式多由数学字体拼成，文本抽取经常破碎（`PE(pos, 2i)` 抽成 `PE(pos,2i)`，`sin(pos/10000` 直接拆成独立字形）。策略是：

1. 先匹配公式本身（如 `MultiHead(Q, K, V )`、`FFN(x)`）
2. 匹配不上，退化到它上方那句「我们定义……」，并在批注里注明是第几式
3. 两行以内的短句最稳；跨行断字（`im-posing`）会把词切开，匹配失败

### 3. 怎么用颜色分层

| 颜色 | 语义 | 条数 |
|---|---|---|
| 红 `#ff6666` | 全文重点：核心主张、核心洞察、核心局限 | 3–4 条 |
| 黄 `#ffd400` | 章/节重点：关键机制、数字、结论 | 论文 8–12 条；综述每小节 2–3 条 |
| 橙 `#f19837` | 次重点：三级标题（小节下一级）的核心内容 | 每个三级标题 1 条 |
| 蓝 `#2ea8e5` | 关键公式与定义：模型等式、符号定义 | 2–5 条 |
| 绿 `#5fb236` | 图表与正文呼应：图注 + 引用处成对，表格同属此类 | 图表数 × 2 |

排布规则：

- **红色控制在 3–4 条。** 多了等于没有重点。
- **综述按小节计。** 黄色以二级小节为单位，每节 2–3 条，覆盖全文；不要只堆在开头几节。
- **黄色要承载整节信息。** 不要取小节第一句（那通常是过渡或定义），要找结论句、对比句、数字句。
- **三级标题用橙色。** 综述常有三层结构（`4.2.1`），橙色补齐「章 → 节 → 子节」。
- **表格要解释。** 每张表标绿，写清比较维度与结论，而不是「表 X 图注」。
- **并列条目成组标。** 三条 insight、四个贡献属于同一层级；只标一部分，等于暗示其余不重要。

公式标在**定义处**，不标首次提及的引言段。图表成对标注：图注说「图里有什么」，正文说「为什么在这里看它」。

## 长文与综述

综述动辄 50–70 页，单次通读会退化成「标题翻译」——`quote` 全是小节第一句，`comment` 只是标题的译文。实际做法是分块并行：

```text
综述 70 页
  ├─ agent 1  p1–9    引言 / 分类 / 综述对比
  ├─ agent 2  p10–18  预备知识 / 电路性质
  ├─ agent 3  p19–32  编码器
  ├─ agent 4  p33–42  RTL 生成 / 训练数据
  ├─ agent 5  p43–47  验证 / 调试        ← 与课题最相关，单独一块
  ├─ agent 6  p48–53  安全 / 流程 / 架构
  └─ agent 7  p54–58  挑战 / 未来方向
        ↓ 各自产出 JSON
      合并去重（page + quote）→ 逐条 locate 校验 → 一次写入
```

要点：

- **每块 5–10 页**，agent 只读自己的页，才有余力逐段找结论句
- **红色由首尾章出候选**，合并后裁到 3–4 条，避免每块都自封「全文重点」
- **子 agent 只写 JSON、不写 Zotero**，合并由主进程统一执行，避免并发写库冲突
- 合并时按 `page` + `quote` 去重，重叠页码（如相邻分块都覆盖 p18）只留一条

## 批注计划

```json
{
  "attachment": "EG86P5HN",
  "annotations": [
    {"page": 1, "quote": "dispensing with recurrence and convolutions", "color": "red",
     "comment": "核心主张：完全弃用循环和卷积"},
    {"page": 4, "quote": "Attention(Q, K, V )", "color": "blue",
     "comment": "式(1)：QK^T 除以 √dk 再 softmax"},
    {"page": 3, "quote": "composed of a stack", "color": "yellow",
     "comment": "§3.1 编码器与解码器各 6 层"}
  ]
}
```

- `page` 从 1 开始，和阅读器显示一致
- `quote` 一行以内、连续出现；不要跨行
- `color`：`red` / `yellow` / `blue` / `green` / `purple` / `orange` / `gray`

## 命令

| 命令 | 作用 |
|---|---|
| `items --query "标题关键词"` | 找 attachment key |
| `authorize` | 取本地 API key（Zotero 弹窗） |
| `plan --pdf X --plan p.json` | 干跑：只定位，不写库 |
| `write --pdf X --plan p.json --key K` | 写入 |
| `verify --attachment K` | 列出已有批注 |
| `delete --attachment K --key K [--yes]` | 清空（重做批注时用） |

先 `plan` 后 `write`：干跑阶段每条都应是 `OK`，出现 `WARN` 就改 `quote`。

## 排错

| 现象 | 原因 | 解法 |
|---|---|---|
| `cannot reach Zotero at 127.0.0.1:23119` | Zotero 没开，或未勾选「允许其他应用通信」 | 开 Zotero；设置 → 高级 |
| `API key required` | 没带 key，或 key 用 header 传递 | 用 `?key=` 查询参数（脚本已处理） |
| `Invalid or expired API key` | 授权时 `remember: false`，进程退出即失效 | 用 `remember: true`，且授权与写入同一进程 |
| HTTP 200 但条目消失 | 缺 `annotationSortIndex` | 脚本已自动生成 |
| 删除报 428 | 缺 `If-Unmodified-Since-Version` | `delete` 子命令已处理 |
| 高亮位置上下翻转 | 坐标系不同 | PyMuPDF 左上，Zotero 左下；`y' = 页高 - y` |
| `quote not found` | 跨行断字或引号差异 | 换更短的短语，或去掉首尾词 |
| 两栏论文高亮错位 | 跨栏匹配 | 脚本按文本块匹配，已避免 |

## 边界

- 只写高亮（`highlight`）；下划线、便签、图片未实现
- 只支持 Zotero 10.x：老版本没有本地 API 写入能力
- 需要 PDF 已经在 Zotero 库里（按 attachment key 定位）
- 依赖本机 API，不能远程

## License

MIT
