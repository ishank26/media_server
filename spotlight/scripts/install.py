#!/usr/bin/python3
"""Install Lumen in the current user's account; no root or network listener."""
from pathlib import Path
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home()
CHANGES = []
SHORTCUT_BEFORE = None
TIMER_WAS_ACTIVE = False
TIMER_WAS_ENABLED = False
STARTED = False
SHORTCUT_TOUCHED = False
BACKUP = HOME / '.local/state/lumen-search' / datetime.datetime.now(datetime.timezone.utc).strftime('install-%Y%m%dT%H%M%S%fZ')

def put(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink(): raise RuntimeError('Refusing existing symlink: ' + str(path))
    CHANGES.append((path, path.read_bytes() if path.exists() else None, (path.stat().st_mode & 0o777) if path.exists() else mode))
    if path.exists():
        dest = BACKUP / path.relative_to(HOME)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
    fd, tmp = tempfile.mkstemp(prefix='.lumen-install-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream: stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.chmod(tmp, mode); os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def unit_state(unit):
    result = subprocess.run(['systemctl','--user','show',unit,'-p','LoadState','-p','ActiveState','-p','MainPID'],capture_output=True,text=True)
    values = dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
    if values.get('LoadState') not in {'loaded','not-found'} or values.get('ActiveState') not in {'active','activating','inactive','failed','deactivating'}:
        raise RuntimeError('Could not determine Lumen unit state: '+unit)
    return values

def enabled_state():
    result = subprocess.run(['systemctl','--user','is-enabled','lumen-index.timer'],capture_output=True,text=True)
    value=result.stdout.strip()
    if value not in {'enabled','disabled','not-found'}:
        raise RuntimeError('Could not determine Lumen timer enablement')
    return value

def quiescent():
    for unit in ['lumen-index.service','lumen-index.timer']:
        values=unit_state(unit)
        if values.get('ActiveState') not in {'inactive','failed'} or (unit.endswith('.service') and values.get('MainPID') != '0'):
            raise RuntimeError('Could not verify stopped Lumen units; retain installed files and backup for recovery')

def main():
    global TIMER_WAS_ACTIVE, TIMER_WAS_ENABLED, SHORTCUT_BEFORE, STARTED, SHORTCUT_TOUCHED
    os.umask(0o077)
    subprocess.run([str(HOME / '.cargo/bin/cargo'), 'build', '--release', '--locked', '-j', '2'], cwd=ROOT, check=True)
    service=unit_state('lumen-index.service')
    if service['ActiveState'] not in {'inactive','failed'} or service.get('MainPID') != '0':
        raise RuntimeError('An index refresh is active. Wait for it to finish before upgrading.')
    TIMER_WAS_ACTIVE = unit_state('lumen-index.timer')['ActiveState'] == 'active'
    TIMER_WAS_ENABLED = enabled_state() == 'enabled'
    old = subprocess.run(['xfconf-query', '-c', 'xfce4-keyboard-shortcuts', '-p', '/commands/custom/<Super>space'], capture_output=True, text=True)
    SHORTCUT_BEFORE = old.stdout.strip() if old.returncode == 0 else None
    STARTED = True
    BACKUP.mkdir(parents=True, mode=0o700)
    # Quiesce timer first; it may have fired since the initial state snapshot.
    for unit in ['lumen-index.timer','lumen-index.service']:
        subprocess.run(['systemctl','--user','stop',unit],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    quiescent()
    binary = HOME / '.local/bin/lumen-search'
    ui = HOME / '.local/lib/lumen-search/lumen.py'
    # Dedicated paths only. Existing previous Lumen versions are retained privately.
    put(binary, (ROOT / 'target/release/lumen-search').read_bytes(), 0o755)
    put(ui, (ROOT / 'ui/lumen.py').read_bytes())
    import shlex
    launcher = HOME / '.local/bin/lumen'
    put(launcher, ('#!/bin/sh\nexec /usr/bin/python3 ' + shlex.quote(str(ui)) + ' "$@"\n').encode(), 0o755)
    config = HOME / '.config/lumen-search/config.json'
    if not config.exists():
        default = subprocess.check_output([str(binary), 'default-config'])
        put(config, default, 0o600)
    desktop = ('[Desktop Entry]\nType=Application\nName=Lumen\nGenericName=Semantic System Search\nComment=Find files and applications by name or meaning\nExec="' + str(launcher) + '"\nIcon=system-search\nTerminal=false\nCategories=Utility;\nKeywords=Search;Files;Launcher;Spotlight;Gemma;\nStartupNotify=true\nDBusActivatable=false\n')
    put(HOME / '.local/share/applications/local.lumen.Search.desktop', desktop.encode())
    unit = '''[Unit]
Description=Lumen private file and application index
After=graphical-session.target

[Service]
Type=oneshot
ExecStart=%h/.local/bin/lumen-search index --embed-limit 1024
Nice=19
IOSchedulingClass=idle
CPUQuota=35%
MemoryHigh=256M
MemoryMax=512M
TimeoutStartSec=20min
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths=%h/.local/share/lumen-search
PrivateTmp=yes
'''
    timer = '''[Unit]
Description=Refresh the Lumen search index

[Timer]
OnStartupSec=2min
OnUnitInactiveSec=5min
RandomizedDelaySec=20
Unit=lumen-index.service

[Install]
WantedBy=timers.target
'''
    state = HOME / '.local/share/lumen-search'; state.mkdir(parents=True, exist_ok=True); state.chmod(0o700)
    put(HOME / '.config/systemd/user/lumen-index.service', unit.encode())
    put(HOME / '.config/systemd/user/lumen-index.timer', timer.encode())
    subprocess.run(['systemd-analyze', '--user', 'verify', str(HOME / '.config/systemd/user/lumen-index.service'), str(HOME / '.config/systemd/user/lumen-index.timer')], check=True)
    subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
    # Super+Space does not replace Xfce's existing Alt+Space window menu.
    key = '/commands/custom/<Super>space'
    shortcut = SHORTCUT_BEFORE is None or SHORTCUT_BEFORE == str(launcher)
    if shortcut:
        args = ['xfconf-query', '-c', 'xfce4-keyboard-shortcuts', '-p', key, '-s', str(launcher)]
        if SHORTCUT_BEFORE is None: args += ['-n', '-t', 'string']
        SHORTCUT_TOUCHED = True
        subprocess.run(args, check=True)
    # This is user-scoped. The existing Gemma service and host services are untouched.
    subprocess.run(['systemctl', '--user', 'enable', '--now', 'lumen-index.timer'], check=True)
    subprocess.run(['systemctl', '--user', 'start', '--no-block', 'lumen-index.service'], check=True)
    receipt = {'binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest(), 'source': str(ROOT), 'shortcut': 'Super+Space' if shortcut else 'Existing shortcut preserved; use Applications menu', 'backup': str(BACKUP)}
    put(HOME / '.local/state/lumen-search/install-receipt.json', json.dumps(receipt, indent=2).encode(), 0o600)
    print(json.dumps(receipt, indent=2))

def rollback():
    if not STARTED: return
    # Stop new work before restoring old code. Preserve runtime data for inspection.
    for unit in ['lumen-index.timer', 'lumen-index.service']:
        subprocess.run(['systemctl','--user','stop',unit], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    quiescent()
    if not TIMER_WAS_ENABLED:
        subprocess.run(['systemctl','--user','disable','lumen-index.timer'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if enabled_state() not in {'disabled','not-found'}:
            raise RuntimeError('Rollback could not disable the new index timer; retain backup for recovery')
    for path, previous, mode in reversed(CHANGES):
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            fd, tmp = tempfile.mkstemp(prefix='.lumen-rollback-', dir=path.parent)
            with os.fdopen(fd,'wb') as stream: stream.write(previous); stream.flush(); os.fsync(stream.fileno())
            os.chmod(tmp,mode); os.replace(tmp,path)
    key = '/commands/custom/<Super>space'
    current = subprocess.run(['xfconf-query','-c','xfce4-keyboard-shortcuts','-p',key],capture_output=True,text=True)
    if SHORTCUT_TOUCHED and current.returncode == 0 and current.stdout.strip() == str(HOME/'.local/bin/lumen'):
        args=['xfconf-query','-c','xfce4-keyboard-shortcuts','-p',key]
        args += ['-r'] if SHORTCUT_BEFORE is None else ['-s',SHORTCUT_BEFORE]
        subprocess.run(args,check=True)
    subprocess.run(['systemctl','--user','daemon-reload'],check=True)
    if TIMER_WAS_ENABLED: subprocess.run(['systemctl','--user','enable','lumen-index.timer'],check=True)
    if TIMER_WAS_ACTIVE: subprocess.run(['systemctl','--user','start','lumen-index.timer'],check=True)

if __name__ == '__main__':
    import fcntl
    lock_dir=HOME/'.local/state/lumen-search';lock_dir.mkdir(parents=True,exist_ok=True);lock_dir.chmod(0o700)
    with (lock_dir/'install.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try: main()
        except BaseException:
            rollback()
            raise
