#!/usr/bin/env bash
# cua-heartbeat.sh — 控制端心跳（cron @reboot + 每 2 分钟）
#  · 单实例（flock）：本机不会自己抢自己
#  · 业务隧道 connect：cua27→18445 / cua27b→18448 / cua27c→18449（各自独立 peer）
#    + 救援隧道 cua27r→18446
#  · 多 master 场景：一条隧道只归一个 master；本机按 id 列表 failover，绝不与他人共享 peer
#  · 业务全断 → 救援通道判定：daemon 活=隧道故障→重启业务 expose；daemon 病→重启 daemon
set -uo pipefail
exec 9>/tmp/cua-heartbeat.lock; flock -n 9 || exit 0

P2P=/usr/local/bin/p2ptun
SECRET='ab112532416862621c6db171'
TOK='c251e4ed507308ecb21d957d14bbd177'
LOG="$HOME/.cua-heartbeat.log"
STATE=/tmp/cua-active-tunnel
BIZ=("cua27:18445" "cua27b:18448" "cua27c:18449")
RESCUE_PEER=cua27r; RESCUE_PORT=18446

log() { echo "$(date '+%F %T') $*" >> "$LOG"; tail -n 400 "$LOG" > "$LOG.tmp" 2>/dev/null && mv "$LOG.tmp" "$LOG"; }
tcp_up() { (exec 3<>/dev/tcp/127.0.0.1/"$1") 2>/dev/null && exec 3<&-; }
ensure_connect() { # $1=peer $2=port
  local pat="p2ptun connect -peer [${1:0:1}]${1:1} "
  if ! pgrep -f "$pat" >/dev/null 2>&1; then
    nohup "$P2P" connect -peer "$1" -secret "$SECRET" -listen "127.0.0.1:$2" >> "/tmp/p2p-$1.log" 2>&1 9>&- &   # 9>&- 关键：子进程不能继承 flock 的 fd，否则锁被永久占住、心跳失效
    log "START connect $1 -> 127.0.0.1:$2"
  fi
}
probe() { # $1=port → 200/000
  curl -s -m 8 -o /dev/null -w '%{http_code}' -X POST "127.0.0.1:$1/mcp" \
    -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' \
    -H 'Accept: application/json, text/event-stream' \
    -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"heartbeat","version":"1"}}}'
}
rescue() { curl -s -m 12 "http://127.0.0.1:$RESCUE_PORT$1"; }

for t in "${BIZ[@]}" "$RESCUE_PEER:$RESCUE_PORT"; do ensure_connect "${t%%:*}" "${t##*:}"; done
for i in 1 2 3; do tcp_up 18445 && break; sleep 4; done

for t in "${BIZ[@]}"; do
  peer="${t%%:*}"; port="${t##*:}"
  for i in 1 2; do
    code=$(probe "$port")
    if [ "$code" = "200" ]; then
      prev=$(cat "$STATE" 2>/dev/null | awk '{print $1}')
      [ "$prev" != "$peer" ] && log "业务可用隧道 = $peer (127.0.0.1:$port)$([ -n "${prev:-}" ] && echo "  ← 从 $prev 切换")"
      echo "$peer $port" > "$STATE"
      exit 0
    fi
    sleep 5
  done
  log "隧道 $peer(127.0.0.1:$port) 探测失败 code=$code"
done

st=$(rescue /status)
if [ -z "$st" ]; then log "业务+救援双断：等对端 keeper（≤60s）或本机 connect 重建"; exit 0; fi
daemon_ok=$(printf '%s' "$st" | jq -r '.mcp.ok' 2>/dev/null)
tun=$(printf '%s' "$st" | jq -r '.tunnels' 2>/dev/null)
log "救援在；对端 daemon mcp.ok=$daemon_ok；tunnels: $tun"
if [ "$daemon_ok" = "true" ]; then
  log "→ 判定隧道问题：重启全部业务 expose"; rescue '/restart?what=expose' >/dev/null
else
  log "→ 判定 daemon 问题：重启 daemon"; rescue '/restart?what=daemon' >/dev/null
fi
sleep 25
log "复检 18445 code=$(probe 18445)"
