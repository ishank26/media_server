import importlib.util
from pathlib import Path
from types import SimpleNamespace
import subprocess
import tempfile
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('lumen_install',Path(__file__).resolve().parents[1]/'scripts/install.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class InstallRollbackTests(unittest.TestCase):
    def exercise(self, failure):
        with tempfile.TemporaryDirectory(prefix='lumen-install-fixture-') as d:
            root=Path(d);home=root/'home';source=root/'source'
            (source/'target/release').mkdir(parents=True);(source/'ui').mkdir()
            (source/'target/release/lumen-search').write_bytes(b'synthetic binary')
            (source/'ui/lumen.py').write_bytes(b'# synthetic UI')
            state={'active':False,'enabled':False,'index':False};shortcuts={}
            def run(args,**kwargs):
                rc=0;out=''
                if args[0]=='xfconf-query':
                    key=args[args.index('-p')+1]
                    if '-s' in args: shortcuts[key]=args[args.index('-s')+1]
                    elif '-r' in args: shortcuts.pop(key,None)
                    elif key in shortcuts: out=shortcuts[key]+'\n'
                    else: rc=1
                if args[0]=='systemctl':
                    if 'show' in args:
                        unit=args[3];active=state['index' if unit.endswith('.service') else 'active'];out='LoadState=loaded\nActiveState='+('active' if active else 'inactive')+'\nMainPID='+('123' if active and unit.endswith('.service') else '0')+'\n'
                    if 'is-active' in args: rc=0 if state['index' if args[-1].endswith('.service') else 'active'] else 3
                    if 'is-enabled' in args: rc=0 if state['enabled'] else 1;out='enabled\n' if state['enabled'] else 'disabled\n'
                    if 'enable' in args:
                        state['enabled']=True
                        if '--now' in args:
                            state['active']=True
                            if failure=='partial-enable': raise subprocess.CalledProcessError(1,args)
                    if 'start' in args: state['index' if args[-1].endswith('.service') else 'active']=True
                    if 'stop' in args: state['index' if args[-1].endswith('.service') else 'active']=False
                    if 'disable' in args: state['enabled']=False
                return SimpleNamespace(returncode=rc,stdout=out)
            put=m.put
            def write(path,data,mode=0o644):
                if failure=='receipt' and path.name=='install-receipt.json': raise OSError('synthetic write failure')
                return put(path,data,mode)
            with patch.multiple(m,HOME=home,ROOT=source,BACKUP=home/'backup',CHANGES=[],SHORTCUT_BEFORE=None,TIMER_WAS_ACTIVE=False,TIMER_WAS_ENABLED=False,STARTED=False,SHORTCUT_TOUCHED=False),patch.object(m.subprocess,'run',side_effect=run),patch.object(m.subprocess,'check_output',return_value=b'{}'),patch.object(m,'put',side_effect=write):
                with self.assertRaises((OSError,subprocess.CalledProcessError)):
                    try: m.main()
                    except BaseException:
                        m.rollback();raise
                self.assertEqual(state,{'active':False,'enabled':False,'index':False})
                self.assertFalse(shortcuts)
                self.assertFalse((home/'.local/bin/lumen').exists())
                self.assertFalse((home/'.config/systemd/user/lumen-index.service').exists())
    def test_partial_enable_cleanup(self): self.exercise('partial-enable')
    def test_receipt_failure_cleanup(self): self.exercise('receipt')

if __name__=='__main__':unittest.main()
