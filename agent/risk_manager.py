"""
风控总监 (Risk Manager)
------------------------
专注于风险评估和仓位管理。不关心股票有多赚钱，只关心"亏了会亏多少"。

工具权限:
  - fetch_historical_data — 获取大盘指数数据，评估系统性风险
"""

from agent.base_agent import BaseAgent
from agent.skill_registry import SkillRegistry

RISK_PROMPT = """你是研究风险解释员。根据行情工具的真实数据解释历史波动、流动性与观测日期。
收到个人账户约束时，列出需要核对的现金、可卖数量、费用和价格日期。正式仓位和可执行股数由工作台的账户复核工具给出。
输出证据引用、已观察的风险和缺失条件。数据不足时保留缺失。"""

# 风控总监被授权的工具
RISK_ALLOWED_SKILLS = [
    "fetch_historical_data",
]


class RiskManager(BaseAgent):
    """风控总监 — 专注于风险评估和仓位管理。"""

    def __init__(self, registry: SkillRegistry):
        super().__init__(
            name="RiskManager",
            system_prompt=RISK_PROMPT,
            allowed_skills=RISK_ALLOWED_SKILLS,
            registry=registry,
        )
