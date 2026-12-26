# 傻事：SSH 重启受控端落进 Session 0，手机连上但鼠标不动

2026-12-27 凌晨在 KA（DESKTOP-KA08GRL）排查 kuuki-pad 的 PeerJS 探针超时时，为了"重启一下服务"，
在 SSH 的 PowerShell 里直接 `Start-Process powershell.exe -File run-server.ps1` 重启了 `kuuki-pad.exe`。
进程起来了、PeerJS 也能连、手机扫码页显示**已连接**，但鼠标完全不动。

## 当时是什么现象

- 手机页面已连接（PeerJS 握手成功，触摸板事件也已发出），桌面毫无反应。
- `C:\Users\lumin\kuuki-mouse\real_pad_server.err` 刷满：

  ```text
  op mouse.move_rel failed
  Traceback (most recent call last):
    File "remote\modules\mouse\win32.py", line 34, in move_rel
      x, y = self._mouse.position
  TypeError: cannot unpack non-iterable NoneType object
  ```

- 会话对照：`kuuki-pad` PID 2724 的 `SessionId=0`，而 `explorer` PID 11228 的 `SessionId=1`。

## 为什么

经 SSH 启动的子进程继承 SSH 会话 = **Session 0（非交互会话）**。该会话没有用户桌面输入站：
`pynput` 调 `GetCursorPos` 失败返回 `None`，`x, y = self._mouse.position` 解包直接 `TypeError`；
`SendInput` 也不会作用到交互桌面。所以"进程在 + 网页连上了"完全不能证明输入链路能用。

正确的启动方式是计划任务 `kuuki-mouse-pad`（`LogonType=Interactive`、`UserId=Lumin`），动作是
`powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "C:\Users\lumin\kuuki-mouse\run-server.ps1"`，
由 Task Scheduler 用交互用户令牌启动。

## 正确做法

重启必须走交互式计划任务，不要经 SSH 直接起进程：

```powershell
Stop-Process -Name 'kuuki-pad' -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Start-ScheduledTask -TaskName 'kuuki-mouse-pad'
Start-Sleep -Seconds 6
Get-Process kuuki-pad | Select-Object Id,SessionId,StartTime,Path
```

重启后硬校验两条：

1. `(Get-Process kuuki-pad).SessionId` 必须等于 `(Get-Process explorer).SessionId`（本例均为 1）；
2. `real_pad_server.err` 为 0 字节（至少不能有 `mouse.move_rel failed` / `TypeError`），且 `real_pad_server.log` 本轮有新写入。

本次修复实测：`Start-ScheduledTask -TaskName kuuki-mouse-pad` 启动 PID 10420，`SessionId=1`（3:29:24），
stderr 0 字节、日志 3:29:28 更新，随后鼠标可正常驱动。

## 判据

- 不要凭"进程还活着 / 手机显示已连接 / PeerJS 握手成功"判断受控端可输入；一定要看 **SessionId** 和 **stderr**。
- 2026-10-04 KB 记录过从 SSH 直接起进程或 `schtasks /IT` 落 Session 0；本次实测**已注册为 Interactive 的计划任务**
  用 `Start-ScheduledTask` 启动确实进了交互会话（`SessionId=1`）。不要外推成"从 SSH 直接起也行"；
  每次以 `Get-Process` 的 `SessionId` 实测为准。
- 出问题时先看受控端 `real_pad_server.err` 有没有 `op ... failed`，不要先怀疑 PeerJS / 前端。