"""Isolated actual .app recovery test. Parent launches this only after other UI tests exit.

Uses a new empty library, loopback port18772, and --no-receive/--no-open.
Only the argv-verified first menu host receives the deliberate crash signal.
The backend never receives a signal: cleanup uses its authenticated instance API.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import signal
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
    with Path(path).open('x') as file:
        json.dump(value, file, indent=2, allow_nan=False)
        file.write('\n')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--result', type=Path, required=True)
    args = parser.parse_args()
    if args.result.exists() or args.result.with_suffix('.started.json').exists():
        raise FileExistsError('Preserve this recovery-test first result')
    executable = args.app.resolve()/'Contents/MacOS/PhotoDock'
    assert executable.is_file()
    root = Path(tempfile.mkdtemp(prefix='photodock-v0458-native-recovery-', dir='/tmp')).resolve()
    data = root/'data'; data.mkdir()
    log = root/'logs/desktop.log'
    port = 18772
    # Check availability without talking to or stopping another localhost app.
    with socket.socket() as check:
        check.bind(('127.0.0.1', port))
    root_hash = hashlib.sha256(str(data.resolve()).encode()).hexdigest()
    base = 'http://127.0.0.1:%d/' % port
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    command = [str(executable), '--data-root', str(data), '--log-root', str(root/'logs'),
               '--no-receive', '--no-open', '--port', str(port)]
    hosts = []
    handles = []
    before_binary_sha = sha(executable)
    result = dict(passed=False, app=str(args.app.resolve()), executable_sha256=before_binary_sha,
                  work_root=str(root), port=port, root_identity=root_hash,
                  receiver_requested=False, browser_requested=False,
                  backend_signals=0, SDK_camera_calls=0, source_media_reads=0,
                  login_registration_requested=False, cleanup=[])
    exclusive(args.result.with_suffix('.started.json'), dict(result, test_script_sha256=sha(__file__)))

    def status():
        with opener.open(base+'api/desktop/status', timeout=2) as response:
            value = json.load(response)
        assert value['protocol'] == 1 and value['product'] == 'PhotoDock'
        assert value['version'] == APP_VERSION and value['http_port'] == port
        assert value['root_identity'] == root_hash
        assert value['status']['receiver_running'] is False
        assert value['status']['active_transfers'] == 0
        assert value['status']['accepted_data_channels'] == 0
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
        raise TimeoutError('Test condition timed out: '+str(last))

    def config():
        output = subprocess.check_output(command+['--print-config'], text=True, timeout=8)
        value = json.loads(output)
        assert value['login_registration_changed'] is False and value['launches_backend'] is False
        assert value['root_identity'] == root_hash
        return value

    def launch(name, exit_after=None):
        out = (root/(name+'-stdout.log')).open('x')
        err = (root/(name+'-stderr.log')).open('x')
        handles.extend((out,err))
        process = subprocess.Popen(command+(['--exit-after',str(exit_after)] if exit_after else []),
                                   stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        hosts.append(process)
        return process

    def graceful_backend_cleanup():
        current = status()
        assert current['status']['can_stop'] is True
        with opener.open(base,timeout=2) as response:
            html=response.read().decode()
        token=re.search(r'<meta\s+name="photodock-token"\s+content="([A-Za-z0-9_-]+)"',html).group(1)
        request=urllib.request.Request(base+'api/desktop/stop',
            data=json.dumps({'expected_instance_id':current['instance_id']}).encode(),
            headers={'Content-Type':'application/json','X-PhotoDock-Token':token}, method='POST')
        with opener.open(request,timeout=3) as response:
            stop=json.load(response)
        assert stop['ok'] is True and stop['accepted'] is True
        return dict(instance_id=current['instance_id'],pid=current['pid'],accepted=True)

    def absent_backend():
        try:
            status()
        except urllib.error.URLError as error:
            if isinstance(error.reason, ConnectionRefusedError): return True
            if isinstance(error.reason,OSError) and error.reason.errno==61:return True
        return False

    try:
        before=config();result['login_status_before']=before['login_item_status']
        first=launch('host1')
        initial=wait_for(status,20)
        assert first.poll() is None and initial['status']['can_stop'] is True
        wait_for(lambda: log.exists() and 'Backend ready; identity and library hash verified.' in log.read_text(),8)
        settings_sha=sha(data/'settings.json')
        initial_log=log.read_text()
        backend_pid=initial['pid']
        assert backend_pid != first.pid
        actual_args=subprocess.check_output(['/bin/ps','-p',str(first.pid),'-o','args='],text=True).strip()
        assert actual_args.startswith(str(executable)+' ')
        assert '--data-root '+str(data) in actual_args and '--port '+str(port) in actual_args
        result['host1']=dict(pid=first.pid,argv_verified=True,return_before_crash=first.poll())
        result['initial_backend']=dict(pid=backend_pid,instance_id=initial['instance_id'],status=initial['status'])
        os.kill(first.pid,signal.SIGKILL)
        first.wait(timeout=5)
        assert first.returncode == -signal.SIGKILL
        result['deliberate_test_host_crashes']=1
        time.sleep(1.5)  # Allow Launch Services to remove only the dead host registration.
        after_crash=status()
        assert after_crash['pid']==backend_pid and after_crash['instance_id']==initial['instance_id']
        assert after_crash['status']['phase']=='running' and after_crash['status']['can_stop'] is True
        assert sha(data/'settings.json')==settings_sha
        result['EOF_backend_kept_alive_same_instance']=True
        second=launch('host2',exit_after=9)
        wait_for(lambda: log.exists() and 'Reconnected to a matching PhotoDock desktop instance' in log.read_text()[len(initial_log):],12)
        recovered=status()
        assert recovered['pid']==backend_pid and recovered['instance_id']==initial['instance_id']
        result['host2']=dict(pid=second.pid,recovered_existing_backend_pid=backend_pid)
        second.wait(timeout=20)
        assert second.returncode==0
        wait_for(absent_backend,5)
        after=config();result['login_status_after']=after['login_item_status']
        state=lambda value: 'off' if value in (0,3) else 'on' if value==1 else 'approval' if value==2 else 'unknown'
        assert state(before['login_item_status'])==state(after['login_item_status'])
        result['login_status_exact_unchanged']=before['login_item_status']==after['login_item_status']
        result['login_effective_state_unchanged']=True
        assert sha(data/'settings.json')==settings_sha
        assert sha(executable)==before_binary_sha
        text=log.read_text()
        assert text.count('Bundled backend started pid=')==1
        assert text.count('Menu-bar host exited.')==1  # First host was intentionally killed, not gracefully exited.
        result.update(passed=True,normal_recovered_host_exit=second.returncode,
            backend_started_once=True,backend_absent_after_safe_stop=True,
            settings_sha256_unchanged=settings_sha,executable_unchanged=True,
            log_path=str(log),log_sha256=sha(log))
    except Exception:
        result['traceback']=traceback.format_exc()
    finally:
        if not result['passed']:
            try:
                result['cleanup'].append(dict(authenticated_idle_backend_stop=graceful_backend_cleanup()))
                wait_for(absent_backend,5)
            except Exception as error:result['cleanup'].append(dict(backend_cleanup_error=str(error)))
            for host in hosts:
                if host.poll() is None:
                    try:
                        # Only dispose an owned UI process after proving that
                        # its isolated backend is no longer listening.
                        assert absent_backend()
                        actual_args=subprocess.check_output(['/bin/ps','-p',str(host.pid),'-o','args='],text=True).strip()
                        assert actual_args.startswith(str(executable)+' ') and '--data-root '+str(data) in actual_args
                        host.terminate();host.wait(timeout=5)
                        result['cleanup'].append(dict(owned_host_terminated_after_backend_stop=host.pid))
                    except Exception as error:result['cleanup'].append(dict(host=host.pid,cleanup_error=str(error)))
        for handle in handles:handle.close()
        result['host_exit_codes']=[dict(pid=p.pid,returncode=p.poll()) for p in hosts]
        result['test_script_sha256']=sha(__file__)
        exclusive(args.result,result)
    print(json.dumps({key:result.get(key) for key in ('passed','work_root','EOF_backend_kept_alive_same_instance','backend_started_once','backend_absent_after_safe_stop','login_effective_state_unchanged')}))
    return 0 if result['passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
