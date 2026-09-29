# cua-driver 本地"手"跑法（非 P2P 部分）

> **版本/环境**：本文件对应 `feat/cua-integration` 分支。受控机 Windows；实测 `cua-driver 0.30.4`（2026-09-29）。
> 范围：**只有"本地操作这台电脑"这一半**。远程（PeerJS 无端口）那半由 `~/p2ptun` 自己仓库文档负责，这里只留一句接线。
> 目标：把 cua-driver 立成"给 agent 用的本地手"——无障碍树寻址 + 截图 + `快照→动作→验证`回路 + 不抢前台。

## 1. 为什么用它（替代自己搓的手）

kuuki `remote/` 自搓了像素/OCR/坐标/find_text 那一套"手"，反复踩坑。cua-driver 把这些能力免费给「任何 LLM agent」：

- 无障碍树寻址（UIA/AX/AT-SPI）——不吃像素误差、OCR 漏读
- `verify_state` 结构化验证，不盲发（无匹配加速键就诚实返回）
- `delivery_mode:"background"` 默认不置前/不抢焦点；`foreground` 才显式升
- 跨平台；浏览器 DOM（`browser_*`）

**它只操作本机。** 远程靠 PeerJS（`~/p2ptun`，无端口 TCP 隧道）：被控机 `cua-driver` MCP + `p2ptun expose`，远程 agent `p2ptun connect` 出本地端口当 Cua 用。

## 2. 安装（免 sudo、无管理员）

```powershell
irm https://cua.ai/driver/install.ps1 | iex
```

- 装到 `%LOCALAPPDATA%\Programs\Cua\cua-driver\bin\cua-driver.exe`（junction → `.cua-driver\packages\releases\<ver>`，版本原子升级）。
- 单发 CLI 走 daemon 管道 `\\.\pipe\cua-driver`，必须先有 daemon：

```bash
cua-driver doctor            # 体检：interactive session≥1、UIA、窗口枚举
cua-driver autostart kick    # 起动 daemon（autostart 通常注册但不自动跑）
cua-driver autostart status  # 期望 registered (running)
```

## 3. 核心回路（agent 怎么用）

```
launch_app({aumid|name|path})              # 后台起 app，SW_SHOWNOACTIVATE 不抢焦点
  → get_window_state(pid, window_id)        # 无障碍树 + 截图 + element_token + snapshot_id
  → act: click / hotkey / drag / scroll / type_text
  → verify_state(...)                       # 结构化验证（本 agent 无视觉则 pass）
```

- 每个动作前先 `get_window_state` 拿 `element_token`（token 是快照绑定的，跨动作会 stale）。
- `drag` / `scroll` 这类像素动作需要**同一个会话里有截图上下文** → `drag` 要带 `session`（先同 session `get_window_state` 得截图再 `drag`，否则报 `screenshot_context_missing`）。
- `hotkey` 对 **modern XAML/UWP** 走 UIA 加速键查找（无匹配会老实返回、不盲发）；**Win32 带修饰键**走 SendInput+短暂置前（会抢焦点，务必在用户不忙时用）。

## 4. 已实测（2026-09-29，session 2 交互桌面）

- `doctor` 全绿；后台 `launch_app` 起 UWP 计算器不抢焦点。
- `get_window_state`：42 元素树 + 截图正常。
- 输入三样都能执行：`scroll`(SB_LINEDOWN×3, route=global_input) / `drag`(窗口像素→屏幕坐标换算, 20 步) / `hotkey`(靶向校验，计算器无加速键故 no-match、诚实返回)。
- `get_desktop_state` 整屏 1680×1050 → PNG。
- **局限**：本 harness agent 模型（`deepseek-v4-flash`）无图像输入，**读屏要靠外部多模态模型**（本地 llama-proxy ↑opencode 上的 vision 模型；用户指认 id 是 "6.8"，确切 id 待定）。

## 5. 一条已知坑（别踩）

| 症状 | 原因 / 处置 |
|---|---|
| `screenshot_context_missing`（drag） |需先在**同 session** 里 `get_window_state` 得截图 |
| `Missing required string field direction`（scroll） | scroll 要 `direction: up|down|left|right`，光给 amount/by 不够 |
| `screenshot_error: cannot capture minimized …` | 最小化窗口无渲染，先 `set_window_frame` 排出一个可见框（不置前）或避免最小化 |
| hotkey 返回"could not find a UIA AcceleratorKey…" | 目标没暴露加速键（如计算器），是校验而非失败 |

## 6. 验收清单（本机跑通一板）

- [ ] `cua-driver doctor` 全绿（interactive session、UIA、窗口枚举）
- [ ] `launch_app` 后台起一个 app，且**不抢前台**
- [ ] `get_window_state` 返回树 + 截图
- [ ] `scroll` 返回 `SB_LINEDOWN`、`drag` 返回窗口→屏幕坐标换算、`hotkey` 对带加速键的 app 命中
- [ ] （有视觉模型时）读屏闭环：截图 → vision 模型 → 决定 → 动作

## 7. 相关

- 远程/P2P：`~/p2ptun`（PeerJS 无端口 TCP 隧道，自文档）
- 分支物化：`feat/cua-integration`
- 知识库：`/mnt/e/knowledge-base/notes/proj-kuuki-mouse-cua.md`