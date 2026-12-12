from . import factor_dsl as dsl, frameworks


def generate(body):
    prompt=str(body.get("prompt","")).strip()[:2000]
    if not prompt:raise ValueError("请输入因子假设")
    system=("生成可回测因子，仅返回 JSON name、plain_explanation、dsl_expression、logic_steps。"
            "各时序窗口只取正整数。禁止未来引用、任意 Python 调用、属性和日期切片。"
            f"字段 {sorted(dsl.FIELDS)}；算子和参数数量 {dsl.ARITY}。")
    request=dict(hypothesis=prompt,horizon=body.get("horizon",5),style=body.get("style",""),neutral=body.get("neutral",False))
    for attempt in range(3):
        result=frameworks.structured(system,request)
        if not result:raise ValueError("模型未返回结构化因子，请检查模型配置")
        expression=result.get("dsl_expression")
        try:
            dsl.validate(expression)
        except dsl.FormulaError as exc:
            if attempt==2:raise
            request.update(previous=expression,error=exc.token,request="修正错误并重新生成")
        else:
            return dict(name=str(result.get("name") or prompt[:40]),dsl_expression=expression,
                        plain_explanation=str(result.get("plain_explanation") or ""),raw_prompt=prompt,
                        validation_status="passed",repairs=attempt)
