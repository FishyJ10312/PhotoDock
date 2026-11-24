#!/bin/zsh
set -eu
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements-raw.txt
fi
if .venv/bin/python - <<'CHECK'
import json,sys,urllib.request
try:
    page=urllib.request.urlopen('http://127.0.0.1:8765/',timeout=1).read(1000)
    if b'photodock-token' not in page:sys.exit(1)
    state=json.load(urllib.request.urlopen('http://127.0.0.1:8765/api/state',timeout=1))
    if state.get('version')=='0.4.61':sys.exit(0)
    print('旧版 PhotoDock 仍在运行。请关闭原启动窗口后重新打开此文件，加载 v0.4.61。',file=sys.stderr)
    sys.exit(2)
except Exception:
    sys.exit(1)
CHECK
then
  open "http://127.0.0.1:8765"
  exit 0
else
  task_launch_status=$?
  if [[ "$task_launch_status" == 2 ]]; then exit 1; fi
fi
(sleep 2; open "http://127.0.0.1:8765") &
exec .venv/bin/python app.py --receive
