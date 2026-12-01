"""One-shot final-bundle startup and idle safe-quit test, using no real library.

The caller must explicitly allow a native UI process outside the file sandbox.
This uses /tmp spelling intentionally; the native/Python canonical identity must
agree on /private/tmp. It never enables receive or changes a login item.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re
import socket
import subprocess
import tempfile
import time
import traceback
import urllib.error
import urllib.request
import runpy

APP_VERSION = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'version.py'))['APP_VERSION']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def exclusive(path, value):
    with Path(path).open('x') as handle:
        json.dump(value, handle, indent=2, allow_nan=False)
        handle.write('\n')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--result', type=Path, required=True)
    args = parser.parse_args()
    started = args.result.with_suffix('.started.json')
    if args.result.exists() or started.exists():
        raise FileExistsError('Preserve the first startup test result')
    app = args.app.resolve()
    exe = app/'Contents/MacOS/PhotoDock'
    manifest_path = app/'Contents/Resources/build-manifest.json'
    manifest = json.loads(manifest_path.read_text())
    native = Path(__file__).resolve().parent/'PhotoDockApp.swift'
    assert manifest['native_source_sha256'] == sha(native)
    # Do not resolve this spelling before giving it to the native host.
    root = Path(tempfile.mkdtemp(prefix='photodock-v0458-ui-fixed-', dir='/tmp'))
    assert str(root).startswith('/tmp/')
    data = root/'data'
    data.mkdir()
    logs = root/'logs'
    log = logs/'desktop.log'
    canonical = str(data.resolve())
    root_hash = hashlib.sha256(canonical.encode()).hexdigest()
    port = 18773
    with socket.socket() as check:
        check.bind(('127.0.0.1', port))
    command = [str(exe), '--data-root', str(data), '--log-root', str(logs),
               '--port', str(port), '--no-receive', '--no-open']
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = 'http://127.0.0.1:%d/' % port
    result = dict(passed=False, app=str(app), command=command+['--exit-after', '15'],
                  data_root_argument=str(data), canonical_data_root=canonical,
                  expected_root_identity=root_hash, port=port,
                  source_sha256=sha(native), executable_sha256=sha(exe),
                  build_manifest_sha256=sha(manifest_path),
                  info_plist_sha256=sha(app/'Contents/Info.plist'),
                  test_script_sha256=sha(__file__),
                  receiver_requested=False, browser_requested=False,
                  login_registration_requested=False, backend_signals=0,
                  source_media_reads=0, SDK_camera_calls=0, cleanup=[])
    exclusive(started, result)
    host = None
    handles = []

    def config():
        value = json.loads(subprocess.check_output(command+['--print-config'], text=True, timeout=8))
        assert value['login_registration_changed'] is False
        assert value['launches_backend'] is False
        assert value['data_root'] == canonical
        assert value['root_identity'] == root_hash
        return value

    def status():
        with opener.open(base+'api/desktop/status', timeout=2) as response:
            value = json.load(response)
        assert value['protocol'] == 1 and value['product'] == 'PhotoDock'
        assert value['version'] == APP_VERSION and value['http_port'] == port
        assert value['root_identity'] == root_hash
        state = value['status']
        assert state['phase'] == 'running'
        assert state['receiver_running'] is False
        for key in ('active_transfers', 'accepted_data_channels', 'active_compositions',
                    'active_imports', 'active_scans', 'other_workers', 'active_operations'):
            assert state[key] == 0, (key, state[key])
        assert state['busy'] is False and state['can_stop'] is True
        return value

    def wait_for(action, seconds):
        deadline = time.monotonic()+seconds
        last = None
        while time.monotonic() < deadline:
            try:
                value = action()
                if value:
                    return value
            except (urllib.error.URLError, ConnectionError, OSError) as error:
                last = str(error)
            time.sleep(.15)
        raise TimeoutError('Condition timed out: '+str(last))

    def backend_absent():
        try:
            with opener.open(base+'api/desktop/status', timeout=1):
                return False
        except urllib.error.URLError as error:
            return isinstance(error.reason, ConnectionRefusedError) or (
                isinstance(error.reason, OSError) and error.reason.errno == 61)

    try:
        existing = subprocess.check_output(['/bin/ps', '-axo', 'pid=,args='], text=True)
        result['preexisting_photodock_hosts'] = [line.strip() for line in existing.splitlines()
            if '/Contents/MacOS/PhotoDock' in line and not any(
                marker in line for marker in ('test_host_startup.py', 'exec_command'))]
        assert not result['preexisting_photodock_hosts']
        before = config()
        result['config_before'] = before
        out = (root/'host-stdout.log').open('x')
        err = (root/'host-stderr.log').open('x')
        handles.extend((out, err))
        host = subprocess.Popen(command+['--exit-after', '15'], stdin=subprocess.DEVNULL,
                                stdout=out, stderr=err)
        result['host_pid'] = host.pid
        actual = wait_for(status, 12)
        assert actual['pid'] != host.pid and host.poll() is None
        actual_argv = subprocess.check_output(['/bin/ps', '-p', str(host.pid), '-o', 'args='], text=True).strip()
        assert actual_argv.startswith(str(exe)+' ')
        assert '--data-root '+str(data) in actual_argv
        assert '--port '+str(port) in actual_argv
        result['host_argv_verified'] = True
        result['actual_backend'] = actual
        wait_for(lambda: log.exists() and 'Backend ready; identity and library hash verified.' in log.read_text(), 5)
        settings_sha = sha(data/'settings.json')
        host.wait(timeout=22)
        assert host.returncode == 0
        wait_for(backend_absent, 5)
        # Read-only config query: never registers/unregisters a login item.
        after = config()
        result['config_after'] = after
        assert before['login_item_status'] == after['login_item_status']
        assert sha(data/'settings.json') == settings_sha
        assert sha(native) == result['source_sha256']
        assert sha(exe) == result['executable_sha256']
        text = log.read_text()
        forbidden = [line for line in text.splitlines() if any(marker in line for marker in (
            'Error:', '身份或版本核对失败', '无法安全退出'))]
        assert not forbidden, forbidden
        assert text.count('Bundled backend started pid=') == 1
        assert text.count('Backend ready; identity and library hash verified.') == 1
        assert 'Backend exited status=0; no forced termination used.' in text
        assert text.count('Menu-bar host exited.') == 1
        result.update(passed=True, host_exit_code=host.returncode,
                      backend_absent_after_safe_quit=True,
                      canonical_tmp_alias_verified=True,
                      login_status_exact_unchanged=True,
                      settings_sha256_unchanged=settings_sha,
                      forbidden_error_lines=forbidden,
                      backend_started_once=True, source_and_executable_unchanged=True)
    except Exception:
        result['traceback'] = traceback.format_exc()
    finally:
        if not result['passed'] and not backend_absent():
            try:
                current = status()
                with opener.open(base, timeout=2) as response:
                    html = response.read().decode()
                token = re.search(r'<meta\s+name="photodock-token"\s+content="([A-Za-z0-9_-]+)"', html).group(1)
                request = urllib.request.Request(base+'api/desktop/stop',
                    data=json.dumps({'expected_instance_id': current['instance_id']}).encode(),
                    headers={'Content-Type': 'application/json', 'X-PhotoDock-Token': token}, method='POST')
                with opener.open(request, timeout=3) as response:
                    stopped = json.load(response)
                assert stopped['ok'] is True and stopped['accepted'] is True
                wait_for(backend_absent, 5)
                result['cleanup'].append(dict(authenticated_idle_backend_stop=True))
            except Exception as error:
                result['cleanup'].append(dict(backend_cleanup_error=str(error)))
        if host is not None and host.poll() is None:
            try:
                host.wait(timeout=8)
            except subprocess.TimeoutExpired:
                result['cleanup'].append(dict(host_still_alive=host.pid,
                    note='No forced host/backend signal was sent; parent must inspect isolated process.'))
        for handle in handles:
            handle.close()
        result['host_exit_code'] = None if host is None else host.poll()
        if log.exists():
            result['log_path'] = str(log.resolve())
            result['log_sha256'] = sha(log)
        result['output_logs'] = {str(path.resolve()): sha(path) for path in (
            root/'host-stdout.log', root/'host-stderr.log') if path.exists()}
        exclusive(args.result, result)
    print(json.dumps({key: result.get(key) for key in ('passed', 'host_exit_code',
        'canonical_tmp_alias_verified', 'backend_absent_after_safe_quit',
        'login_status_exact_unchanged', 'forbidden_error_lines', 'log_path')}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
