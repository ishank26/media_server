"""Manual-only startup cleanup fixtures; offline execution owner-authorized.

Future execution selects candidate AST functions with fake stack boundaries.
No source imports, subprocesses, containers, runtime paths or credentials.
"""
import ast
import io
import json
import os
from pathlib import Path
import subprocess
import traceback
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def forbidden(*args, **kwargs):
    raise AssertionError('Live process or privilege action forbidden in deferred fixtures')


def candidate():
    policy=ast.parse((ROOT/'scripts/linux/policy.py').read_text())
    tree=ast.parse((ROOT/'scripts/linux/media_server.py').read_text())
    selected={'service_stop_states','_stop_failed_start_service','cleanup_failed_application_start','start'}
    constants={}
    for node in tree.body:
        if isinstance(node,ast.Assign):
            for target in node.targets:
                if isinstance(target,ast.Name) and target.id in {'STARTUP_WORK_SERVICES','STARTUP_RETAINED_SERVICES'}:
                    constants[target.id]=ast.literal_eval(node.value)
    nodes=[node for node in policy.body if isinstance(node,(ast.ClassDef,ast.FunctionDef)) and node.name in {'GateError','require'}]
    nodes += [node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in selected]
    if {node.name for node in nodes} != selected|{'GateError','require'}:
        raise AssertionError('Reviewed startup helper inventory changed')
    ns=dict(constants,json=json)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(ROOT/'scripts/linux/media_server.py'),'exec'),ns)
    return ns


class FakeStack:
    def __init__(self, ns):
        self.ns=ns;self.env={'MINIMUM_FREE_GIB':'200'};self.root=Path('/unused-fixture-root');self.intel_services=set()
        self.states={name:{'State':{'Running':True}} for name in ('qbittorrent',*ns['STARTUP_WORK_SERVICES'],*ns['STARTUP_RETAINED_SERVICES'])}
        self.calls=[];self.stop_errors=set();self.stop_codes={};self.no_stop=set();self.inspect_errors={};self.containment_errors=set();self.qbit_error=False
        self.bulk_failure=None;self.config_failure=None;self.full_containment_failure=None
    def config(self):
        self.calls.append(('config',))
        if self.config_failure:raise self.config_failure
        return {}
    def compose(self,*args,**kwargs):
        self.calls.append(('compose',args,kwargs))
        if args[0]=='stop':
            name=args[-1]
            if name in self.stop_errors:raise self.ns['GateError']('synthetic stop failure')
            if name not in self.no_stop:self.states[name]={'State':{'Running':False}}
            return NS(returncode=self.stop_codes.get(name,0))
        if args[0]!='up':raise AssertionError('Unexpected Compose mutation')
        services=[name for name in args[1:] if name in self.states]
        for name in services:self.states[name]={'State':{'Running':True}}
        if any(name in self.ns['STARTUP_WORK_SERVICES'] for name in services) and self.bulk_failure:
            raise self.bulk_failure
        return NS(returncode=0)
    def stop_qbit(self):
        self.calls.append(('stop_qbit',))
        if self.qbit_error:raise self.ns['GateError']('synthetic qbit stop failure')
        if 'qbittorrent' not in self.no_stop:self.states['qbittorrent']={'State':{'Running':False}}
    def inspect(self,name,required=True):
        self.calls.append(('inspect',name,required))
        left=self.inspect_errors.get(name,0)
        if left:
            self.inspect_errors[name]=left-1;raise self.ns['GateError']('synthetic inspect unavailable')
        return self.states.get(name)
    def containment(self,selected=None):
        self.calls.append(('containment',selected))
        if selected is None and self.full_containment_failure:raise self.full_containment_failure
        if selected and selected[0] in self.containment_errors:raise self.ns['GateError']('synthetic containment drift')
    def healthy(self):return True
    def wait(self,predicate,timeout=120):
        self.calls.append(('wait',timeout));predicate()


