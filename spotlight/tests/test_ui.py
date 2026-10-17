import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('lumen_ui',Path(__file__).resolve().parents[1]/'ui/lumen.py')
ui=importlib.util.module_from_spec(spec);spec.loader.exec_module(ui)

class Process:
    def __init__(self, args): self.keyword='--keyword' in args
    def communicate_utf8_async(self, _a, _b, callback): self.callback=callback
    def communicate_utf8_finish(self, _result): return True,json.dumps({'mode':'keyword' if self.keyword else 'hybrid'}),''
    def get_successful(self): return True

class Text:
    def get_text(self): return 'test'
    def set_text(self,_): pass

class CallbackTests(unittest.TestCase):
    def test_semantic_priority_and_generation(self):
        app=ui.Launcher();app.entry=Text();app.engine=Text();app.notice=Text();app.generation=1
        seen=[];app.render=seen.append
        processes=[]
        def new(args,_flags):
            p=Process(args);processes.append(p);return p
        with patch.object(ui.Gio.Subprocess,'new',side_effect=new):
            app.query(1,True);app.query(1,False)
        processes[1].callback(processes[1],None)
        processes[0].callback(processes[0],None)
        self.assertEqual(seen,[{'mode':'hybrid'}])
        app.generation=2
        processes[1].callback(processes[1],None)
        self.assertEqual(len(seen),1)

if __name__=='__main__': unittest.main()
