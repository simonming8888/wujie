#!/bin/bash
# 无界看门狗 — 装在 Osaka-2 上，每 5 分钟由 crontab 跑一次。
# 2026-12-10 04:39 +08 无界假死过一次：进程还在、端口占着、但 HTTP 不响应，
# 连接队列堵满。所以只查进程活没活不够，必须做 HTTP 级健康检查。
# 失败两次才重启，避免单次网络抖动误杀。
#
# 安装（delivery 在 4 核上 SSH 到 Osaka-2 后做）：
#   1. 先确认 server.py 是怎么跑的：ps aux | grep '[s]erver.py'，记下目录与启动用户
#      （server.py 绑 80/443，需 root 或 sudo；重启命令按实测的启动方式写）
#   2. 把本脚本放到 server.py 同目录，chmod +x watchdog.sh
#   3. crontab 加一行：*/5 * * * * /bin/bash /path/to/wujie/watchdog.sh
#   4. 验证：curl https://ergoumusehao.cv/ 应为 200；可临时停服务测一次自愈
set -u
DIR="$(cd "$(dirname "$0")" && pwd)"
LOG="$DIR/watchdog.log"
URL="http://127.0.0.1/"
# 健康标准只看 HTTP 状态码，不看 curl 退出码、不下全量 body：
# 沙盒里实测过，ergoumusehao.cv 回 200 但 curl 常报 (18) transfer closed、
# body 只收到一部分（12124 字节的 index.html 只到 0–9346 字节不等），
# 是出口代理/连接复用层面的截断，不是服务挂了；用 -f 会误判下线。
# 真假死时（2026-12-10 那次）是完全无响应，状态码会是 000。
up() {
  code="$(curl -s --max-time 10 -o /dev/null -w '%{http_code}' "$URL" 2>/dev/null || true)"
  [ "$code" = "200" ]
}
# 本机 80 端口走 HTTP，免证书；外网 443 由同一进程提供，80 通即进程能响应。
if up; then
  exit 0
fi
sleep 20
if up; then
  echo "$(date '+%F %T') warn: first probe failed, second ok" >> "$LOG"
  exit 0
fi
echo "$(date '+%F %T') down: restarting wujie server.py" >> "$LOG"
# 实测：server.py 由 systemd wujie.service 以 root 跑（ExecStart=/usr/bin/python3 /home/ubuntu/wujie/server.py，
# Restart=always），所以直接 systemctl restart，不用 pkill/nohup（nohup 兜底在非 root 下绑不了 80/443）。
# 本脚本须以 root 身份跑（装 root 的 crontab），否则 systemctl restart 需要 sudo 密码。
systemctl restart wujie.service
sleep 5
if up; then
  echo "$(date '+%F %T') recovered: wujie back to 200" >> "$LOG"
else
  echo "$(date '+%F %T') FAILED: restart did not recover, needs human" >> "$LOG"
fi
