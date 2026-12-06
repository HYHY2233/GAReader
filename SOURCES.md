# 资料来源

`examples/` 保留了开发时使用的两篇用户提供的示例论文。每篇含自包含双语 HTML、原文 PDF 和段落映射 JSON。复制过程中保持文件字节不变，原始哈希与结构基线见 `reference_audit.json`。

| 示例 | 路径 | 用途 |
| --- | --- | --- |
| IDAES 过程建模框架与模型库 | `examples/idaes/` | `idaes-pair-v1` 格式、图表与 MathML 的导入回归 |
| 柔性合成氨过程的仿真与模型预测控制 | `examples/ammonia/` | `ammonia-pair-v2` 格式、复杂公式与跨段表格的导入回归 |

示例论文的作者、出版来源、参考文献和原文权利声明保留在文件中；译文的来源与补充说明也保留在 HTML 中。程序仓库公开不改变这些资料各自的授权范围。格式与内容指纹检查不代表译文经过重新人工审校。

历史交接文档、个人环境信息、中间翻译稿和运行数据不属于本公开源码包。

v5 的固定制作材料 `app/library/production_kit/`、中文演示结果
`app/resources/v5/zh_standard.gareader.zip` 和 `specs/v5/` 来自用户提供的
`GAReader_v5_Codex_and_Chinese_Example.zip`（SHA-256：
`73b282010b542da96807b2b463a1f1f7d9d53adf870f16015c01fe83a95e2b4c`）。
中文材料是原创格式演示，明确不是已发表论文或真实装置数据。参考包中的旧验收记录
不代表本站已经通过验收；本轮独立运行结果记录在 `APP_TEST_REPORT.md`。
扫描输入与黄金答案只用于隔离验收，不进入正式论文库。

技术文档：[Django 5.2](https://docs.djangoproject.com/en/5.2/)、[Waitress](https://docs.pylonsproject.org/projects/waitress/en/stable/)、[WhiteNoise](https://whitenoise.readthedocs.io/en/stable/django.html)、[MDN Window.open](https://developer.mozilla.org/en-US/docs/Web/API/Window/open)。
