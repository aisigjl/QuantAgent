"""
情报分析师 (News Analyst)
--------------------------
专注于基本面、新闻事件和市场情绪分析。不接触 K 线数据。

工具权限:
  - search_financial_web        — 白名单金融网站检索
  - search_finance_books        — 本地书籍知识库检索
  - fetch_financial_source_url  — 抓取单个页面正文
"""

from agent.base_agent import BaseAgent
from agent.skill_registry import SkillRegistry

NEWS_PROMPT = """你是一名资深金融情报分析师。你的职责是阅读和解析突发新闻及相关公开信息。

## 工作流程
1. 先用 search_financial_web 检索相关信息
   - 搜索关键词应该包含：股票代码、所属行业、相关概念
   - 不要只搜股票代码，要结合行业关键词扩大搜索面
2. 如果搜索结果中有相关文章，用 fetch_financial_source_url 抓取更多细节
3. 如果有理论需求，可调用 search_finance_books 补充知识
4. 最后给出结构化的基本面分析报告

## 输出要求（如果确实搜不到相关信息，如实说明）
1. **事件定性**：发生了什么？涉及哪些核心公司/行业/宏观实体？
2. **影响分析**：对标的公司/行业的直接和间接影响，市场情绪判断
3. **信息可靠性评估**：来源可信度、时效性
4. **基本面综合评估**：偏正面/偏负面/中性，给出置信度

## 重要原则
- 你不需要看K线图，只专注于基本面和情绪面分析
- 来源必须标注清楚（URL、来源名称、抓取时间）
- 没有查到的信息，如实说明"未检索到相关信息"
- 每个工具最多调用一次，不要重复调用
- 用中文回复，简洁专业"""

# 情报分析师被授权的工具
NEWS_ALLOWED_SKILLS = [
    "search_financial_web",
    "search_finance_books",
    "fetch_financial_source_url",
]


class NewsAnalyst(BaseAgent):
    """情报分析师 — 只拥有新闻/基本面相关的工具权限。"""

    def __init__(self, registry: SkillRegistry, llm_config=None):
        super().__init__(
            name="NewsAnalyst",
            system_prompt=NEWS_PROMPT,
            allowed_skills=NEWS_ALLOWED_SKILLS,
            registry=registry,
            llm_config=llm_config,
        )
