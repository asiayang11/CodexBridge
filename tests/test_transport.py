"""Exercise the real stdio framing against a fake child process, without calling a model."""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import transport

FAKE = r'''
import json, os, sys, time
mode, cwd, other, bound, chosen, effort = sys.argv[1:]
chat = mode.startswith('chat-')
def get():
    return json.loads(input())
def emit(**msg):
    print(json.dumps(msg), flush=True)
def notify(method, **params):
    emit(method=method, params=params)
req = get()
assert req['method'] == 'initialize'
if chat:
    assert req['params']['capabilities']['experimentalApi']
emit(id=req['id'], result={'userAgent':'mock'})
assert get()['method'] == 'initialized'
if mode == 'probe':
    assert not sys.stdin.read()
    sys.exit()
req = get()
selected = None
if req['method']=='model/list':
    emit(id=req['id'],result=dict(data=[dict(model='hidden',hidden=True)],nextCursor='next'))
    req=get()
    assert req['params']['cursor']=='next'
    def model(name, levels):
        return dict(model=name, defaultReasoningEffort=levels[0], isDefault=name=='default',
                    supportedReasoningEfforts=[dict(reasoningEffort=x) for x in levels])
    emit(id=req['id'],result=dict(data=[model('chosen',['medium','ultra']), model('default',['low','high'])]))
    req=get()
    assert req['method']=='config/read' and req['params']==dict(includeLayers=False)
    emit(id=req['id'],result=dict(config=dict(model='default',model_reasoning_effort='high')))
    if mode=='catalog':
        assert not sys.stdin.read()
        sys.exit()
    selected=chosen or 'default'
    effort=effort or ('medium' if selected=='chosen' else 'high')
    req=get()
writing = mode in ('write', 'extra-root', 'open-tmp')
if not writing:
    assert req['method'] == 'config/read' and req['params']==dict(cwd=cwd,includeLayers=False)
    emit(id=req['id'],result={"config":{"mcp_servers":{"sample":{"command":"private"}}}})
    req = get()
    args = req['params']
    assert 'private' not in str(args)
    assert args['config']['mcp_servers']=={"sample":{"enabled":False}}
    assert args['config']['web_search']=='disabled'
    assert args['config']['apps']['_default']['enabled'] is False
    if not chat:
        assert 'shell_tool' not in args['config']['features'] and args['config']['features']['apps'] is False
if chat:
    assert args['runtimeWorkspaceRoots']==[]
    for name in ['shell_tool','unified_exec','apps','plugins','browser_use','computer_use','multi_agent']:
        assert args['config']['features'][name] is False
    if mode!='chat-resume':
        assert args['environments']==[] and args['selectedCapabilityRoots']==[]
if mode == 'exit':
    sys.exit()
if mode == 'timeout':
    time.sleep(30)
if mode == 'error':
    emit(id=req['id'], error={'code':-1,'message':'secret'})
    sys.exit()
p = req['params']
assert p.get('model') == selected
assert 'projectId' not in p and p['approvalPolicy'] == 'never'
if mode in ['resume', 'wrong-id', 'wrong-dir', 'busy','chat-resume']:
    assert req['method'] == 'thread/resume' and p['threadId'] == 'thread' and 'cwd' not in p
else:
    assert req['method'] == 'thread/start' and p['cwd'] == cwd
assert p['sandbox'] == ('workspace-write' if writing else 'read-only')
thread = dict(id='wrong' if mode == 'wrong-id' else 'thread',
              cwd=other if mode == 'wrong-dir' else cwd,
              status={'type':'active' if mode == 'busy' else 'idle'})
sandbox = dict(type='workspaceWrite' if writing else 'readOnly', networkAccess=mode in ('network','chat-network'))
if writing:
    assert p['config']['sandbox_workspace_write']['writable_roots']==[cwd,other]
    sandbox.update(writableRoots=[cwd,other],excludeSlashTmp=mode != 'open-tmp',excludeTmpdirEnvVar=True)
    if mode == 'extra-root':
        sandbox['writableRoots'].append('/')
emit(id=req['id'], result=dict(thread=thread, model=selected, reasoningEffort='stale', cwd=cwd, approvalPolicy='never',sandbox=sandbox,
                              runtimeWorkspaceRoots=[cwd] if mode=='chat-root' else []))
req = get()
if not writing:
    assert req['method']=='mcpServerStatus/list' and req['params']=={'threadId':'thread'}
    emit(id=req['id'],result=dict(data=[dict(runtimeStatus='disabled',tools={})],nextCursor='more'))
    req=get()
    assert req['method']=='mcpServerStatus/list' and req['params']==dict(threadId='thread',cursor='more')
    servers = [dict(runtimeStatus='starting',tools={})] if mode in ('chat-mcp','plan-mcp') else []
    emit(id=req['id'],result=dict(data=servers,nextCursor=None))
    req=get()
if chat:
    assert req['params']['outputSchema']=={'type':'object','properties':{'reply':{'type':'string'}}}
    assert req['params']['environments']==[] and req['params']['runtimeWorkspaceRoots']==[]
assert open(bound).read() == 'thread'
assert req['method'] == 'turn/start'
p = req['params']
assert p['threadId'] == 'thread' and p['sandboxPolicy']==sandbox and p['approvalPolicy']=='never'
assert p.get('model') == selected
assert p.get('effort') == (effort or None)
if selected:
    notify('model/rerouted',threadId='thread',turnId='other',toModel='ignore')
    notify('model/rerouted',threadId='thread',turnId='turn',toModel='fallback')
assert p['input']==[dict(type='text',text='检查范围')]
if mode in ('approval','chat-approval'):
    emit(id=req['id'],method='item/commandExecution/requestApproval',params={})
    assert get()['result']['decision'] == 'cancel'
    sys.exit()
def message(text):
    return dict(type='agentMessage',text=text)
if mode=='chat-tool':
    notify('item/started',threadId='thread',turnId='turn',item=dict(type='mcpToolCall'))
if mode=='chat-late-tool':
    emit(id=req['id'],result={'turn':{'id':'turn','status':'inProgress'}})
    notify('turn/completed',threadId='thread',turn=dict(id='turn',status='completed',
           items=[dict(type='commandExecution'),message('ignored')]))
    sys.exit()
blocked = dict(eventName='userPromptSubmit',status='blocked',statusMessage='private detail')
if mode in ('hook-before', 'hook-after', 'empty'):
    if mode=='hook-before':
        notify('hook/completed',threadId='thread',turnId='turn',run=blocked)
    emit(id=req['id'],result={'turn':{'id':'turn','status':'inProgress'}})
    if mode=='hook-after':
        notify('hook/completed',threadId='thread',turnId=None,run=blocked)
    notify('turn/completed',threadId='thread',turn=dict(id='turn',status='completed',items=[]))
    sys.exit()
notify('hook/completed',threadId='other',turnId='turn',run=blocked)
notify('hook/completed',threadId='thread',turnId='other',run=blocked)
notify('hook/completed',threadId='thread',turnId='turn',run=dict(blocked,eventName='preToolUse'))
notify('hook/completed',threadId='thread',turnId='turn',run=dict(blocked,status='completed'))
notify('item/completed',threadId='thread',turnId='turn',item=message('first'))
notify('turn/completed',threadId='other',turn={'id':'turn','status':'failed'})
emit(id=req['id'],result={'turn':{'id':'turn','status':'inProgress'}})
if mode != 'early':
    notify('item/completed',threadId='thread',turnId='turn',item=message('last'))
notify('item/completed',threadId='other',turnId='turn',item=message('wrong thread'))
notify('item/completed',threadId='thread',turnId='other',item=message('wrong turn'))
notify('turn/completed',threadId='thread',turn={'id':'other','status':'failed'})
notify('turn/completed',threadId='thread',
       turn=dict(id='turn',status='failed' if mode=='failed' else 'completed',items=[]))
'''


