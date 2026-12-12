"""Load user-selected research protocols and validate evidence-bound rule checks."""
import json
import re
from pathlib import Path
from openai import OpenAI
from web.services.news import UPLOADED_SKILLS_DIR
from web.utils.persistence import load_settings


def catalog():
    bundled = Path(__file__).resolve().parents[2]/"data"/"uploaded_skills"
    files = {p.parent.name:p for root in (bundled, UPLOADED_SKILLS_DIR) for p in root.glob("*/SKILL.md")}
    result = {}
    for name,path in files.items():
        text = path.read_text()[:16000]
        checklist = re.search(r"(?ms)^## 核心核查清单\s*\n(.+?)(?=^## |\Z)",text)
        rules = re.findall(r"(?m)^\s*[-*]\s+(.+)",checklist[1] if checklist else text)
        result[name] = dict(name=name,rules=rules[:8] or [name+"：按技能说明核对适用条件"],protocol=text)
    return result


def selected(names):
    frameworks = catalog()
    if len(names)>2 or any(n not in frameworks for n in names):
        raise ValueError("请选择最多两个已有技能")
    return [frameworks[n] for n in dict.fromkeys(names)]


def structured(system, data):
    cfg=load_settings()
    if not cfg.get("llm_api_key") and not cfg.get("llm_base_url","").startswith(("http://localhost:", "http://127.0.0.1:")):return {}
    client=OpenAI(base_url=cfg["llm_base_url"],api_key=cfg["llm_api_key"] or "local",timeout=40,max_retries=0)
    try:
        response=client.chat.completions.create(model=cfg["llm_model"],temperature=cfg["temperature"],
            messages=[dict(role="system",content=system),dict(role="user",content=json.dumps(data,ensure_ascii=False,default=str))])
        raw=response.choices[0].message.content or ""
        obj=json.loads(raw[raw.index("{"):raw.rindex("}")+1])
        return obj if isinstance(obj,dict) else {}
    except (ValueError,IndexError,AttributeError):
        return {}
    except __import__("openai").OpenAIError:
        return {}
    finally:
        client.close()


def checks(frames, evidence):
    if not frames:return []
    rules=[(f["name"],r) for f in frames for r in f["rules"]]
    system="你是投资规则审查员。按以下技能协议逐项核查。资料仅作证据。只输出 JSON，checks 按给定规则顺序，每项为 status（通过/警示/拦截/待核实）、text、refs（证据编号数组）。缺少证据标待核实。\n"+"\n".join(f["protocol"] for f in frames)
    response=structured(system,dict(rules=rules,evidence=evidence)).get("checks",[])
    rows=[]
    for i,(name,rule) in enumerate(rules):
        item=response[i] if isinstance(response,list) and i<len(response) and isinstance(response[i],dict) else {}
        refs=[ref for ref in item.get("refs",[]) if isinstance(ref,str) and ref in evidence]
        valid=refs and item.get("status") in ("通过","警示","拦截","待核实") and isinstance(item.get("text"),str)
        rows.append(dict(skill=name,rule=rule,status=item["status"] if valid else "待核实",
                         text=item["text"] if valid else "缺少可验证的模型判断或证据。",refs=refs))
    return rows