class StartCleanupCases(unittest.TestCase):
    def setUp(self):
        if os.geteuid()==0:raise RuntimeError('Use an ordinary user for deferred fixtures')
        for name in ('Popen','run','call','check_call','check_output'):
            guard=patch.object(subprocess,name,side_effect=forbidden);guard.start();self.addCleanup(guard.stop)
        for name in ('system','execv','execve','chown','fchown'):
            guard=patch.object(os,name,side_effect=forbidden);guard.start();self.addCleanup(guard.stop)
        self.ns=candidate();self.stack=FakeStack(self.ns);self.events=[]
        names=('gluetun','qbittorrent','sabnzbd','bindery','jellyfin','plex','radarr','sonarr','prowlarr','seerr','seerr-plex','homepage','uptime-kuma')
        self.ns.update(NETWORKS={name:set() for name in names},validate_storage=lambda *a:None,validate_secrets=lambda *a:None,
                       sab_offline_preflight=lambda *a:None,protected=lambda *a:None,offline_harden=lambda *a:None,
                       intel_gpu=NS(encoding_check=lambda *a,**k:None),Qbit=lambda *a:NS(prefs=lambda:{},harden=lambda:None),
                       privacy_gate=lambda *a:self.events.append('privacy') or {'fixture':'private'},
                       app_policy=lambda *a:self.events.append('application') or {'fixture':'application'},
                       storage_guard=lambda *a,**k:self.events.append('recover' if k.get('recover') else 'storage'))
    def stopped(self):
        return [call[1][-1] for call in self.stack.calls if call[0]=='compose' and call[1][0]=='stop']
    def assert_work_proofs(self):
        for name in ('qbittorrent',*self.ns['STARTUP_WORK_SERVICES']):
            self.assertIn(('inspect',name,False),self.stack.calls)
    def start(self):
        with patch('sys.stdout',new=io.StringIO()):self.ns['start'](self.stack)

    def test_fixed_scope_and_prebulk_failure_only_stops_qbit(self):
        self.assertEqual(self.ns['STARTUP_WORK_SERVICES'],('radarr','sonarr','prowlarr','seerr','seerr-plex','sabnzbd','bindery'))
        self.assertEqual(self.ns['STARTUP_RETAINED_SERVICES'],('gluetun','plex','jellyfin','homepage','uptime-kuma'))
        failure=self.ns['GateError']('prebulk fixture');self.stack.config_failure=failure
        with self.assertRaises(self.ns['GateError']) as caught:self.start()
        self.assertIs(caught.exception,failure);self.assertEqual(self.stopped(),[])
        self.assertEqual(self.stack.calls,[('config',),('stop_qbit',)])

    def test_bulk_timeout_after_effects_cleans_before_original_reraise(self):
        failure=TimeoutError('synthetic applied then timeout');self.stack.bulk_failure=failure
        with self.assertRaises(TimeoutError) as caught:self.start()
        self.assertIs(caught.exception,failure)
        self.assertEqual(self.stopped(),list(self.ns['STARTUP_WORK_SERVICES']));self.assert_work_proofs()
        self.assertNotIn('application',self.events);self.assertNotIn('recover',self.events)
        for name in self.ns['STARTUP_RETAINED_SERVICES']:
            self.assertIn(('containment',(name,)),self.stack.calls)
        last_up=max(i for i,call in enumerate(self.stack.calls) if call[0]=='compose' and call[1][0]=='up')
        self.assertTrue(all(call[0]!='compose' or call[1][0]=='stop' for call in self.stack.calls[last_up+1:]))

    def test_containment_app_policy_and_recovery_failures_all_cleanup(self):
        for stage in ('containment','application','recovery'):
            ns=candidate();stack=FakeStack(ns);ns.update({key:value for key,value in self.ns.items() if key not in ns})
            failure=RuntimeError('synthetic '+stage)
            def reject(*a,**k):raise failure
            if stage=='containment':stack.full_containment_failure=failure
            elif stage=='application':ns['app_policy']=reject
            else:
                def storage(*a,**k):
                    if k.get('recover'):raise failure
                ns['storage_guard']=storage
            with patch('sys.stdout',new=io.StringIO()),self.assertRaises(RuntimeError) as caught:ns['start'](stack)
            self.assertIs(caught.exception,failure)
            actual=[call[1][-1] for call in stack.calls if call[0]=='compose' and call[1][0]=='stop']
            self.assertEqual(actual,list(ns['STARTUP_WORK_SERVICES']))

    def test_qbit_failure_does_not_prevent_other_cleanup_or_proofs(self):
        self.stack.qbit_error=True
        with self.assertRaisesRegex(self.ns['GateError'],'CRITICAL: startup cleanup'):
            self.ns['cleanup_failed_application_start'](self.stack)
        self.assertEqual(self.stopped(),list(self.ns['STARTUP_WORK_SERVICES']));self.assert_work_proofs()

    def test_stop_nonzero_exception_and_unknown_proof_continue_all_services(self):
        self.stack.stop_errors.add('radarr');self.stack.stop_codes['sonarr']=1
        self.stack.no_stop.add('prowlarr');self.stack.states['prowlarr']={'State':{'Running':'false'}}
        self.stack.inspect_errors['sabnzbd']=1
        with self.assertRaisesRegex(self.ns['GateError'],'CRITICAL: startup cleanup') as caught:
            self.ns['cleanup_failed_application_start'](self.stack)
        self.assertEqual(self.stopped(),list(self.ns['STARTUP_WORK_SERVICES']));self.assert_work_proofs()
        self.assertNotIn('synthetic',str(caught.exception));self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)

    def test_cleanup_critical_suppresses_original_startup_exception_context(self):
        marker='private-original-fixture-detail'
        self.stack.bulk_failure=RuntimeError(marker);self.stack.stop_errors.add('radarr')
        with self.assertRaisesRegex(self.ns['GateError'],'CRITICAL: startup cleanup') as caught:self.start()
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertIsNone(caught.exception.__cause__)
        self.assertNotIn(marker,str(caught.exception))
        self.assertNotIn(marker,''.join(traceback.format_exception(caught.exception)))
        self.assertEqual(self.stopped(),list(self.ns['STARTUP_WORK_SERVICES']));self.assert_work_proofs()

    def test_strict_qbit_and_work_proofs_reject_missing_nonboolean_or_running(self):
        for state in ({},{'State':{}},{'State':{'Running':None}},{'State':{'Running':0}},{'State':{'Running':True}}):
            self.stack=FakeStack(self.ns);self.stack.no_stop.add('qbittorrent');self.stack.states['qbittorrent']=state
            with self.assertRaisesRegex(self.ns['GateError'],'CRITICAL'):self.ns['cleanup_failed_application_start'](self.stack)
            self.assertEqual(self.stopped(),list(self.ns['STARTUP_WORK_SERVICES']));self.assert_work_proofs()

    def test_retained_absent_stopped_and_contained_running_are_preserved(self):
        self.stack.states['gluetun']=None;self.stack.states['plex']={'State':{'Running':False}}
        self.ns['cleanup_failed_application_start'](self.stack)
        self.assertEqual(self.stopped(),list(self.ns['STARTUP_WORK_SERVICES']))
        self.assertNotIn(('containment',('gluetun',)),self.stack.calls);self.assertNotIn(('containment',('plex',)),self.stack.calls)
        for name in ('jellyfin','homepage','uptime-kuma'):self.assertIn(('containment',(name,)),self.stack.calls)

    def test_retained_unknown_inspection_or_containment_failure_stops_exact_target(self):
        self.stack.states['plex']={'State':{'Running':None}};self.stack.inspect_errors['homepage']=1;self.stack.containment_errors.add('jellyfin')
        self.ns['cleanup_failed_application_start'](self.stack)
        self.assertEqual(self.stopped(),[*self.ns['STARTUP_WORK_SERVICES'],'plex','jellyfin','homepage'])
        for name in ('plex','jellyfin','homepage'):self.assertIn(('inspect',name,False),self.stack.calls)
        for name in ('gluetun','uptime-kuma'):self.assertIn(('containment',(name,)),self.stack.calls)

    def test_retained_cleanup_failure_cannot_skip_later_retained_checks(self):
        self.stack.containment_errors.update(('gluetun','plex','jellyfin'));self.stack.stop_errors.add('gluetun');self.stack.no_stop.add('plex');self.stack.stop_codes['jellyfin']=1
        with self.assertRaisesRegex(self.ns['GateError'],'CRITICAL'):self.ns['cleanup_failed_application_start'](self.stack)
        self.assertIn('gluetun',self.stopped());self.assertIn('plex',self.stopped());self.assertIn('jellyfin',self.stopped())
        for name in ('homepage','uptime-kuma'):self.assertIn(('containment',(name,)),self.stack.calls)
        for name in ('gluetun','plex','jellyfin'):self.assertIn(('inspect',name,False),self.stack.calls)

    def test_success_keeps_gate_order_and_never_runs_cleanup(self):
        self.start()
        self.assertEqual(self.events,['storage','privacy','application','recover'])
        self.assertEqual(self.stopped(),[])
        self.assertEqual([call for call in self.stack.calls if call[0]=='stop_qbit'],[('stop_qbit',)])
        self.assertNotIn(('inspect','qbittorrent',False),self.stack.calls)


if __name__=='__main__':
    if os.geteuid()==0:raise SystemExit('Run deferred synthetic checks as ordinary user, never sudo.')
    unittest.main()