class TransportTests(unittest.TestCase):
    def run_case(self, mode, **kwargs):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as other:
            bound = os.path.join(cwd, "bound")

            def on_bound(value):
                with open(bound, "w") as f:
                    f.write(value)

            cmd = (sys.executable, "-c", FAKE, mode, cwd, other, bound,
                   kwargs.get("model", ""), kwargs.get("effort", ""))
            with patch.object(transport, "_COMMAND", cmd):
                if mode == "probe":
                    return transport.probe()
                if mode == "catalog":
                    return transport.list_models()
                if mode.startswith("chat-"):
                    return transport.converse(cwd=cwd, prompt="检查范围", timeout=5, on_bound=on_bound,
                        thread_id="thread" if mode=="chat-resume" else "",
                        schema={"type":"object","properties":{"reply":{"type":"string"}}}, **kwargs)
                resume = mode in ("resume", "wrong-id", "wrong-dir", "busy")
                return transport.execute(cwd=cwd, roots=[cwd, other], prompt="检查范围",
                                         thread_id="thread" if resume else "",
                                         write=mode in ("write", "extra-root", "open-tmp"), on_bound=on_bound,
                                         timeout=0.25 if mode == "timeout" else 5, **kwargs)

    def test_stage_model_start_resume_default_and_reroute(self):
        for mode, choice in (("write", "chosen"), ("resume", "chosen"), ("resume", "")):
            with self.subTest(mode=mode, choice=choice):
                models = []
                self.assertEqual(self.run_case(mode, model=choice, on_model=models.append), "last")
                self.assertEqual(models, [choice or "default", "fallback"])
        with self.assertRaisesRegex(RuntimeError, "不可用"):
            self.run_case("new", model="hidden")

    def test_reasoning_catalog_and_model_specific_defaults(self):
        catalog = self.run_case("catalog")
        self.assertEqual((catalog["default"], catalog["defaultEffort"]), ("default", "high"))
        self.assertEqual([row["id"] for row in catalog["options"]], ["chosen", "default"])
        self.assertEqual(catalog["options"][0]["efforts"], ["medium", "ultra"])
        self.assertEqual(catalog["options"][1]["defaultEffort"], "low")

    def test_effort_selection_and_resume(self):
        for mode, model, effort, expected in (
                ("write", "chosen", "ultra", "ultra"), ("chat-resume", "", "low", "low"),
                ("resume", "chosen", "", "medium"), ("resume", "", "", "high")):
            with self.subTest(mode=mode, model=model):
                efforts = []
                self.assertEqual(self.run_case(mode, model=model, effort=effort, on_effort=efforts.append), "last")
                self.assertEqual(efforts, [expected])

    def test_unsupported_effort_stops_before_turn(self):
        efforts = []
        with self.assertRaisesRegex(RuntimeError, "不支持所选推理强度"):
            self.run_case("write", model="chosen", effort="high", on_effort=efforts.append)
        self.assertEqual(efforts, [])

    def test_probe(self):
        self.assertEqual(self.run_case("probe"), "mock")

    def test_text_only_start_resume(self):
        for mode in ("chat-new", "chat-resume"):
            with self.subTest(mode=mode):
                self.assertEqual(self.run_case(mode), "last")

    def test_text_only_rejects_tools_and_excess_permissions(self):
        for mode, message in {"chat-mcp": "MCP", "chat-tool": "非文本", "chat-late-tool": "非文本",
                              "chat-approval": "拒绝", "chat-root": "工作区", "chat-network": "权限超出"}.items():
            with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, message):
                self.run_case(mode)

    def test_scopes_and_event_order(self):
        for mode in ["new", "resume", "write", "early"]:
            with self.subTest(mode=mode):
                self.assertEqual(self.run_case(mode), "first" if mode == "early" else "last")

    def test_blocked_submission_distinct_from_empty_answer(self):
        for mode in ("hook-before", "hook-after"):
            with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, "UserPromptSubmit") as ctx:
                self.run_case(mode)
            self.assertNotIn("private detail", str(ctx.exception))
        with self.assertRaisesRegex(RuntimeError, "未返回有效消息"):
            self.run_case("empty")

    def test_fail_closed(self):
        for mode, reason in {"wrong-id": "ID", "wrong-dir": "目录", "busy": "空闲",
                             "network": "权限超出", "plan-mcp": "MCP", "extra-root": "权限超出", "open-tmp": "权限超出",
                             "error": r"失败（-1）$", "exit": "关闭",
                             "approval": "拒绝", "failed": "failed", "timeout": "超时"}.items():
            with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, reason):
                self.run_case(mode)

    def test_bad_roots(self):
        with self.assertRaisesRegex(RuntimeError, "绝对路径"):
            transport.execute(cwd=".", roots=["."], prompt="x", thread_id="", write=True,
                              on_bound=lambda _: None)


if __name__ == "__main__":
    unittest.main()
