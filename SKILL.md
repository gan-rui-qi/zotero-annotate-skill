---
name: zotero-annotate
description: Write Zotero highlights and comments from a JSON annotation plan into a PDF already in a local Zotero library. Use when the user asks to annotate or highlight a paper in Zotero, wants key points marked while reading, or asks for an AI reading of a PDF as Zotero annotations.
---

# Zotero 批注写入

把「页号 + 原文句子 + 中文批注」写成 Zotero 的原生高亮，用户在 Zotero 阅读器里直接看到，可搜索、可编辑、可导出。

## 前置检查

一次做完，不用重复：

- Zotero **10.x 正在运行**（本地 API 在 `127.0.0.1:23119`）
- Zotero 设置 → 高级 → 勾选「允许其他应用与本机 Zotero 通信」
- `python -c "import pymupdf"` 有输出；否则 `pip install pymupdf`
- 脚本：`scripts/zotero_annotate.py`（本 skill 目录下）

## 批注计划格式

```json
{
  "attachment": "EG86P5HN",
  "annotations": [
    {"page": 1, "quote": "heavy human burden", "color": "red", "comment": "核心问题：规约成本才是瓶颈"},
    {"page": 8, "quote": "implies the post-condition", "color": "yellow", "comment": "推理核心"}
  ]
}
```

- `page` 从 **1** 开始，和 PDF 阅读器显示一致
- `quote` 选**一行以内**的短句。跨行会被 PDF 断字（`im-posing`）打断，匹配失败
- `color` 取 `red` / `yellow` / `green` / `blue` / `purple` / `orange` / `gray`
- `comment` 写中文短句，一句话说清"为什么标它"

## 配色约定

| 颜色 | 语义 | 条数 |
|---|---|---|
| `red` | 全文重点：这篇论文的核心主张、核心洞察、核心局限 | 3–4 条 |
| `yellow` | 章/节重点：某一章或某一小节的关键机制、数字、结论 | 论文 8–12 条；综述每小节 2–3 条 |
| `blue` | 关键公式与定义：模型等式、符号定义、损失函数 | 2–5 条 |
| `green` | 图表与正文呼应：每张图一条图注 + 一条正文引用 | 图数 × 2 |
| `orange` | 次重点：三级标题（小节下一级）的核心内容 | 每个三级标题 1 条 |

排布规则（按优先级）：

- **重要章节可以有多条黄色。** 先判断哪几节真正承载贡献（通常是方法节与实验节），这些节每节给 2–3 条黄；背景、相关工作这类过场节可以不给。
- **综述按小节计。** 综述（survey）的黄色以「小节」为单位：每个小节 2–3 条，覆盖全文；不要只堆在开头几节，章节标题本身也可作为其中一条。
- **黄色要承载整节信息。** 不要机械取小节第一句：那一句通常只是过渡或定义。应通读该小节，挑出真正的结论句、对比句或数字句；批注写这一节解决了什么，而不是复述标题。
- **三级标题用橙色。** 综述常有三层结构（如 4.2.1）；在黄色的小节批注之下，用橙色标每个三级标题的核心内容，形成「章/节 → 子节」的层次。
- **红色控制在 3–4 条。** 多了等于没有重点。
- **并列条目成组标。** 论文的三条 insight、四个贡献属于同一层级；只标其中一部分，等于暗示其余不重要。

蓝色标公式时，`quote` 指向公式本身（如 `MultiHead(Q, K, V )`）；公式无法被文本匹配时，退化到它上方那句"我们定义……"并注明是第几式。

图表成对标注：图注说明「图里有什么」，正文说明「为什么在这里看它」，两条都标绿。**表格同属绿色**：`comment` 必须写清「比较了哪些工作、看什么维度、该得出什么」，不能写成「表 X 图注」。

公式标在**定义处**，不标首次提及的引言段。同一套推理规则（定义 / 组合 / 合并 / 分支）要成组标全，否则读者会以为缺的那条不重要。

## 综述与长文

