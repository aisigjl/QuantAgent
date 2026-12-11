"""Local research instructions and immutable, per-run mounting records."""

import hashlib
import re
import sqlite3
from uuid import uuid4, uuid5, NAMESPACE_URL

import yaml
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from typing import Literal
from ..store import now
from .quality import fingerprint

Stage = Literal["pre_research", "factor_screen", "announcement_review", "risk_check"]
BUILTINS = [
    (
        "source-pages",
        "公告原文页码锚定",
        "announcement_review",
        "逐条标明公告出处和页码。",
        "复核引用段落、公告名称、披露时间与原文页码。",
        False,
    ),
    (
        "event-paths",
        "事件图谱传导分析",
        "announcement_review",
        "沿证据关系核查事件影响。",
        "按日期核对传导路径、暴露权重和时间衰减。",
        False,
    ),
    (
        "time-boundary",
        "无未来函数安全守卫",
        "factor_screen",
        "仅使用信号日已公开的数据。",
        "拒绝未来引用，核对披露可用时间与收盘信号边界。",
        True,
    ),
    (
        "risk-budget",
        "账户硬风控预算核查",
        "risk_check",
        "复核下单数量、现金与风险预算。",
        "按冻结账户核查含费用止损、仓位上限与 T+1 可卖数量。",
        True,
    ),
]


