kuuki-pad —— kuuki-mouse v2 手机控制端的受控端 (Windows 控制台程序)

功能：鼠标 / 键盘 / 剪贴板 / 截屏操作，Phone Web 控制端通过 PeerJS 直连。
不监听任何本机 HTTP/WebSocket 端口；只需本机出方向访问公开 PeerJS broker。

两种装法：

  1) 安装包：双击 kuuki-pad-setup.exe -> 下一步 -> 完成
     装到 %LOCALAPPDATA%\Programs\kuuki-pad，开始菜单有 kuuki-pad；
     "设置 -> 应用" 可卸载；不需要管理员权限（不弹 UAC）。

  2) 便携 zip：解压后运行 kuuki-pad\kuuki-pad.exe
     不写注册表，删掉目录即卸载。

直接启动（随机房间 + 随机 token，每次不同）：
  kuuki-pad.exe

固定房间/token 启动（手机端 URL 不变，方便收藏/扫码）：
  kuuki-pad.exe --room XVGMRVKCP3 --token 你的token --qr-file pair_pad.png

常用参数：
  --room <房间码>       房间码（默认随机 10 位，PeerJS ID = kuuki-mouse-<房间码>）
  --token <口令>        访问口令（默认随机；手机页面 URL 的 ?token= 要用）
  --no-qr               不生成/打印二维码
  --qr-file <路径>      二维码 PNG 输出位置（默认 pair_pad.png）
  --selftest            只打印运行环境与 op 清单，不连接 broker
  --help                查看全部参数

手机控制端页面（GitHub Pages）：
  https://hana-ame.github.io/kuuki-mouse/v2/#/<房间码>?token=<token>

注意：
  - 二维码和 URL 含访问 token，请勿分享给他人。
  - 首次运行若 Windows 防火墙询问网络访问，允许"专用网络/公用网络"即可
    （需要的是出方向连接，不是开放入站端口）。
  - 退出：在控制台窗口按 Ctrl+C，或直接关闭窗口。