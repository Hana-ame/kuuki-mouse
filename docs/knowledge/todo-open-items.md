# 已知未修 / 未做清单

## 未修的 bug

**目前没有**（2026-09-21 把最后两条一起修了，见下）。

> 2026-09-21 已修掉：proto `ClickMouseRequest` 的 `interval` 是普通标量、且没有
> `hold` 字段 —— 于是「gRPC 不支持 `--hold`」与「`--interval 0` 在 gRPC 侧被当成
> 没给」（见 `protocol-zero-is-valid-value.md` / `protocol-proto3-optional.md`）。
> 修法是 `interval` 改 `optional` + 新增 `optional hold`，**五处一起跟**：proto →
> 重新生成存根 → `grpc_server.py` 用 `HasField` 传 → `client.py` 的
> `_optional_number`（给了才写，`or 默认` 会把显式 0 吞掉）→ 文档。
> 顺带把 `interval` 也加进 `mouse.click` 的返回值 —— **返回值里没有的参数是测不出
> 跨传输差异的**：`hold` 一补就被 `test_new_ops_agree_across_transports` 抓到，
> `interval` 却静默通过了「把 0 换成 0.05」的变异测试，直到它进了返回值才红。
> （变异测试值得做：改一行看用例红不红，不红的判据等于没有判据。）
>
> 2026-09-20 已修掉：`mouse.click` 静默忽略 `x`/`y`（见
> `protocol-mouse-click-ignores-xy.md`）、`keyboard.paste` 中文经 `clip.exe`
> 变 GBK 乱码（见 `gui-chinese-input-via-clipboard.md`）、`{"key": " "}` 空格
> 被 strip 成空串后误报"键名不能为空"（见 `protocol-key-whitespace.md`）、
> `Capture.to_dict()` 漏 `backend` 字段（JSON 通道与二进制帧头不一致）、
> WS 二进制帧头漏 `source_width`（见 `env-ws-frame-missing-source-width.md`）。
> 同日也补上了 `notify` 的 gRPC RPC 与 **window 类 op**
> （`window.list` / `window.foreground` / `window.focus`，见 `gui-window-ops-module.md`）。

## 未做的能力

**目前没有**（2026-09-21 把 OCR 补上之后，这一节空了）。

> 2026-09-21 已补：**OCR / 文字识别** —— `screen.ocr`（别名 `ocr` / `read`），
> 走**系统内置的 Windows OCR**（`Windows.Media.Ocr`，经 PowerShell 调 WinRT），
> 所以零 pip 依赖、离线可用；代价是只有 Windows 受控端有、每次约 1 秒。每行每词
> 都给出**能直接点的屏幕坐标**（三步换算在 service 那层做掉：除缩放 → 加裁剪偏移
> → 加帧原点）。实现见 `remote/ocr.py`，用法见 `remote/README.md` 3.1.5，选型取舍
> 与踩过的坑见 `gui-ocr-via-powershell-winrt.md`。

## 未做的验证

- **PeerJS 跨 NAT**（本机只有一台；同机 WebRTC 走 host 候选，跨网才真需要 STUN）
- 弱网 / 重连：已为 `PeerJsClient.connect` 和 `remote.ctl` 补上指数退避重试（`--retries` / `KUUKI_PEER_RETRIES`）以及自定义 TURN/PeerServer 配置（`--ice-servers` / `--peer-host` / `KUUKI_ICE_SERVERS`），真机跨对称 NAT 仍待实测
- **多显示器上的坐标校准**：前置能力 `screen.monitors` 已备好（2026-09-21，
  枚举显示器/虚拟桌面边界/单点查询，见 `remote/README.md` 3.1.3），但
  `screen.calibrate` 本身只在单屏上验过（1680×1050，残差 0.44px）。它的主要
  价值 —— 那个帧头里没有的**平移量** `origin` —— 只有多显示器（虚拟桌面原点
  可能是 (-1920, 0)）才体现得出来，本机只有一块屏，验不了。
  （2026-09-21 补：截图侧的那一半已接上 —— `screen.screenshot` 支持
  `monitor` / `all_screens`，每帧都带 `origin`，光标与 `region` 都按它换算；
  见 `remote/README.md` 3.1.4 与 `gui-imagegrab-primary-not-virtual.md`。
  剩下的是 `screen.calibrate` 本身在真·多屏上跑一次。）
- 分发相关：**代码签名**（SmartScreen 会拦未签名 exe）、**体积精简**（av 编解码器没挑过）

## 三传输其实不等价 —— 2026-09-20 全 op 核对的结果

仓库的约定是「一份实现、三种传输」，但逐一比对时发现**有三类 op 在某个传输上根本没有**:

| op / 能力 | WS | gRPC | PeerJS |
|---|---|---|---|
| `screen.grab` / `screen.watch` / `screen.unwatch` | ✅ | ❌（推流走 `StreamScreenshots` 服务端流式，不是 op） | ❌ |

> 2026-09-21 更新: `mouse.click` 的 `hold` 那行已修 (proto 补了 `optional hold`,
> 五处都跟上了)。2026-09-20 那次修的是 `notify` —— `grpc_server.py` 补了 `Notify`
> RPC。表里只剩 `screen.grab` / `screen.watch` 这一类「推流式」能力没进 gRPC,
> 而它们在 gRPC 上本来就走 `StreamScreenshots` 服务端流式, 不是同一套 op 语义。window 三个 op 是**补 op 时就三条传输一起加的**
> (`ListWindows` / `GetForegroundWindow` / `FocusWindow`), 等价性由
> `test_window_ops_agree_across_transports` 保证。

根因都一样：`ws_server` / `peerjs_server` 是把 op 名**直接透传给** `service.handle`，
而 `grpc_server` 是**一张 op→RPC 的手写映射表** —— 表上没写的就用不了。所以「加了新 op
两个翻译层都要跟」这条约定（《为自己写》见 `arch-one-impl-three-transports.md`）目前只对
鼠标键盘那部分成立。

**加完 op 要动的五处**：`remote/ops/<域>.py` 的 `OPS`（op 名 + handler + 别名，
由 `remote/op_registry.py` 校验并绑定，不再改 `service.py` 的 handlers/aliases 字面量）
→ proto + 重新
`bash remote/proto/gen_proto.sh` → `grpc_server.py` 的映射 → `client.py` 的构造与
子命令 → `ctl.py` 的命令翻译。
少一处就静默少一条传输，跑
`test_remote.py::test_new_ops_agree_across_transports` 也发现不了 —— 它只测表里已有的 op。

> 2026-09-21 补: **`client.py` 内部其实是三处** —— `_run_ws` / `_run_grpc` /
> `_run_peerjs` 各自有一张 `if args.action == ...` 的分发表, 子命令只加在其中一个
> 分支上时另外两条传输会 `exit 2` 且**不打任何错误信息**（argparse 之后就没匹配上
> 分支, 直接返回 2）。加 `monitors` 时就踩了: 批量替换只命中两处, `grpc` 分支
> 静默不可用, 直到真机跑 `remote.client grpc monitors` 才发现。
> 同理 `client.py` 的 GrpcClient 也有一张 op→RPC 构造表 —— 那一处漏了会退化为
> "参数没传下去"（`hold` 就是这么丢的）。
（`screen.calibrate` 是 2026-09-20 加的，五处一开始就都跟上了，所以它没进上面那张表。）

## 小瑕疵

- ~~文档里客户端示例仍是 `/tmp/shot.png`、`/tmp/frames`~~（已改为相对路径 `shot.png` / `frames`）
- `legacy/deepseek.html` 已加进 `.gitignore`（文件保留，只是不入库）