class Skill(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    stage: Stage
    instructions_md: str = Field(min_length=1, max_length=16000)
    description: str = Field(default="", max_length=300)
    slug: str | None = Field(default=None, pattern=r"^[\w-]{1,90}$")
    enabled: bool = True


def init(store):
    with store.db() as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS user_skills(id TEXT PRIMARY KEY,slug TEXT UNIQUE NOT NULL,name TEXT NOT NULL,description TEXT NOT NULL,source TEXT NOT NULL,stage TEXT NOT NULL,instructions_md TEXT NOT NULL,enabled INTEGER NOT NULL,locked INTEGER NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)"""
        )
        for slug, name, stage, desc, body, locked in BUILTINS:
            db.execute(
                "INSERT OR IGNORE INTO user_skills VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    str(uuid5(NAMESPACE_URL, "tradeai/skills/" + slug)),
                    slug,
                    name,
                    desc,
                    "builtin",
                    stage,
                    body,
                    1,
                    locked,
                    now(),
                    now(),
                ),
            )


def rows(store):
    with store.db() as db:
        return [
            dict(dict(r), enabled=bool(r["enabled"]), locked=bool(r["locked"]))
            for r in db.execute(
                "SELECT * FROM user_skills ORDER BY source,created_at,id"
            )
        ]


def mounted(store, ids):
    items = rows(store)
    chosen = set(ids or [])
    if chosen - {s["id"] for s in items}:
        raise ValueError("所选 Skill 已删除，请刷新列表")
    result = []
    for s in items:
        if s["locked"] or (s["enabled"] if ids is None else s["id"] in chosen):
            record = {
                k: s[k]
                for k in (
                    "id",
                    "slug",
                    "name",
                    "stage",
                    "description",
                    "instructions_md",
                )
            }
            result.append({**record, "version_digest": fingerprint(record)})
    return result


def new_skill(store, body):
    ident = str(uuid4())
    slug = body.slug or re.sub(r"[^\w-]+", "-", body.name.lower()).strip("-") or ident
    with store.db() as db:
        try:
            db.execute(
                "INSERT INTO user_skills VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    ident,
                    slug,
                    body.name,
                    body.description,
                    "custom",
                    body.stage,
                    body.instructions_md,
                    body.enabled,
                    False,
                    now(),
                    now(),
                ),
            )
        except sqlite3.IntegrityError:
            raise ValueError("Skill 标识已存在，请更换名称或标识") from None
    return {"id": ident, "slug": slug}


def issue(field, message):
    return JSONResponse(
        {
            "code": "SKILL_VALIDATION_FAILED",
            "message": message,
            "field_errors": [{"field": field, "reason": message}],
        },
        422,
    )


def router(store):
    init(store)
    api = APIRouter(prefix="/api/v1/finance/skills")

    @api.get("")
    def listing():
        items = rows(store)
        from .contracts import skill_catalog
        return {"items": items, "research_tools":skill_catalog(), "enabled_count": sum(s["enabled"] for s in items)}

    @api.post("")
    def create(body: Skill):
        return new_skill(store, body)

    @api.post("/import-md")
    async def load(request: Request):
        if "multipart" in request.headers.get("content-type", ""):
            form = await request.form()
            file = form.get("file")
            if not hasattr(file, "read"):
                return issue("file", "请选择 Markdown 文件")
            try:
                text = (await file.read(64001)).decode("utf-8-sig")
            except UnicodeDecodeError:
                return issue("file", "请使用 UTF-8 编码")
        else:
            payload = await request.json()
            text = payload.get("markdown") if isinstance(payload, dict) else None
        if not isinstance(text, str) or len(text) > 20000:
            return issue("markdown", "请提供 20000 字以内的 Markdown")
        match = re.fullmatch(
            r"---[ \t]*\n(.*?)\n---[ \t]*\n(.*)",
            text.replace("\r\n", "\n").lstrip("\ufeff"),
            re.S,
        )
        if not match:
            return issue("frontmatter", "请用两行 --- 包围文件头，并在下方填写规则正文")
        try:
            meta = yaml.safe_load(match[1])
        except yaml.YAMLError:
            return issue("frontmatter", "文件头 YAML 格式不正确")
        if not isinstance(meta, dict):
            return issue("frontmatter", "文件头应包含名称、说明和适用环节")
        for key in ("name", "description", "stage"):
            if not isinstance(meta.get(key), str) or not meta[key].strip():
                return issue(key, "缺少或无效的 " + key)
        try:
            body = Skill.model_validate({**meta, "instructions_md": match[2]})
        except ValidationError as e:
            return issue(str(e.errors()[0]["loc"][0]), "请检查此字段的内容与长度")
        return new_skill(store, body)

    def get(db, ident):
        row = db.execute("SELECT * FROM user_skills WHERE id=?", (ident,)).fetchone()
        if not row:
            raise HTTPException(404, "Skill 不存在")
        return row

    @api.put("/{ident}")
    def edit(ident: str, changes: dict):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = get(db, ident)
            if row["source"] == "builtin" and set(changes) - {"enabled"}:
                raise HTTPException(400, "内置规则只读")
            values = Skill.model_validate(
                {**{k: row[k] for k in Skill.model_fields}, **changes}
            )
            if row["locked"] and not values.enabled:
                raise HTTPException(400, "核心安全守卫必须保持启用")
            try:
                db.execute(
                    "UPDATE user_skills SET name=?,slug=?,description=?,stage=?,instructions_md=?,enabled=?,updated_at=? WHERE id=?",
                    (
                        values.name,
                        values.slug or row["slug"],
                        values.description,
                        values.stage,
                        values.instructions_md,
                        values.enabled,
                        now(),
                        ident,
                    ),
                )
            except sqlite3.IntegrityError:
                raise ValueError("Skill 标识已存在") from None
        return {"id": ident}

    @api.delete("/{ident}")
    def delete(ident: str):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if get(db, ident)["source"] == "builtin":
                raise HTTPException(400, "内置 Skill 必须保留")
            db.execute("DELETE FROM user_skills WHERE id=?", (ident,))
        return {"deleted": ident}

    @api.get("/{ident}/export-md")
    def export(ident: str):
        with store.db() as db:
            row = get(db, ident)
        meta = {k: row[k] for k in ("slug", "name", "description", "stage")}
        return Response(
            "---\n"
            + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
            + "---\n"
            + row["instructions_md"]
            + "\n",
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="skill-{ident}.md"'},
        )

    return api
