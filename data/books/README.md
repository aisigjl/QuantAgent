# 书籍资料

本目录随仓库提供两本原始 PDF：

- `金融市场技术分析(（美）约翰·墨菲).pdf`
- `交易心理分析(马克道格拉斯).pdf`

预构建的检索语料位于 `data/knowledge/books.jsonl`，构建元数据位于
`data/knowledge/books_meta.json`。安装项目依赖后可直接使用书籍检索，
无需先运行 OCR 或重新构建。

修改或新增书籍后，在项目根目录运行 `python scripts/build_book_knowledge.py`。
新增文件还需加入脚本中的 `PDF_FILES` 列表。构建所需外部工具和详细步骤见
[项目 README](../../README.md#书籍与知识库)。
