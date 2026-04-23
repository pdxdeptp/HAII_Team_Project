# 烹饪助手 — 本地前后端一键启停（需已安装 https://github.com/casey/just ）
# 用法：just start | just stop | just restart | just status

set shell := ['/usr/bin/env', 'bash', '-eu', '-o', 'pipefail', '-c']

# 默认列出可用命令
default:
	@just --list

# 启动后端（8000）与前端（5173），日志写入 .run/*.log
start:
	#!/usr/bin/env bash
	set -euo pipefail
	root="{{ justfile_directory() }}"
	run="$root/.run"
	mkdir -p "$run"
	uvicorn_bin="$root/backend/.venv/bin/uvicorn"
	if [[ ! -x "$uvicorn_bin" ]]; then
		echo "未找到 backend/.venv/bin/uvicorn。请先: cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt" >&2
		exit 1
	fi
	if [[ ! -f "$root/frontend/package.json" ]]; then
		echo "未找到 frontend/package.json" >&2
		exit 1
	fi

	start_one() {
		local name="$1" pidfile="$2" logfile="$3"
		shift 3
		if [[ -f "$pidfile" ]] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
			echo "[$name] 已在运行 (pid $(cat "$pidfile"))"
			return 0
		fi
		rm -f "$pidfile"
		nohup "$@" >>"$logfile" 2>&1 &
		echo $! >"$pidfile"
		echo "[$name] 已启动 pid $(cat "$pidfile")，日志: $logfile"
	}

	start_one "backend" "$run/backend.pid" "$run/backend.log" \
		bash -lc "cd \"$root/backend\" && exec \"$uvicorn_bin\" main:app --host 127.0.0.1 --port 8000"
	# 非交互 bash 常把 nvm 的旧 Node 放前面，导致 Vite 8 崩溃；优先 Homebrew 的 Node（需 20+）
	start_one "frontend" "$run/frontend.pid" "$run/frontend.log" \
		bash -lc "export PATH=\"/opt/homebrew/bin:/usr/local/bin:\$PATH\"; cd \"$root/frontend\" && exec npm run dev"
	echo ""
	echo "后端: http://127.0.0.1:8000/health"
	echo "前端: 默认 http://127.0.0.1:5173 （见 frontend.log）"
	echo "停止: just stop"

# 停止前后端（先按 pid，必要时清理占用端口的进程）
stop:
	#!/usr/bin/env bash
	set -euo pipefail
	root="{{ justfile_directory() }}"
	run="$root/.run"

	kill_pidfile() {
		local label="$1" pidfile="$2"
		if [[ ! -f "$pidfile" ]]; then
			return 0
		fi
		local pid
		pid="$(cat "$pidfile")"
		if [[ -n "${pid:-}" ]] && kill -0 "$pid" 2>/dev/null; then
			kill "$pid" 2>/dev/null || true
			for _ in $(seq 1 30); do
				kill -0 "$pid" 2>/dev/null || break
				sleep 0.1
			done
			if kill -0 "$pid" 2>/dev/null; then
				kill -9 "$pid" 2>/dev/null || true
			fi
			echo "[$label] 已停止 (pid $pid)"
		else
			echo "[$label] pid 文件过期，已清理"
		fi
		rm -f "$pidfile"
	}

	clean_port() {
		local port="$1"
		local pids
		pids="$(lsof -ti:"$port" 2>/dev/null || true)"
		if [[ -n "${pids:-}" ]]; then
			echo "$pids" | xargs kill 2>/dev/null || true
			echo "[port $port] 已尝试结束占用进程"
		fi
	}

	kill_pidfile "backend" "$run/backend.pid"
	kill_pidfile "frontend" "$run/frontend.pid"
	# 防止子进程仍占用端口（如 vite / node）
	clean_port 8000
	clean_port 5173
	echo "完成。"

# 先 stop 再 start
restart: stop start

# 查看进程与端口是否在监听
status:
	#!/usr/bin/env bash
	set -euo pipefail
	root="{{ justfile_directory() }}"
	run="$root/.run"
	check_svc() {
		local label="$1" pidfile="$2" port="$3"
		if [[ -f "$pidfile" ]] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
			echo "[$label] 运行中 pid $(cat "$pidfile")"
		else
			echo "[$label] 未运行（无有效 pid）"
		fi
		if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
			echo "  端口 $port: 监听中"
		else
			echo "  端口 $port: 未监听"
		fi
	}
	check_svc "backend" "$run/backend.pid" 8000
	check_svc "frontend" "$run/frontend.pid" 5173
	if [[ -f "$run/backend.log" ]]; then
		echo "日志: $run/backend.log  $run/frontend.log"
	fi
