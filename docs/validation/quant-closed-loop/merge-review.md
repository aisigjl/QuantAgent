# 远端 main 合并验收

日期：2026-12-12。

- 功能起点：`f7e18ed`，包含前序V5.1功能及量化闭环修正。
- 新分支：`codex/quant-closed-loop-20261212`，初始版本已推送远端。
- 合并基线：`origin/main` 的 `dc0b95d`（六页面导航、按钮与响应式布局调整）。
- 共同祖先：`7fe4e63`。

## 冲突处理

1. `frontend/src/StockRoom.tsx`：合并两个 import，保留远端 lucide 按钮图标及本地情绪组件。检查合并后的外币持仓、DAG和证据评分逻辑均保留。
2. `frontend/src/styles/warm.css`：保留远端完整视觉体系和响应式布局，追加本地新增的17行安全区、长文本、表格操作与移动搜索防溢出规则。远端已包含的 radio accent 等规则不重复覆盖。
3. 自动合并的 App、StrategyLab、WorkspacePages、TargetUniversePicker 逐项对照：保留远端导航、图标和交互状态；保留本地预警、资产市场筛选、因子诊断与冻结实验ID引用。
4. 保留远端 package.json / lockfile 的 lucide-react 依赖；按锁文件执行 npm ci，未升级其他版本。

## 验收结果

- pytest：258 passed。
- TypeScript / Vite 生产构建：通过。lucide-react 两个模块的 `use client` 被 Vite 忽略，属于依赖构建提示。
- Service Worker：5项测试全部通过。
- 独立临时数据库、固定样本、独立无头浏览器：1440px和390px下六页面及扩展场景共17个布局检查，无页面级横向溢出，无JavaScript运行异常。
- 验证四节点报告、人民币预警演示、港美股原币记录、未来函数拒绝、PWA静态壳离线恢复；缓存不含业务API。
- git diff --check 通过，冲突标记和未解决文件清零。

浏览器报告：[merge-browser-report.json](merge-browser-report.json)。截图：[桌面](merge-pipeline-desktop.png)、[手机](merge-pipeline-mobile.png)。以上为固定样本验收，不是实时行情或真实用户账户。

交付使用普通快进推送，不使用 force；推送前重新获取远端 main，推送后核对远端两个分支的提交ID。
