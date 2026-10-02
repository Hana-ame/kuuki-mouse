# kuuki-mouse（原 ~/cua-lib）— 历史存档

> 2026-10-02 从 `~/cua-lib` 整体迁移至本项目（`~/Workplace/kuuki-mouse/`）作为历史存档。
> cron + ~/bin 软链已同步更新（`@reboot` + `*/2 * * * *` 指向本目录的 `cua-heartbeat.sh`）。

## 整体思路

**一句话**：通过 p2ptun 隧道远程操控一台 Windows 机器上的 cua-driver，用 MCP 协议驱动浏览器（主要用途：moonchan 论坛导航/回帖/读帖）。

### 分层架构（从底层到上层）

```
┌─ 任务脚本层（*.mjs）──────────────────────────────────────┐
│  nav / nav-esc / reply / reply-retry / click-sidebar      │
│  sidebar-click / sidebar-token / snap / f5                │
│  —— 早期版本，本地 spawn cua-driver.exe，走 UIA 元素树     │
├─ CLI 层 ──────────────────────────────────────────────────┤
│  cua（bash）── curl 薄封装，零依赖（curl + jq）            │
│  cua27（node）── 功能完整，走 CDP execute_javascript       │
├─ MCP 客户端层 ────────────────────────────────────────────┤
│  cua27-lib.mjs ── Node http.Agent keepAlive + JSON-RPC    │
│  按 ~/.mcp.json 的 mcpServers 端口选被控机                 │
├─ 隧道层 ──────────────────────────────────────────────────┤
│  p2ptun connect（操作端）↔ p2ptun expose（被控端）         │
│  业务隧道 18445 + 救援隧道 18446                           │
├─ 运维层 ──────────────────────────────────────────────────┤
│  cua-heartbeat.sh ── cron @reboot + */2min                │
│  双隧道保活 + 救援通道诊断 + 对端自愈                       │
└───────────────────────────────────────────────────────────┘
```

### 演进脉络

| 阶段 | 代表文件 | 驱动路线 | 说明 |
|---|---|---|---|
| 早期 | `nav.mjs` / `reply.mjs` / `click-sidebar.mjs` | **UIA 元素树**：spawn `cua-driver.exe mcp`，stdin/stdout JSON-RPC，`element_token` 定位 | 本地运行，同步阻塞式状态机（handlers 对象做回调链） |
| 中期 | `cua27-lib.mjs` + `cua27` | **CDP JS**：远程 p2ptun 隧道 + HTTP MCP，`browser_pid` + `execute_javascript` 直接操作 DOM | 绕过 UIA 延迟，JS 级语义更直接 |
| 收敛 | `cua`（bash） | 一条 curl = 一次 JSON-RPC | 零依赖、协议细节内联、`CUA_SHOW=1` 打印完整请求 |
| 运维 | `cua-heartbeat.sh` | 双隧道 + 救援自愈 | 业务断→救援通道判断"隧道断"还是"daemon 病"→触发对端 `/restart` |

### 核心设计原则

1. **零依赖**：`cua` bash 版只要 `curl` + `jq`；`cua27` node 版只要 Node 标准库（`node:http`）——不引任何 MCP 客户端库，协议细节内联
2. **按端口选机**：`~/.mcp.json` 的 `mcpServers` 按端口区分不同被控机，`-p <port>` 选目标，兼容 Claude/DSH 标准 mcpServers 格式
3. **标准 MCP 协议**：`initialize` → `tools/call` → `tools/list`，不发明新协议；`Mcp-Session-Id` 头维持会话（但 HTTP 无状态，实际会话跟 TCP 连接走）
4. **薄封装**：`cua` bash 版明确注释"底层就是一条 curl，不做协议层封装"；`cua27-lib.mjs` 也只封装了 `rpc` / `tool` / `text` 三个函数
5. **自愈不依赖人工**：heartbeat 脚本用 `curl` + `p2ptun` + `jq`，不依赖 ssh；业务通道和救援通道独立，双断时等对端 keeper 或本地 connect 重建
6. **keep-alive 钉连接**：`http.Agent({keepAlive:true, maxSockets:1, keepAliveMsecs:120000})` —— MCP HTTP 无状态但生命周期会话跟 TCP 连接绑定，必须钉死一条连接否则 `start_session → browser_prepare → get_browser_state` 中途失效

### 主要用途

操作 **moonchan 论坛**（`https://moonchan.xyz/?bid=N&tid=M`）：
- 导航（`nav.mjs` / `nav-esc.mjs`）：地址栏 `set_value` + `press_key return`，`nav-esc` 先 `escape` 清空再回车
- 回帖（`reply.mjs` / `reply-retry.mjs`）：导航到 tid → 找"内容"编辑框或"Post new content"按钮 → `type_text` + `ctrl+enter` 提交 → 验证帖号匹配
- 侧栏点板块（`click-sidebar.mjs` / `sidebar-click.mjs` / `sidebar-token.mjs`）：`get_window_state` 找 `Hyperlink` 按 label 匹配 → `click`
- 快照过滤（`snap.mjs`）：`get_window_state` + `query` 过滤 + 按 `frame.y` 范围输出
- 刷新（`f5.mjs`）：`press_key f5` + 等待 + 读板块帖号
- 读顶部帖号（`cua top` / `cua27 top`）：CDP JS 查 `document.querySelectorAll('a')` 匹配 `/No\.20\d{4}/`
- 发新帖（`cua post` / `cua27 post`）：CDP JS 点 "Post new content" → 设 textarea value → 派发 `input` + `Ctrl+Enter` 键盘事件

### 文件清单

| 文件 | 用途 | 状态 |
|---|---|---|
| `cua-heartbeat.sh` | cron 心跳：双隧道保活 + 救援自愈 | **活跃**（cron 仍指向本目录） |
| `cua`（bash） | curl 薄封装 CLI | 活跃但低频（被 `cua27` 取代） |
| `cua27`（node） | 功能完整 CLI（servers/ping/exec/call/top/post） | 活跃 |
| `cua27-lib.mjs` | MCP 客户端库（Node http + JSON-RPC） | 活跃（被 `cua27` 引用） |
| `run.sh` | 早期执行器（`cd ~/cua-lib && node "$@"`） | 已废弃（路径已失效） |
| `nav.mjs` / `nav-esc.mjs` | 导航脚本（UIA 元素树） | 历史 |
| `reply.mjs` / `reply-retry.mjs` | 回帖脚本（UIA 元素树） | 历史 |
| `click-sidebar.mjs` / `click-token.mjs` | 侧栏点击（UIA element_token） | 历史 |
| `sidebar-click.mjs` / `sidebar-token.mjs` | 侧栏点击（像素坐标 / element_token） | 历史 |
| `snap.mjs` | 快照 + 过滤 | 历史 |
| `f5.mjs` | 刷新 | 历史 |

### 相关 kb 节点

- `notes/proj-kuuki-mouse-cua-p2p-design.md` — 本项目的设计文档（并行会话今日新建）
- `notes/pit-p2ptun-cross-machine-2026-10-02.md` — p2ptun 跨机实测坑
- `notes/pit-p2ptun-fin-drops-return-path.md` — p2ptun FIN 丢回程坑
- `notes/facts-cua-windows-remote-p2ptun.md` — cua 远程驱动四类硬约束（待 ingest）
