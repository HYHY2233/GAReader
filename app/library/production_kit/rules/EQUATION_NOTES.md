# 公式阅读辅助（可选；不增加坐标或绘图任务）

继续使用原有静态 MathML，保留公式表达、编号、原文和来源。不要为此再转一套 LaTeX。已有可靠 MathML 直接复用；图片公式仅在实际识别并对照后结构化，识别不可靠就保留原图与来源，不伪造逐符号定位。

复杂公式或陌生符号值得解释时，可在 equation 单元的 `equation_notes` 中提供中文阅读辅助；不要求每条简单公式都填。图片公式可把相同字段放在其 figure 单元上，网站显示符号表，但不假装能点击图片文字。已有文章不会自动重翻；读者可人工添加公式对象批注。

使用该可选字段时将 article.json 的 `version` 设为 `1.1`。结果 ZIP 容器 `manifest.package_version` 仍为 `1.0`，结构未变。没有该字段的旧 article 1.0 仍完整支持；不要给旧包强补说明。网站内部既有标准正文存储族与身份不变。

只写结构化说明；不输出像素坐标、SVG、连线布局或浏览器代码。公式绘制、缩放和有限符号连线由网站负责。

```json
"equation_notes": {
  "summary": {"zh":"这条公式描述流量与压差的关系；这是阅读解释，不是额外的实验结论。", "basis":"explanation", "source_refs":[]},
  "symbols": [
    {"symbol":"p", "meaning_zh":"压力", "unit":"Pa", "basis":"source", "source_refs":[{"source_id":"primary","page_index":1,"locator":"公式下方 where 段落","precision":"page"}]},
    {"symbol":"C", "meaning_zh":null, "unit":null, "basis":"unknown", "source_refs":[]}
  ],
  "steps": [{"zh":"可先把右侧乘积视为一个整体，再看各系数的作用。", "basis":"explanation", "source_refs":[]}],
  "conditions": [{"zh":"原文明确列出的适用假设，按实际原文填写。", "basis":"source", "source_refs":[{"source_id":"primary","page_index":1,"locator":"公式前的假设说明","precision":"page"}]}]
}
```

以上仅为字段写法，不能把示例定义、单位、页码或物理含义复制到不相干论文。`summary`、`symbols`、`steps`、`conditions` 均可省略。空对象不产生冗长空面板。

- `basis=source`：原文明示，必须给真实 `source_refs`；保留原文给定单位，不能按常识补单位。
- `basis=explanation`：供理解的解释或推论，网页独立标注“阅读解释”，不能说成作者原话或已证明结论。符号条目的 `unit` 必须为 null。
- `basis=unknown`：原文未说明。符号 `meaning_zh` 与 `unit` 均为 null；不要猜。可以省略整条说明。
- `symbol` 填公式里实际显示的符号文本，例如 `ρ`，不另造 LaTeX。相同字形在同一公式含义不同，可用多条同名符号加 `context_zh` 说明各自语境；网站会降级符号表，不自动选位置。
- 每公式最多 64 个符号、12 个分项、12 个条件；每说明最多 1200 字，符号含义最多 400 字，来源最多 8 项。只提供必要解释。

网页仅对**同一公式内、符号表中唯一的精确 `<mi>` 字形匹配**启用单条连线；重复出现且同一释义的字形可逐个选中。带上下标或重音的主体不会按裸字形连接到其他含义；复合上下标、LaTeX 片段、歧义同名、无法匹配字形以及图片均回退符号表，不猜坐标，不将形状匹配当成科学正确性证明。

制作后对照原文检查正负号、上下标、变量定义、单位和条件。在 quality/report.json 的现有 checks 中记录 `equation_notes` 的实际核对范围和状态；未检查写 not_run，发现疑点写 issues。结构校验和网页连线不能代替学术复核。完成后照常 build、validate、pack。

## 原图 / 公式注释对照
需要原图对照时可另提供 equation_original={"path":"assets/equation-1.png","source_refs":[真实来源引用]}，限 article 1.1 的 equation/figure 单元。裁图必须来自输入原文件的实际页面渲染或原嵌入图像，保留原文件、清楚记录真实页码/位置，不改公式内容。不能将 MathML/LaTeX 重绘截图称为原图；不要求模型提供像素坐标。PNG/JPEG/WebP 资源必须列入 manifest，按现有大小/解码安全规则检查。无可靠裁图可省略，旧包无需补图；网页明确暂无原图并提供原文入口。制作原图不是必须，无法追溯时不猜。
