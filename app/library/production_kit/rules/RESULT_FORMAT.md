# GAReader 标准结果协议 1.0

本协议是拟接入GAReader v5的新契约，现有旧双语HTML适配器不直接接受它。可信定义是本包schemas/*.schema.json加此处语义约束；纯schema合格不足以证明内容完整。

## 目录和身份
根文件manifest.json、article.json、preview.html、preview.css、quality/report.json；sources/存只读PDF/DOCX，assets/存PNG/JPEG/WebP。ZIP直接从这些文件起，不外套一层目录，不显式写目录成员。一个结果包一篇论文。manifest不列自身以免循环hash，files必须正好列出其它全部文件，每项path/bytes/sha256；不放脚本或新schema。

- manifest.package_type固定gareader.result；package_version=1.0；toolkit_version实际值。
- article.format=gareader.article；原论文 version=1.0，使用可选公式说明或原图字段时用1.1（见 EQUATION_NOTES.md）；规范模式使用1.2，同时支持1.1公式字段。document_key是本任务稳定本地标识，不是网站主键也不是授权令牌。
- mode：zh_original / translated。source_language采用BCP47主要源语言。zh_original.title.zh和全部text.zh为null，不能复制中文作为译文。
- title.source为原题，title.zh外文时有中文；authors列表未知为空；year/doi未知null，不伪造。
- scope.kind=full或explicit_partial并写description；is_demo仅演示为true，正式论文false。不能把工作中的半成品随便改explicit_partial绕过全文要求。
- 新包用 rules/tag-vocabulary.json 的稳定候选ID写 tags，并同时提供 tag_vocabulary_version；不要把候选ID当数据库ID。旧包缺少两字段时仍兼容 suggested_tags 字符串建议。人工修改按网站原规则保留。

## sources
每源id唯一，path在sources/，role为primary、authoring、supplement、derived_preview或ocr_derivative；恰好一个primary。language、media_type、真实sha256、page_count（DOCX无稳定页数可null）、derived_from（无则null）。派生链不自指/循环，原PDF字节不覆盖。原文PDF和OCR派生PDF坐标不能无转换混用。软件生成的Word版式预览必须声明派生关系。

## units
有序内容单元，不是随意DOM节点。id只用小写ASCII稳定标识（如p-001、table-b-9）；kind：heading、paragraph、list_item、figure、table、equation、note、reference、footnote。每个单元text、source_refs、provenance必填；source内容需来源，editorial不伪造来源。标题本身来自title；单位标题可重复文字但不能重复ID。

text={source:Inline[], zh:Inline[]或null}。外文正文必须成对；reference可以只保留原条目。非英语不叫英文。原文和中文都显示时，以同一个unit和两份representation关联；图/表/公式共享内容只存一份。

Inline支持：
- {t:text|strong|em|sup|sub|code,value:非空文字}
- {t:math,mathml:安全静态MathML,alt:语义说明}
- {t:xref,target:已有unit_id,label:显示字}
- {t:link,url:http/https地址,label:显示字}
普通文字不允许直接写HTML；t=math是唯一受限数学XML入口。JSON中文UTF-8，不使用Markdown围栏包装JSON文件。

heading需level 1—6；figure需asset={path,alt}；equation需math={mathml,alt,latex:null或原表示}，编号存label；table需table={rows,cols,cells}。cell={row,col,rowspan,colspan,header,text}；网格从0开始，单元格完整覆盖不重叠。表题/图题用unit.text。普通kind不可携带asset/table/math装错对象。

source_refs每条={source_id,page_index:0基或null,locator:人类可读位置,precision:page|block|unmapped,quote:可选原引用}。PDF page_index是物理文件索引，和印刷页码分开写。DOCX可用locator描述段落/表号且page_index=null。示例只声明页级来源，不能为截图编造精确bbox。生产端根据原文件提取/已验证OCR建立内部细粒度映射，源定位提示不是信任证书。

原文一段跨页可多source_refs；源码修订中未修改的单元保留ID。每个批注source_segment消费自己的映射；重复短语不可只按第一次出现锚定。

## quality/report.json
format=gareader.quality；version=1.0；同document_key。
production.method描述实际方法；ocr_status=performed/not_required/not_run；translation_status同；human_review=not_performed或performed_with_record；review_record有证据说明或null。来源已由作者生成的格式示例可coverage.status=authored_demo，但真实论文不能用此项跳过检查。
coverage.scope与article一致，source_pages总清点页数（无稳定页可null），status=checked/not_run/authored_demo；excluded每条locator/reason，只排除重复页眉等非正文或明确scope之外材料，不能隐藏漏译。
checks包含name/status/detail；issues包含code/severity(warning/blocker)/unit_id/null/message。任何failed检查或未解决blocker不得完成发布。警告由上传者具体确认，仍不代表学术审核。

## 输出一致性
article.json唯一权威；从固定builder生成preview，manifest最后生成。任何内容变更后重新build+validate+pack；不能只改HTML不改JSON。服务器只使用自己的受信schema和renderer，不能把上传的preview、report甚至工具版本当可信结论。

本包参考工具只静态验证，不验证PDF解码安全、不执行OCR、不调用翻译模型、不接入网站。生产服务需实现隔离与完整端到端流程。格式1.0若扩展字段须版本升级及双端测试，不允许AI私加schema字段再说合法。

## 一致标签（候选表 2026.10.1）
读取 rules/tag-vocabulary.json，在翻译时根据真实内容选择 0—5 个标签，将稳定 ID 写入 article.json 的 tags 数组，tag_vocabulary_version 写为 2026.10.1。标签区分对象、方法、主题，勿同时选择同义词；无合适候选时 tags=[]。suggested_tags 保留为空数组或最多 5 个中文标准名；不要编造无关标签。网站读取标签，读者后续可以修改；旧包无需补字段。

tags 与 tag_vocabulary_version 必须同时提供或同时缺省。只要 tags 字段存在，它就是本次候选选择的唯一依据，显式空数组表示选择零项；suggested_tags 即使与它冲突也不补充标签。只有完全缺少这两个新字段的旧包才读取 suggested_tags。未知版本、无效 ID 或非数组一律拒绝，不回退旧建议。重新导入的候选选择不清空网站已有人工标签或人工删除记录。

兼容旧协议：suggested_tags 是非空字符串组成的建议列表，允许重复、超过 5 条或较长文字，不将新 tags 的明确选择上限反向用于它。网站保留原始建议，规范化/同义去重后仅匹配安全启用的词条；可用项超过 5 个时不自动勾选，预览中明确提示用户选择 0—5 个。长文字、不安全或未匹配建议不作为网站标签创建；预览的有界展示会标明截取，原文不删除。新版制作仍应优先使用最多 5 个稳定 ID 的 tags。

## 可选公式阅读辅助
参见 EQUATION_NOTES.md。保留 MathML 和公式编号；复杂公式可用 article 1.1 的 equation_notes 提供中文释义、符号、原文单位及出处。原文明示/阅读解释/未知分别标记，不要求模型出坐标或SVG。不含此字段的 article 1.0 及其结果 ZIP 保持兼容；ZIP 容器协议仍为 1.0。数学格式与原标准存储族不变，不能把两种版本混淆。


## 可选规范模式
规范制作任务见 SPECIFICATION_TRANSLATION.md；article 1.2 增加 document_type 与 page_keywords，manifest 同步 document_type。旧论文 1.0/1.1 不要求逐页术语表。关键术语表是辅助内容，不替代原文完整性、条款语义或质量记录。
