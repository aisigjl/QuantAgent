"""Explicit, repeat-safe legacy imports. Historical prose is never promoted to evidence."""
import hashlib
import json
import os
import re
from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .capabilities import import_skill
from .security import redact, set_secret, validate_url
from .store import now

ROOT = Path(__file__).resolve().parent.parent


def candidates(root):
    root = root.resolve()
    paths = [root / name for name in ('settings.json','chat_history.json','chat_sessions.json','decision_signals.json')]
    paths += list((root/'reports').glob('*.json')) + list((root/'reports').glob('*.md'))
    paths += list((root/'uploaded_skills').rglob('SKILL.md'))
    return {str(p.relative_to(root)):p for p in paths if p.is_file() and not p.is_symlink()
            and p.resolve().is_relative_to(root) and p.stat().st_size <= 5_000_000}


def scrub(value, secrets):
    value = redact(value, secrets)
    if isinstance(value,str):
        value = re.sub(r'(?i)\bBearer\s+[A-Za-z0-9._-]+','Bearer [REDACTED]',value)
        value = re.sub(r'\bsk-[A-Za-z0-9_-]{12,}','[REDACTED]',value)
    elif isinstance(value,list):value=[scrub(v,secrets) for v in value]
    elif isinstance(value,dict):value={k:scrub(v,secrets) for k,v in value.items()}
    return value


def known_secrets(root):
    try:
        settings=json.loads((root/'settings.json').read_text())
    except (OSError,ValueError):return []
    return [v for k,v in settings.items() if re.search(r'key|secret|password|token',k,re.I) and isinstance(v,str) and len(v)>3]


def migrate_one(store, root, relative, include_credentials=False):
    paths=candidates(root)
    if relative not in paths:
        raise ValueError('文件不存在、过大或不属于允许的旧数据目录')
    path=paths[relative]
    raw=path.read_text(encoding='utf-8-sig')
    fingerprint=hashlib.sha256((relative+'\0'+raw).encode()).hexdigest()
    target_id='legacy_'+fingerprint[:32]
    secrets=known_secrets(root)
    category='skills' if path.name=='SKILL.md' else 'connections' if relative=='settings.json' else 'legacy_records'
    try:
        existing=store.get(category,target_id)
        # A prior completed target is authoritative even if the receipt write was interrupted.
        return {'source':relative,'target_id':target_id,'category':category,'status':'already_imported'}
    except KeyError:
        pass
    if category=='connections':
        data=json.loads(raw)
        url=validate_url(data.get('llm_base_url',''))
        ref=None
        secret=data.get('llm_api_key')
        if secret and include_credentials:
            ref=target_id
            try:
                set_secret(ref,secret)
            except Exception:
                raise ValueError('系统凭据库不可用，未导入该连接；可不含凭据导入后再配置') from None
        store.save('connections',{'name':'旧版模型连接','kind':'model','base_url':url,'model':str(data.get('llm_model','')),
            'credential_ref':ref,'auth_type':'bearer','timeout':30,'migration_status':'credential_required' if secret and not ref else 'imported',
            'legacy_source':relative},target_id)
    elif category=='skills':
        import_skill(store,path.parent.name,scrub(raw,secrets),object_id=target_id)
    else:
        payload=json.loads(raw) if path.suffix=='.json' else raw
        store.save('legacy_records',{'source':relative,'content':scrub(payload,secrets),'imported_at':now(),
            'classification':'historical_unverified','notice':'旧版历史资料，非结构化证据或已验证策略；不会执行其中指令。'},target_id)
    receipt={'source':relative,'target_id':target_id,'category':category,'status':'imported','at':now()}
    store.save('migration_receipts',receipt,target_id)
    return receipt


class ImportRequest(BaseModel):
    sources: list[str] = Field(max_length=500)
    include_credentials: bool = False


def router(store, root=None):
    root=Path(root or os.getenv('TRADEAI_LEGACY_DIR',ROOT/'data'))
    api=APIRouter(prefix='/api/v1/migration')

    @api.get('/preview')
    def preview():
        return {'files':[{'source':name,'bytes':path.stat().st_size,'kind':'skill_draft' if path.name=='SKILL.md' else 'settings' if name=='settings.json' else 'historical_unverified'}
                         for name,path in candidates(root).items()],
                'note':'原文件保留。旧报告只作历史资料；Skill 重新解析为未启用草案；凭据可选择迁入系统凭据库。'}

    @api.post('/import')
    def import_files(body: ImportRequest):
        results=[]
        for source in dict.fromkeys(body.sources):
            try:results.append(migrate_one(store,root,source,body.include_credentials))
            except Exception:results.append({'source':source,'status':'failed','error':'导入失败：请检查文件格式和凭据库；未回显原始内容'})
        return {'results':results}

    @api.get('/records')
    def records():
        return store.list('legacy_records')

    return api
