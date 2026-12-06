# 固定工具使用

Python3.10+；安装依赖：`python -m pip install -r requirements.txt`（建议虚拟环境；安装需要允许联网）。OCR或PDF/Office转换工具不由本requirements自动安装。

在work/result准备article.json、sources/、assets/、quality/report.json，然后：
```
python tools/gareader_toolkit.py build work/result
python tools/gareader_toolkit.py validate work/result
python tools/gareader_toolkit.py pack work/result output/paper.gareader.zip
python tools/gareader_toolkit.py validate output/paper.gareader.zip
```
退出码0表示格式/来源检查通过且参考文献启发式未发现疑点，2为检查失败，3为 review_required（需核对文本疑点）。text_integrity 列出单元、页码和原因；no_flags 不证明转录准确或学术正确。build/pack 返回3时可能已生成文件，先保留文件并完成独立核对，不反复覆盖或直接宣称交付通过。输出是可读JSON。pack要求目标不存在，避免覆盖旧成品，输出放result目录外。输出目录不能混入临时日志或python脚本，build会拒绝未知文件。

builder生成的是无脚本、图片自包含的HTML静态预览，提供目录、表格/公式及CSS主题开关；完整网站的12—40px、PDF.js、批注、登录和评分由网站实现，预览不假装具有这些服务端功能。preview.css仍随包保留便于检查风格。

manifest SHA256对非manifest文件逐一生成。pack固定ZIP成员时间使相同输入可重复打包；生成后再次validate。字段级错误应按Schema路径修复，不删校验规则。原生来源检查核对 PDF 页数、图片解码和来源定位，但不证明文字顺序或学术正确；病毒检测、生产并发和账号权限不在本离线工具的检查范围。网站另行执行受隔离保护的来源检查与访问控制。

制作包输入准备：网站需要实现task打包。tools/make_task.py是离线参考入口，可把一份PDF或DOCX及本工具材料合成一个任务ZIP；它不翻译、不OCR、不自动启动任何代理。
