# kuuki-mouse

手机传感器 → 空气鼠标 (完全重构版, 不再自己 host 任何东西)。

继承原版思路 (手机传感器 → 姿态解算 → 控制鼠标, 算法移植自 `~/my-node-app`),
但把整条链路改成**全公开服务**架构:

```
┌─────────────┐   PeerJS WebRTC 数据通道 (主)   ┌──────────────────┐
│  手机 (web/) │◄──────────────────────────────►│  PC (main.py)    │
│ GitHub Pages │   MQTT 公告 + 兜底通道 (备)      │ 姿态解算→鼠标     │
└─────────────┘                                 └──────────────────┘
      │                                                │
      └── 扫码 → 打开 GitHub Pages 页面 #/房间码 ────────┘
```

- **PC 端只做两件事**: ① 姿态解算 → 控制鼠标; ② 打印二维码给手机扫。
- **配对/传输全部走公开服务**, 不需要域名、证书、端口转发、自己 host HTML:
  - **PeerJS 公开 cloud broker** (`0.peerjs.com:443`) — 主数据通道 (WebRTC DataChannel)
  - **MQTT 公开 broker** (`broker.hivemq.com`, 与 my-node-app 同款) — 房间公告 + 兜底数据通道
  - **GitHub Pages** — 手机页面托管
- 二维码内容 = `https://<你的用户名>.github.io/<仓库名>/#/<房间码>`, 手机扫码即配对。

## 使用说明: 先挑你要哪一条

本仓库里有两件独立的事, 入口完全不同, 别混着看:

