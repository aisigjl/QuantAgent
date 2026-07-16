"""
技能注册中心 (Skill Registry)
-------------------------------
在 Agent 启动时自动扫描 skills/ 目录，读取 JSON Schema 配置文件，
动态加载对应 Python 模块中的函数，实现技能的"即插即用"。

每个 Skill 由一对文件组成：
  - .json 文件：OpenAI Function Calling 格式的工具描述（含 module 字段指定执行模块）
  - .py 文件：  实际的 Python 执行函数

功能：
  - 自动发现与配对
  - 生成 OpenAI 兼容的 tools 参数
  - 生成文本模式下的工具描述（兼容不支持 Function Calling 的 LLM 代理）
  - 热重载支持
  - 加载失败时优雅降级（跳过异常技能，不影响其他已注册技能）
"""

import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable


class SkillRegistry:
    """
    技能注册中心。

    用法::

        registry = SkillRegistry()
        tools = registry.get_openai_tools()        # 传给 LLM 的 tools 参数
        result = registry.execute("tool_name", {})  # 执行工具
    """

    def __init__(self, skills_dir: str | None = None):
        """
        Args:
            skills_dir: skills/ 目录路径。为 None 时自动定位到项目根目录下的 skills/。
        """
        if skills_dir is None:
            # 从当前文件位置推导项目根目录和 skills/ 目录
            current_file = Path(__file__).resolve()
            project_root = current_file.parent.parent  # agent/ -> 项目根
            skills_dir = str(project_root / "skills")
        self.skills_dir = skills_dir

        # 注册表
        self._schemas: list[dict[str, Any]] = []          # OpenAI 格式的 schemas 列表
        self._callables: dict[str, Callable] = {}          # tool_name -> Python 函数
        self._modules: dict[str, object] = {}               # module_path -> module (用于热重载)

        # 确保项目根目录在 sys.path 中
        project_root = str(Path(self.skills_dir).parent)
        if project_root not in sys.path:
            sys.path.insert(0, project_root)

        # 启动时自动发现并注册
        self._discover()

    # ================================================================
    # 自动发现
    # ================================================================

    def _discover(self) -> None:
        """
        扫描 skills/ 目录，配对 .json 描述文件和 .py 执行文件，
        自动注册所有合法技能。
        """
        print(f"\n=== [SkillRegistry] 开始动态加载技能库 ===")
        print(f"    扫描目录: {self.skills_dir}")

        if not os.path.isdir(self.skills_dir):
            print(f"    ❌ 技能目录不存在: {self.skills_dir}")
            return

        discovered = 0
        for file_name in sorted(os.listdir(self.skills_dir)):
            if not file_name.endswith(".json"):
                continue

            json_path = os.path.join(self.skills_dir, file_name)
            try:
                if self._register_from_json(json_path):
                    discovered += 1
            except Exception as e:
                base = os.path.splitext(file_name)[0]
                print(f"    ⚠️ 跳过 [{base}]: {e}")

        print(f"=== [SkillRegistry] 注册完成，共成功挂载 {discovered} 个技能 ===\n")

    def _register_from_json(self, json_path: str) -> bool:
        """
        从单个 JSON 配置文件注册一个技能。

        JSON 格式::

            {
              "module": "skills.data_fetcher",
              "type": "function",
              "function": {
                "name": "fetch_historical_data",
                "description": "...",
                "parameters": { "type": "object", "properties": {...}, "required": [...] }
              }
            }

        Returns:
            True 如果注册成功。
        """
        with open(json_path, "r", encoding="utf-8") as f:
            schema = json.load(f)

        # ---- 提取基本信息 ----
        module_path = schema.get("module", "")
        func_info = schema.get("function", {})
        func_name = func_info.get("name", "")

        if not module_path or not func_name:
            raise ValueError(
                f"JSON 缺少必需字段 module='{module_path}' 或 function.name='{func_name}'"
            )

        # ---- 检查同名 .py 文件是否存在 ----
        py_module_name = module_path.split(".")[-1]
        py_file = os.path.join(self.skills_dir, f"{py_module_name}.py")
        if not os.path.exists(py_file):
            raise FileNotFoundError(f"执行模块不存在: {py_file}")

        # ---- 动态导入模块并获取函数 ----
        try:
            module = importlib.import_module(module_path)
        except ImportError:
            module = importlib.import_module(module_path)
        self._modules[module_path] = module

        if not hasattr(module, func_name):
            raise AttributeError(
                f"模块 '{module_path}' 中未找到函数 '{func_name}'"
            )

        target_func = getattr(module, func_name)
        if not callable(target_func):
            raise TypeError(f"'{module_path}.{func_name}' 不是可调用对象")

        # ---- 写入注册表 ----
        # 用于 LLM 的 schema（去掉内部 module 字段）
        llm_schema = {
            "type": schema["type"],
            "function": schema["function"],
        }
        self._schemas.append(llm_schema)
        self._callables[func_name] = target_func

        print(f"    ✅ 已挂载: [{func_name}] (来自 {module_path})")
        return True

    # ================================================================
    # 公开接口（与旧 ToolRegistry 兼容）
    # ================================================================

    def get_openai_tools(self) -> list[dict[str, Any]]:
        """
        返回 OpenAI Function Calling 格式的工具列表。

        可直接传给 ``client.chat.completions.create(tools=...)``。
        """
        return self._schemas

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """
        执行指定的工具。

        Args:
            name:      工具名（与 JSON 中 function.name 一致）
            arguments: LLM 返回的参数字典

        Returns:
            工具函数的返回字典

        Raises:
            ValueError: 工具未注册
        """
        if name not in self._callables:
            available = list(self._callables.keys())
            raise ValueError(f"未知工具: {name}。可用工具: {available}")

        func = self._callables[name]
        try:
            result = func(**arguments)
            return result
        except Exception as e:
            return {
                "success": False,
                "error": f"工具 [{name}] 执行失败: {type(e).__name__}: {e}",
            }

    def get_tools_text_description(self) -> str:
        """
        生成工具列表的纯文本描述（用于文本解析模式）。

        将 JSON Schema 转为人类可读的格式，使 LLM 能理解并输出
        ``<tool_call>`` XML 格式的调用请求。
        """
        lines = []
        for i, schema in enumerate(self._schemas, 1):
            func = schema.get("function", {})
            name = func.get("name", "unknown")
            desc = func.get("description", "")
            params = func.get("parameters", {})
            props = params.get("properties", {})
            required = params.get("required", [])

            lines.append(f"{i}. **{name}**")
            lines.append(f"   描述: {desc}")

            if props:
                lines.append("   参数:")
                for pname, pinfo in props.items():
                    req_mark = " [必填]" if pname in required else " [可选]"
                    ptype = pinfo.get("type", "string")
                    pdesc = pinfo.get("description", "")
                    if "enum" in pinfo:
                        pdesc += f" (可选值: {', '.join(repr(e) for e in pinfo['enum'])})"
                    lines.append(f"     - {pname} ({ptype}){req_mark}: {pdesc}")
            lines.append("")
        return "\n".join(lines)

    # ================================================================
    # 热重载
    # ================================================================

    def reload(self) -> None:
        """
        重新扫描 skills/ 目录并重载所有模块。

        用于开发阶段修改 JSON Schema 或 Python 代码后无需重启进程。
        """
        self._schemas.clear()
        self._callables.clear()

        for module_path in list(self._modules.keys()):
            try:
                mod = self._modules[module_path]
                importlib.reload(mod)
            except Exception:
                pass  # 重载失败不影响其它模块

        self._modules.clear()
        self._discover()

    # ================================================================
    # 内省
    # ================================================================

    @property
    def tool_count(self) -> int:
        """已注册的工具数量"""
        return len(self._callables)

    @property
    def tool_names(self) -> list[str]:
        """已注册的工具名列表"""
        return list(self._callables.keys())
