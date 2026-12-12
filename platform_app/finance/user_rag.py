"""Local document parsing, weighted Chinese full-text search and source anchors."""
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile
from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from ..store import now, uid
from web.services import news


def init(store):
    with store.db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS user_knowledge_docs(
            id TEXT PRIMARY KEY, filename TEXT, uploaded_at TEXT, chunks INTEGER,
            tags TEXT DEFAULT '', symbol TEXT DEFAULT '', enabled INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS user_knowledge_chunks(
            id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT, location TEXT, excerpt TEXT);
        CREATE INDEX IF NOT EXISTS knowledge_doc ON user_knowledge_chunks(doc_id);
        CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_search USING fts5(title,terms);
        """)


def terms(text):
    tokens = []
    for word in re.findall(r"[a-zA-Z0-9]+|[\u3400-\u9fff]+", text.lower()):
        if word.isascii() or len(word) == 1:
            tokens.append(word)
        else:
            tokens.extend(word[i:i+2] for i in range(len(word)-1))
    return tokens


def sections(filename, data):
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        for i, page in enumerate(PdfReader(BytesIO(data)).pages, 1):
            yield f"第 {i} 页", page.extract_text() or ""
    elif ext == ".docx":
        from docx import Document
        with ZipFile(BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 64_000_000:
                raise ValueError("解压后资料过大")
        doc = Document(BytesIO(data))
        heading, paragraphs = "第 1 节", []
        for p in doc.paragraphs:
            if p.style.name.startswith("Heading"):
                yield heading, "\n".join(paragraphs)
                heading, paragraphs = p.text, []
            paragraphs.append(p.text)
        yield heading, "\n".join(paragraphs)
    elif ext in {".md", ".txt", ".csv"}:
        for i, section in enumerate(re.split(r"(?m)(?=^#{1,6} )", data.decode("utf-8-sig")), 1):
            if section.strip():
                yield section.splitlines()[0][:100] if section.startswith("#") else f"第 {i} 节", section
    else:
        raise ValueError("支持 PDF、DOCX、Markdown、CSV 和 TXT")


def chunks(text):
    text = text.strip()
    while len(text) > 600:
        stop = max(text.rfind(mark, 400, 600) for mark in ("\n", "。", "！", "？", ". "))
        stop = stop + 1 if stop >= 400 else 600
        yield text[:stop]
        text = text[stop-80:]
    if text.strip():
        yield text


def index_document(store, filename, data):
    try:
        rows = [(loc, part) for loc, text in sections(filename, data) for part in chunks(text)]
    except Exception as exc:
        raise ValueError("无法解析正文，请上传可读取的 PDF、DOCX 或 UTF-8 文本") from exc
    if not rows:
        raise ValueError("未提取到正文，扫描件请先进行文字识别")
    ident = uid()
    with store.db() as db:
        db.execute("INSERT INTO user_knowledge_docs(id,filename,uploaded_at,chunks) VALUES(?,?,?,?)",
                   (ident, filename, now(), len(rows)))
        for location, excerpt in rows:
            row = db.execute("INSERT INTO user_knowledge_chunks(doc_id,location,excerpt) VALUES(?,?,?)",
                             (ident, location, excerpt))
            db.execute("INSERT INTO knowledge_search(rowid,title,terms) VALUES(?,?,?)",
                       (row.lastrowid," ".join(terms(filename)), " ".join(terms(excerpt))))
    return dict(id=ident, chunks=len(rows))


def retrieve_knowledge(store, query, symbol=None, top_k=5, books=True):
    words = list(dict.fromkeys(terms(query + " " + (symbol or ""))))[:80]
    with store.db() as db:
        hits = db.execute("""
        SELECT c.id,c.excerpt,c.location,d.filename FROM knowledge_search
        JOIN user_knowledge_chunks c ON c.id=knowledge_search.rowid
        JOIN user_knowledge_docs d ON d.id=c.doc_id
        WHERE knowledge_search MATCH ? AND d.enabled
        ORDER BY (d.symbol=? AND d.symbol!='') DESC,bm25(knowledge_search,3,1),c.id LIMIT ?
        """, (" OR ".join('"'+w+'"' for w in words),symbol,top_k)).fetchall() if words else []
    result = [dict(ref=f"K{i}", source=r["filename"]+" · "+r["location"], excerpt=r["excerpt"],
                   url=f"/api/v1/knowledge/chunks/{r['id']}") for i,r in enumerate(hits,1)]
    if books:
        for i,row in enumerate(news.search_finance_books(query,top_k=2).get("results",[]),1):
            result.append(dict(ref=f"B{i}",source=f"{row['book']} · 第 {row.get('page','—')} 页",excerpt=row["excerpt"]))
    return result


class Update(BaseModel):
    tags: str | None = None
    symbol: str | None = None
    enabled: bool | None = None


def router(store):
    init(store)
    api = APIRouter(prefix="/knowledge")
    @api.post("/upload")
    def upload(file: UploadFile):
        data = file.file.read(16_000_001)
        if len(data)>16_000_000:
            raise HTTPException(413,"单份资料限 16 MB")
        return index_document(store,Path(file.filename or "").name,data)
    @api.get("/docs")
    def docs():
        with store.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM user_knowledge_docs ORDER BY uploaded_at DESC")]
    @api.patch("/docs/{ident}")
    def update(ident: str, body: Update):
        fields=body.model_dump(exclude_none=True)
        with store.db() as db:
            if fields and not db.execute("UPDATE user_knowledge_docs SET "+",".join(k+"=?" for k in fields)+" WHERE id=?",(*fields.values(),ident)).rowcount:
                raise HTTPException(404,"资料不存在")
        return {"ok":True}
    @api.delete("/docs/{ident}")
    def remove(ident: str):
        with store.db() as db:
            db.execute("DELETE FROM knowledge_search WHERE rowid IN (SELECT id FROM user_knowledge_chunks WHERE doc_id=?)",(ident,))
            db.execute("DELETE FROM user_knowledge_chunks WHERE doc_id=?",(ident,))
            db.execute("DELETE FROM user_knowledge_docs WHERE id=?",(ident,))
        return {"ok":True}
    @api.get("/chunks/{ident}", response_class=PlainTextResponse)
    def source(ident:int):
        with store.db() as db:
            row=db.execute("SELECT filename,location,excerpt FROM user_knowledge_chunks JOIN user_knowledge_docs ON doc_id=user_knowledge_docs.id WHERE user_knowledge_chunks.id=?",(ident,)).fetchone()
        if not row:raise HTTPException(404,"原文已删除")
        return "\n\n".join(row)
    return api