| 我想… | 入口 | 跑在哪 | 看哪节 |
|---|---|---|---|
| 手机当**空气鼠标** (传感器 → 控制光标) | `python main.py` | 被控的 Windows PC + 手机浏览器 | [快速开始](#快速开始) |
| 让脚本 / agent / 另一台机器**操作这台电脑** (鼠标键盘 + 截屏) | `python -m remote` | **被控的那台** Windows | 下面《扩展: 本机远程控制》一节 |
| 一台电脑管**多台**被控机 | `python -m remote.ctl` | 任意机器 (控制端不挑平台) | 该节里的《怎么连上去》 |

两条都要先装依赖 (空气鼠标只用前者, `remote/` 两个都要):

```bash
pip install -r requirements.txt -r requirements-remote.txt
```

## 扩展: 本机远程控制 (remote/) — 鼠标键盘 + 截屏 (受控端仅 Windows)

除空气鼠标之外, 本仓库还提供一个**本机电脑操作服务**: 用鼠标键盘操作这台机器、
把屏幕截图取回来, 供 agent / 脚本 / 别的机器调用。

> **受控端只支持 Windows**。"受控端"指被操作的那台机器, 也就是下面这个服务本身 ——
> 它必须**原生跑在 Windows 上**, 非 Windows 会在启动前被拒绝 (退出码 2, 提示里给可照做
> 的命令)。WSL / Linux / 手机一侧只跑**客户端** (`python -m remote.client …`) 连过来就行,
> 客户端不挑平台。

### 选传输: 默认只开 PeerJS

三种传输**按需开启**, 默认只开 PeerJS —— 它不需要任何开放端口, 是拿来就能用的那个:

| 传输 | 端点 | 什么时候开它 |
|---|---|---|
| PeerJS | 无本地端口 (走 `0.peerjs.com` 公开 broker) | **默认**。跨网络/异地、不想开端口转发、不想配域名 |
| WebSocket | `ws://127.0.0.1:8765` | 本机脚本 / 局域网。JSON + 二进制截屏帧 + 推流 |
| gRPC | `127.0.0.1:50051` | 要强类型接口, 或服务端流式推帧 |

按场景照抄 (左边跑在被控机上, 右边是控制端怎么连):

| 场景 | 被控端启动 | 控制端连它 |
|---|---|---|
| 本机脚本 / 调试 | `python -m remote --ws` | `python -m remote.client ws ping` |
| 局域网里另一台来控制 | `python -m remote --ws --allow-remote --token T` | `--url ws://<ip>:8765 --token T` (防火墙放行 8765 入站) |
| 跨网络 / 异地, 免端口转发 | `python -m remote` | `--peer kuuki-mouse-<房间码>` |
| 要强类型 / 流式截屏 | `python -m remote --grpc` | `python -m remote.client grpc ping` |

### 开关语义 (重要)

**点名即选择**: 给了任何一个 `--ws` / `--grpc` / `--peerjs` 就以给的那几个为准,
一个都没给才用默认 (只 PeerJS)。所以 `--ws` 是"只要 WebSocket", **不会**顺带把
PeerJS 也注册到公开 broker 上 —— 那条通道是**出站**的, 跟你本地绑 `127.0.0.1`
还是 `0.0.0.0` 没关系, 多开一条就等于多暴露一条。`--no-xxx` 是在这个结果上再减
(`--ws --no-peerjs` 仍是只要 WS); 一个传输都不开会拒绝启动。

```bash
python -m remote                       # 默认只开 PeerJS: 房间码配对, 不需要任何开放端口
python -m remote --ws                  # 只开 WebSocket 8765
python -m remote --grpc                # 只开 gRPC 50051
python -m remote --ws --grpc           # 本机两个端口 (不连公开 broker)
python -m remote --ws --peerjs         # WebSocket + PeerJS
python -m remote --ws --grpc --peerjs  # 三个全开
python -m remote --room ABCD123        # 指定 PeerJS 房间码 (默认随机生成)
python -m remote --ws --ws-port 9000   # 换端口 (端口参数不会替你把传输打开)
python -m remote --qr                  # 额外打印配对二维码 (启动本来就会给配对链接)
python -m remote --selftest            # 自检: 报告截屏后端 + 抓一帧 (不动鼠标)
```

### 怎么连上去

命令行客户端 (一次一个 op, 调试用):

```bash
python -m remote.client ws ping
python -m remote.client ws --url ws://192.168.1.5:8765 --token T info
python -m remote.client peerjs --peer kuuki-mouse-ABCDE ping
python -m remote.client ws screenshot shot.png
```

多机控制端 `ctl` (一台管 N 台, 别名 / 分组 / 广播 + 结果汇总):

```bash
python -m remote.ctl machines add pc1 --transport ws --endpoint ws://192.168.1.5:8765 --token T
python -m remote.ctl machines add home --transport peerjs --endpoint kuuki-mouse-ABCDE
python -m remote.ctl ping --all          # 一组机器全 ping 一遍
python -m remote.ctl shot shot.png -t pc1
```

打包好的 exe (给不装 Python 的机器用, 参数与上面完全一致):

```bash
kuuki-agent.exe                  # 只开 PeerJS (默认)
kuuki-agent.exe --ws --grpc      # 本机两个端口
kuuki-agent.exe --selftest       # 自检
```

### 注意事项

- **安全**: 默认只绑 `127.0.0.1`; 要暴露到网络**必须** `--allow-remote --token <随机值>`。
  PeerJS 走出站连接、不需要开放入站端口, 但知道房间码的人就能连进来 ——
  房间码只是配对用的 (31^5 ≈ 2860 万种, 挡不住枚举), **不是凭证**, 不可信网络下同样要 `--token`。
- **依赖**: `grpcio` / `protobuf` 只有开 `--grpc` 才需要 (没装也能正常起别的传输);
  `websockets` 则是默认就要 —— PeerJS 连 broker 用的就是它。
- **操作集**: 鼠标绝对/相对移动、点击/按住/滚轮/拖拽, 键盘输入/单键/组合键/剪贴板粘贴,
  截屏 (区域/缩放/多格式/推流)。
- **兼容原空气鼠标协议**: 老协议 JSON (`t`/`mouse`/`text`/`key`) 会被直接路由到
  `app.handle_message`, 所以 `web/` 页面可以不走 PeerJS, 直接把传感器数据发到本机 WS。

完整协议、op 一览、PeerJS 分块传输、跨机部署位置与已知限制见
[remote/README.md](remote/README.md) (里面另有一批 WSLg / X11 的历史实测结论 ——
那条路径自受控端限定 Windows 起已不再作为支持目标, 保留仅作参考)。

## 快速开始

### 1. PC 端

```bash
pip install -r requirements.txt
python main.py            # 生成房间码 + 二维码, 开始运行
# 可选: python main.py ABCDE 指定房间码
```

> `requirements.txt` 里**没有** `peerjs` — peerjs-python 已被 fork 到项目 `peerjs/` 目录
> (含 Python 3.12 全部兼容补丁), 直接 `import peerjs` 就会走本地这份, 无需安装/修补。
> 它的依赖 (`aiortc` + `pyee` + `av`) 已在 requirements 里, 且已避开版本冲突,
> 直接 `pip install -r requirements.txt` 即可, 不用 `--no-deps`。

首次运行会在终端打印 ASCII 二维码, 并把二维码 PNG 保存到 `pair_<房间码>.png`
(终端会打印完整路径, 自行打开该文件用手机扫码)。

> 注意: `main.py` 顶部 `PAGE_URL` 需要改成你的 GitHub Pages 地址, 二维码才指向正确的页面。

### 2. 发布手机页面到 GitHub Pages

本仓库已配置 **GitHub Actions 自动部署** (`.github/workflows/pages.yml`):
每次 push 到 `master` 都会把 `web/` 目录自动部署到
`https://<用户名>.github.io/<仓库名>/`。只需在仓库
Settings → Pages → Build and deployment → Source 选 **GitHub Actions** 一次。

手动/其他托管 (Vercel/Netlify/任意静态站) 也行, 只要 HTTPS + 能访问 unpkg CDN。

### 3. 配对

手机扫 PC 端二维码 → 打开页面 → 自动连接 (或手动输入房间码点「开始配对」)。
连接成功后手机会把传感器数据发到 PC, 手机即变身空气鼠标。

**用法**:

1. **校准**: 手机对准屏幕中央方向, 点「校准姿态」——当前指向设为基准, 光标回屏幕中心。
2. **移动**: 手机转动, 光标跟随移动 (绝对映射, δ角度=δ位置)。
3. **静止**: 手机不动 → 光标**冻结在原地**, 绝不漂移。点「🖱 鼠标」回鼠标模式。
4. **鼠标键**: 「左键 / 中键 / 右键」+「滚轮 ↑ / 滚轮 ↓」。
5. **输入**: 点「✍ 输入」或点文本框 → 进入**输入模式** (此时**禁用鼠标移动**):
   - 文本框打字 (可用**手机拼音输入法**), **每个字符立即发送**到电脑直接输入;
   - 空文本框退格 = 电脑退格;
   - 下方**屏幕全键盘**点键即发送 (Q/W/E…数字、空格、回车、退格、Shift);
   - 点任一鼠标键 / 校准 / 点「🖱 鼠标」退出输入模式。

> 手势不稳/换手后, 重新点一次「校准姿态」即可。

## 算法: 长轴指向驱动 (抗漂移)

鼠标定位采用你指定的坐标系定义 (`app.py`):

```
Y (上下) = 手机长轴指向方向 与 地面 的夹角          (俯仰)
X (左右) = 指向方向 相对 校准基准铅垂面 的左右偏角   (偏航)

驱动: 光标 = 屏幕中心 + (当前角度 − 基准角度) × px/度,  绝对映射
      δ(夹角) = δ(绝对位置),  位置是角度的直接函数, 无速度/无惯性/无低通
```

- **信号源**: 两个角都从 **Mahony 陀螺积分四元数** 解出 (姿态解算保留, `attitude.py`),
  长轴方向 = 四元数旋转设备 `+y`(竖屏长边) 在世界系的方向。
  **不用** `deviceorientation` 的绝对 alpha (磁罗盘) 直接驱动 ——
  罗盘在室内受磁场干扰会自己漂移/跳变, 手机静止 alpha 也在变,
  "静止还在飘"就是它造成的。陀螺短时间积分平滑、无罗盘跳变。
- **无速度感**: 位置是角度的直接函数, 没有任何低通/惯性/累积,
  手机转 δ 角度, 光标就立刻移对应的 δ 绝对像素, 停即停。
- **静止冻结 (抗漂移核心)**: 用陀螺转速 `|gx,gy,gz|` (静止时≈0, 不受磁场影响)
  判断手机是否真在动。持续静止 100ms → 光标冻结 + 角度基准重锚定。
  设备没提供 rotationRate 时自动禁用冻结 (Mahony 无陀螺也不会漂移)。
- **其他**: 单帧跳变保护 (毛刺 → 重锚定, 光标不跳)、微小死区 (
  吸收微噪)。

### 调参 (`app.py` 顶部常量)

| 常量 | 默认 | 作用 |
|---|---|---|
| `FULL_RANGE_X_DEG` | 90 | 左右 ±45° 对应整个屏宽, 越小越灵敏 |
| `FULL_RANGE_Y_DEG` | 60 | 上下 ±30° 对应整个屏高, 越小越灵敏 |
| `DEADZONE_DEG` | 0.05 | 角度差死区(°), 吸收传感器微噪 (≈1°/s 慢移仍可用) |
| `JUMP_GUARD_DEG` | 90 | 单帧角度跳变阈值, 超此值重锚定 |
| `STILL_GYRO_RAD_S` | 0.05 | 静止判定: 陀螺转速低于此 (≈2.9°/s) |
| `STILL_TIME_S` | 0.10 | 持续静止多久才冻结 (秒) |
| `GYRO_LIVE_THRESH` | 0.02 | 判定陀螺是否可用 |
| `kp` / `ki` | 0.5 / 0.1 | Mahony 比例/积分增益 |

> 方向反了 (如上抬光标反而向下): 把 `update_data` 里 `ty = self._sy - d_el * self._gain_y`
> 的 `-` 改成 `+` (或 `tx` 的 `+` 改 `-`) 即可。

## 消息协议 (JSON)

手机 → PC 的 DataChannel / MQTT 消息, 统一走 `app.py::handle_message` 路由:

| `t` | 字段 | 含义 |
|---|---|---|
| `sensor` | `x,y,z` (m/s², 含重力) + `alpha,beta,gamma` (°) + `gx,gy,gz` (rad/s) | 一帧传感器数据 |
| `mouse` | `button` (`left`/`right`/`middle`) | 鼠标按键 (左/中/右) |
| `scroll` | `delta` (>0 上, <0 下) | 滚轮上下滚 |
| `text` | `text` | 键盘输入文本 (逐字符自动发送) |
| `key` | `key` | 单键 (`Backspace`/`Enter`/`Space`/`Tab`…) |
| `calibrate` | — | 重新校准姿态基准 |

PeerJS DataConnection 必须用 `serialization: "json"` (Python 移植版的二进制/msgpack 未实现)。

## 项目结构

```
main.py          桌面端入口: 房间码 → 二维码 → PeerJS 主机 + MQTT 公告 → 鼠标控制
app.py           长轴指向驱动 (Mahony 陀螺积分 → 长轴俯仰/偏航 → 静止冻结/死区/跳变保护 → 鼠标)
attitude.py      纯 Python 姿态解算 (my-node-app lib/attitude.js + motion/forward.js 的移植)
controller.py    鼠标控制 (pynput 封装)
peerjs/          peerjs-python 的 fork (含 py3.12 兼容补丁, 见下)
web/             手机页面 (GitHub Pages 发布内容, 即旧 www/ 的替代)
test_attitude.py 姿态解算单元测试 (port of verify-attitude.mjs)
remote/          本机远程控制扩展 (**受控端仅 Windows**, 鼠标键盘 + 截屏, WS / gRPC / PeerJS 三传输)
  ├─ __main__.py   服务端入口 + 平台门禁 (非 Windows 拒绝启动, 退出码 2)
  ├─ screen.py     截屏 (单一后端 PIL.ImageGrab) + 裁剪/缩放/编码
  ├─ vision.py     视觉定位 (纯 Pillow: 颜色找块/模板匹配/帧差/网格概览/主色)
  ├─ calibrate.py  坐标校准 (闭环实测图坐标↔鼠标坐标, 纯 Pillow)
  ├─ window.py     窗口查询与切前台 (纯 ctypes: list / foreground / focus, 仅 Windows)
  ├─ input.py      输入控制 (扩展 controller.PynputMouseController)
  ├─ service.py    受控端核心门面 (RemoteService: op 解析 + 请求信封 + 异常归一)
  ├─ op_registry.py op 注册表 (校验 remote.ops.OPS 并绑定到 RemoteService 实例)
  ├─ ops/          受控端 op 实现 (system / screen / mouse / keyboard / window 五个域)
  ├─ params.py     参数解析助手 (as_int / as_bool / click_plan / parse_points)
  ├─ errors.py     RemoteError (受控端核心异常, 传输层翻译成各自错误帧)
  ├─ version.py    VERSION (受控端与客户端共用)
  ├─ ws_server.py  WebSocket 服务端 (JSON + 二进制截屏帧 + 推流 + 鉴权)
  ├─ grpc_server.py gRPC 服务端 (含服务端流式截屏)
  ├─ peerjs_server.py / peerjs_client.py  PeerJS 传输 (被控端 / 控制端)
  ├─ ice.py        ICE 候选地址过滤 (自动排掉虚拟网卡)
  ├─ toast.py      被控端无焦点角标通知 (notify op)
  ├─ win/          WSL→Windows 实验桥 (host.py + winhost.ps1, 未接入服务端)
  ├─ client.py     命令行客户端 (单机调试级: 一条命令打一台一个 op + locate 视觉定位 + calibrate 坐标校准)
  ├─ ctl.py        多机控制端 (别名/组/广播 + 结果汇总 + online-offline 回填)
  ├─ dummy.py      仿真受控端 (没有真设备时的替身, 一次起 N 台给多机/多操纵端测试用)
  ├─ peerjs_selftest.py  PeerJS 真机自检 (连公开 broker; 假屏幕假输入, 不动真实光标)
  ├─ proto/        kuuki_remote.proto 与生成的 gRPC 存根
  └─ README.md     扩展的完整文档 (协议 / op 表 / 本机实测与坑)
test_remote.py   remote/ 扩展的测试 (145 项, 不动鼠标键盘; 含平台门禁/跨传输等价/多机多操纵端/PeerJS 回环/vision 与窗口/坐标校准用例)
wincheck.py      Windows 侧自检 (三种传输, 只读状态 + 截屏)
start-win.bat    Windows 侧启动脚本 (venv.ps1 建虚拟环境)
docs/puppet-multi-machine.md  多机 Puppet 方案 (一个控制端管 N 台被控机, P1-P3/P6 已落地)
docs/ctl-selfhost-runbook.md  控制端实战手册: 实测记录 / 注意事项 / 一步步复现本机自控
check_ctl_docs.py             把文档代码块里的命令喂给真 parser (四个 CLI 全覆盖, 防文档过期)
gen_knowledge_index.py        重生成 docs/knowledge/README.md 索引 (新增知识点后跑它即可)
docs/knowledge/               **踩坑与注意事项, 一个文件一个知识点 (68 条), 见 docs/knowledge/README.md**

# ---- 调试 / 演示小工具 ----
annotate.py      截图上叠坐标网格 + 标记目标点/色块, 核对"算出的坐标偏没偏"
click.html       点击靶页面 (纯品红大按钮, 点击 POST /click)
play_target.py   点击靶 HTTP 服务 (仅靶, 不走 PeerJS, 供 WS 通道演示)
p2p_clicktarget.py  点击靶 + PeerJS 控制点击, 结果写 _clicks.jsonl 由控制端判定
p2p_toast.py     经 PeerJS 控制 Windows 发消息, 每步在被控端弹无焦点角标
requirements.txt / requirements-remote.txt  依赖 (后者为 remote/ 扩展所需)
.github/workflows/pages.yml  push 到 master 自动部署 web/ → GitHub Pages
```

旧的自托管文件 (`server.py` HTTPS 服务器、`cert.py`/`pull_cert.sh` 证书、`www/` 旧页面)
已删除 — 本版本不需要任何自建服务器。

## 关于 peerjs-python 的 fork

pip 上的 peerjs-python (1.5.1) 是把 JS 版 PeerJS 直接翻译的移植版, 维护停滞,
在 **Python 3.12 + 新版依赖库 (websockets 17 / aiortc / pyee 13)** 下有一串兼容问题。
与其每次重装都跑脚本改 site-packages, 不如直接把源码 fork 进仓库 (`peerjs/`),
补丁已固化在源码里, 换机器/重装环境都不会丢。共修了 8 处:

1. `PeerOptions.config` 可变默认值 — py3.12 的 dataclass 直接报错 → `default_factory`
2. peerjs 用顶层 `from pyee import AsyncIOEventEmitter`, 但 pyee≥12 移除了顶层导出, 且
   aiortc 要求 pyee>=13 → fork 改成 `from pyee.asyncio import AsyncIOEventEmitter`,
   同时兼容 aiortc 的 pyee>=13 (不再需要固定 pyee 11, 也不再和 aiortc 冲突)
3. `peer.connect()` 把 options 当位置参数传给 `DataConnection` (库自身 bug) → 改关键字参数
4. `negotiator` 把 options dict 当对象用 (`options.constraints`) + aiortc `createOffer()` 无参 → `.get()` + 去参
5. `socket._wsOpen()` 用了 websockets≥13 已删除的 `.open` → 改用 `state == State.OPEN`
6. offer payload 直接塞 `RTCSessionDescription` 对象 (不能 JSON 序列化) → `object_to_dict()`
7. `dataconnection.handleMessage` 对 dict 用 `payload.sdp` 属性访问 → `payload.get('sdp')`
8. `Peer.connect(peer, options)` 的 `options` 默认值是 dict `{}`, 实现里却对它调
   `dataclasses.asdict(options)` —— 照抄 JS 文档的 `{serialization: "json"}` 会直接
   `TypeError: asdict() should be called on dataclass instances` → 默认改 `None` 并兼容 dict 入参

### fork 来源与版本差别

- **上游**: [peerjs-python](https://github.com/ambianic/peerjs-python) `1.5.1` (PyPI 包 `peerjs`),
  即 JS 版 [PeerJS](https://peerjs.com) 的 Python 移植。
  来源经 PyPI 元数据核实: `home_page = github.com/ambianic/peerjs-python`, 作者 Ivelin Ivanov。
  注意: 网上流传的 `Phantom-Flash/peerjs-python` 写法是错的, GitHub 上不存在; 请以 PyPI 元数据为准。
- **本仓库**: [Hana-ame/kuuki-mouse](https://github.com/Hana-ame/kuuki-mouse) (origin) —
  `peerjs/` 目录即维护在项目内的 fork 副本, 随项目走。
- **项目本身继承自**: [meromeromeiro/kuuki-mouse](https://github.com/meromeromeiro/kuuki-mouse) (upstream)。
- **获取方式**: 从 `pip install peerjs` 后的 `site-packages/peerjs/` 整体拷贝进仓库 (无 `__init__.py`, 是 namespace 包),
  共 11 个源文件 + `ext/http_proxy.py`, 未做删减。
- **本地版本**: 在上游 1.5.1 基础上打了上面 7 处补丁 (全部与 Python 3.12 / 新版依赖库兼容性相关,
  不改动任何 PeerJS 服务器协议逻辑)。
- **与 pip 版 peerjs 的区别**: pip 版无法在 py3.12 + 新依赖下直接运行 (需 `--no-deps` + 手工改源码);
  本 fork 开箱即用, 且不需要 `pip install peerjs`。
- **后续同步上游**: 上游若有新版本, 把新源码拷进 `peerjs/` 后重新确认这 8 处补丁仍在即可
  (可 `grep` 上面的关键词核对)。

fork 版本同 JS 版 PeerJS 服务器协议互通 (手机浏览器用官方 JS 版), 无兼容问题。

## v2 受控端（`kuuki-pad.exe`）：默认 PeerJS，可选 `--addr` 本地 HTTP+WS

v2 手机 pad 的默认传输仍是 **PeerJS**：不传 `--addr` 时不创建任何本地监听端口，手机打开 GitHub Pages（`https://hana-ame.github.io/kuuki-mouse/v2/`）经公开 PeerJS broker 直连。

只有显式传入 `--addr HOST:PORT` 才开启本地 WS：

```powershell
kuuki-pad.exe --addr 127.0.0.1:8788   # 只本机可访问
kuuki-pad.exe --addr 0.0.0.0:8788     # 局域网手机可访问（token 仍强制）
```

- 同一个端口同时 **serve HTTP + WS**：`/` 返回最新的 `web/` 手机页面（与 GitHub Pages 同一套 UI/键盘），`/ws` 是 Link v1 WebSocket 端点（不需要再单独开静态服务器）。
- 本地页是 HTTP 源，页面会自动改用同源 `ws://<addr>/ws`；GitHub Pages 是 HTTPS 源，仍走 PeerJS。也支持 URL 加 `?transport=ws` 强制走同源 WS。
- WS 连接和 PeerJS 连接共用同一个 `MultiSourceIngress` + 帧分类器（auth/session/分块/心跳/错误模型一致）；PeerJS 始终是 `preferred`。
- `--addr` 未给定时 WS source 保持 disabled，`--selftest` 的 `listening_socket` 为 `false`；给定 `--addr` 后打印的 `本机打开` URL 已带房间码和 token（形如 `http://127.0.0.1:8788/#/<房间码>?token=<token>`）。
- 第三个数据源槽位 `alpha` 目前是**协议扩展钩子**（`MultiSourceIngress.register_source("alpha")` + `register_protocol(...)`），没有接任何具体网络实现；它和 WS/PeerJS 共用分类器，方便以后接入自定义隧道。
- **精简打包（DataChannel-only）**：`kuuki-pad.exe` 只用 PeerJS DataChannel，打包时用 `packaging/slim_av/av` 这个最小 `av` stub 替代真实 PyAV/FFmpeg（`packaging/kuuki-pad.spec` 把 `slim_av` 放在 `pathex` 最前并移除 `av.libs` 收集），省掉约 29 MiB 压缩后的 FFmpeg DLL；`--selftest` 输出 `"av_stub": true`，任何音视频 codec 调用都会显式报错。源码/测试运行仍使用真实的 `av` wheel，PeerJS 协议与 HTML 控制页不变。
- **第二轮精简**：`remote/__init__.py` 改为 PEP 562 懒加载（pad 不再拖入 legacy 截屏/OCR/ops）；配对二维码改由 `remote/app/qr_png.py` 用标准库 `zlib`/`struct` 写 PNG，pad 彻底不再打包 Pillow；spec 排除 `cffi`/`pycparser`/`setuptools`/`packaging`/`pydoc`/`unittest`/`loguru`/`yaml`/`peerjs.ext.http_proxy`，并用 `packaging/pyinstaller_hooks/` 覆盖 `hook-websockets`、`hook-pynput`、`hook-dns.rdata` 只收集实际用到的子模块。`--selftest` 输出 `"qr_png": true`，`packaging/check_pad_bundle.py` 同时校验必需模块和这些“禁止进包”模块。
- **便携包改用 7z**：Release 的便携资产为 `kuuki-pad-windows-x64.7z`（LZMA2，通常比 `kuuki-pad-setup.exe` 还小；旧 zip 用 Deflate 反而比 setup.exe 大）；Windows 11 可直接解压，旧系统用 7-Zip。

## KA 常驻部署：交互式计划任务与重启（重要）

KA（`DESKTOP-KA08GRL`）上的受控端 `kuuki-pad.exe` 通过 Windows **计划任务**常驻，**不要经 SSH 直接重启**。

计划任务 `kuuki-mouse-pad` 的配置要点：

- **主体**：`Lumin`，`LogonType = Interactive`（必须跑在用户交互会话里，`pynput` 才能读写桌面输入）
- **动作**：`powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "C:\Users\lumin\kuuki-mouse\run-server.ps1"`
- `run-server.ps1`（部署机本地脚本，不入库）清掉代理环境变量后启动 exe（当前为 `kuuki-pad-v2.1.0\kuuki-pad.exe`），产物都在 `C:\Users\lumin\kuuki-mouse\`：
  - 日志：`real_pad_server.log`
  - 错误日志：`real_pad_server.err`
  - PID：`real_pad_server.pid`
  - 配对二维码：`pair_pad_live.png`

### 正确重启

```powershell
Stop-Process -Name 'kuuki-pad' -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Start-ScheduledTask -TaskName 'kuuki-mouse-pad'
Start-Sleep -Seconds 6
Get-Process kuuki-pad | Select-Object Id,SessionId,StartTime,Path
```

### 重启后必须校验

1. `(Get-Process kuuki-pad).SessionId` 等于 `(Get-Process explorer).SessionId`（2026-12-27 实测均为 `1`）；
2. `real_pad_server.err` 为 0 字节（至少不能有 `mouse.move_rel failed` / `TypeError`），且 `real_pad_server.log` 本轮有新写入（已打印 PeerJS ID / 二维码）。

### 坑：SSH 直接启动会落进 Session 0

在 SSH 的 PowerShell 里直接 `Start-Process powershell.exe -File run-server.ps1` 会把进程放进 **Session 0（非交互会话）**。现象：进程活着、PeerJS 能连、手机页面显示「已连接」，但 `pynput` 的 `GetCursorPos` 返回 `None`，`remote/modules/mouse/win32.py` 的 `x, y = self._mouse.position` 每帧抛 `TypeError: cannot unpack non-iterable NoneType object`，鼠标完全不动。

**判据**：不能凭「进程在 + 页面已连接」判断可用，必须核对上面的 `SessionId` 与 stderr。完整记录见 [docs/knowledge/env-ssh-restart-session0-no-input.md](docs/knowledge/env-ssh-restart-session0-no-input.md)。

## 环境小坑 (本机)

shell 里有裸的 `socks_proxy=172.29.80.1:10808` (无 scheme) 环境变量, 会被
websockets/urllib 误当 HTTP 代理, 而 0.peerjs.com / broker.hivemq.com 都能直连,
所以 `main.py` 启动时会自动清掉这类无 `://` 的代理变量。若你的环境不同, 自行删除该段即可。