综述（survey）和小节多的长文，单次通读会退化成「标题翻译」：`quote` 全是小节第一句，`comment` 只是标题的译文。按下面的方式做：

1. **分块并行。** 每 5–10 页一个子 agent（或一次独立阅读），各自只读自己那几页并产出一份 JSON；最后按 `page` + `quote` 合并去重。单 agent 读 70 页只能抽样，分块后才可能逐段找结论句。
2. **黄色按小节，不按章。** 每个二级小节（如 4.2）2–3 条，覆盖全文；只堆在开头几节，后面的内容等于没标。
3. **橙色按三级标题。** 出现 `4.2.1` 这类子节时，每个给 1 条，形成「章 → 节 → 子节」三层；`comment` 写该子节给出了什么（数据集？编码方法？评测？）。
4. **表格单独解释。** 每张表标绿，并写清比较维度与结论，供读者跳转或引用。
5. **红色由首尾章负责。** 引言与结论各出 2 条候选，合并后裁到 3–4 条——每块各自封「全文重点」会失控。

判断标准：把任意一条批注单拎出来，读者应能说出「这一节解决了什么」；若只能读出标题的意思，说明没读正文。

## 流程

1. **找 attachment key**

   ```bash
   python scripts/zotero_annotate.py items --query "论文标题关键词"
   ```

   输出里 `attachment` 类型那一行就是 key。完成判据：拿到形如 `EG86P5HN` 的 8 位 key。

2. **写计划文件**，放到临时目录，不要污染仓库。

3. **干跑**（不写库）

   ```bash
   python scripts/zotero_annotate.py plan --pdf X.pdf --plan plan.json
   ```

   完成判据：每条都是 `OK`，没有 `WARN`。有 `WARN` 就改 `quote` 或去掉那条，直到干净。

4. **授权并写入**

   ```bash
   KEY=$(python scripts/zotero_annotate.py authorize)
   python scripts/zotero_annotate.py write --pdf X.pdf --plan plan.json --key "$KEY"
   ```

   授权时 Zotero 会弹窗，**必须提醒用户去点「允许」**，否则命令会挂 300 秒后超时。

5. **核对**

   ```bash
   python scripts/zotero_annotate.py verify --attachment EG86P5HN
   ```

   完成判据：条数与计划一致。

## 重做批注

已有批注要整体替换时，先清空再写，否则新旧会叠在一起：

```bash
python scripts/zotero_annotate.py delete --attachment EG86P5HN --key "$KEY"
python scripts/zotero_annotate.py delete --attachment EG86P5HN --key "$KEY" --yes
```

第一条只列出将要删除的条目，第二条才真删。删除前先向用户确认条数。

## 六个坑

| 坑 | 现象 | 做法 |
|---|---|---|
| key 一次性 | `Invalid or expired API key` | 授权时带 `remember: true`，并在**同一个进程**里立刻写入 |
| key 传递方式 | 用 header 报 `API key required` | 用 query 参数 `?key=` |
| 缺排序字段 | HTTP 200，但条目进 `failed` | 必须给 `annotationSortIndex`，格式 `00003\|004851\|001237` |
| 坐标原点 | 高亮上下翻转 | PyMuPDF 左上原点，Zotero 左下；`y' = 页高 - y` |
| 删除报 428 | `If-Unmodified-Since-Version not provided` | 删除必须带条目版本号，`delete` 子命令已处理 |
| 库内批注超过 100 条 | `verify` 少算或漏列 | 脚本已按 `start=` 翻页；不要用单次 `limit=100` 查询 |

## 写入前的告知

写之前告诉用户：**几条红色、几条黄色、分别在第几页**。用户确认后再执行 `write`。

## 边界

- 只能写高亮（`highlight`）。`underline` / `note` / `image` 走同一套 API，本脚本没做
- 不支持低于 10.x 的 Zotero：老版本没有本地 API 写入能力
- 需要 PDF 已经在 Zotero 库里（脚本按 attachment key 定位）。外部 PDF 先用 Zotero 拖进去
