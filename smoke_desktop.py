"""Opt-in macOS UI test. Uses real host + temporary profiles, Git repositories and stub replies."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
from threading import Event
import time
import uuid

from desktop import Launcher
from desktop_api import Dashboard
from learning.status import LearningError, TurnStatus


def fixtures(base):
    files = {"web-console": ("search.js", "export const labels = result => result.items.map(item => item.name)"),
             "service": ("search.py", "def search(): return {'items': None}"),
             "docs": ("README.md", "# 发布说明")}
    result = []
    for i, name in enumerate(["web-console", "service", "storage", "integration-tests", "docs", "platform"]):
        root = base / name
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        if name in files:
            filename, source = files[name]
            (root / filename).write_text(source + "\n")
            subprocess.run(["git", "-C", str(root), "add", "--", filename], check=True)
        subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=local@example.org",
                        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                        "commit", "-qm", "fixture", "--allow-empty"], check=True)
        paths = [str(root)]
        if i == 1:
            paths.append(result[0]["roots"][0])
        result.append(dict(id=str(i), name=name, roots=paths))
    return result


def worker(**args):
    args["on_effort"](args["effort"] or "low")
    args["on_model"](args["model"] or "fast")
    args["on_bound"](args["thread_id"] or str(uuid.uuid4()))
    return json.dumps(dict(status="passed" if args["write"] else "planned",
                           summary=("补充了空集合分支和重试用例，保留原有筛选条件。" if args["write"] else
                                    "核对了搜索接口，空结果返回空数组。\n1. 保留已选标签和关键词。\n2. 加载失败时显示重试入口。"),
                           tests="npm test · 3 项通过" if args["write"] else "计划验证空数组、请求超时和清空筛选。", risk=""))


def conversation(**args):
    args["on_effort"](args["effort"] or "low")
    args["on_model"](args["model"] or "fast")
    args["on_bound"](args["thread_id"] or str(uuid.uuid4()))
    snapshot = json.loads(args["prompt"].splitlines()[-1])
    data = dict(action="chat", reply="两项规划已返回，请检查契约和空值场景。", note="", fid="", targets=[],
                title="", description="", criteria="", tasks=[])
    if snapshot["mode"] == "refine" and "重新打开" in snapshot["text"]:
        assert not args["thread_id"] and not snapshot["draft"]["tasks"]
        assert {r["target"] for r in snapshot["routes"]} == {"@web-console","@storage"}
        data.update(action="draft", reply="按当前项目重新分析，建议先核对存储查询。",
                    title=snapshot["draft"]["title"], description="核对筛选查询。",
                    criteria="查询结果与筛选条件一致",
                    tasks=[dict(target="@storage", scope="核对查询", after=[])])
    elif snapshot["mode"] == "refine":
        data.update(action="draft", reply="已补充验收场景和项目职责。", title="优化筛选状态",
                    description="空列表保留原有筛选，并提供重试入口。", criteria="加载失败可重试",
                    tasks=[dict(target="@web-console", scope="实现重试入口", after=[])])
    elif snapshot["mode"] == "chat":
        if "实施" in snapshot["text"]:
            data.update(action="run", reply="请核对写入计划。", fid="F2", targets=["@web-console"])
        else:
            data.update(action="draft", reply="建议两个项目先并行核对接口和用户界面。",
                        title="筛选结果导出", description="允许导出当前筛选集合。", criteria="保留现有过滤条件",
                        tasks=[dict(target="@web-console", scope="核对导出交互", after=[]),
                               dict(target="@service", scope="核对筛选接口", after=[])])
    return json.dumps(data, ensure_ascii=False)


SERVICE_NOTE = "搜索结果由服务端组装，页面负责展示。"
REVISED_NOTE = SERVICE_NOTE + "请核对 items 字段的空值语义。"
REVISED_ROLE = "提供搜索接口并组装 items 字段，当前无结果时返回空值。"


def planner(stage, payload, *, cwd, model, effort):
    web, api = "@web-console", "@service"
    profiles = {web: ("展示搜索结果", "search.js:1"), api: ("提供搜索接口", "search.py:1"),
                "@docs": ("维护发布说明", "README.md:1")}
    target = payload.get("target")
    if stage == "profile":
        role, path = profiles[target]
        if payload.get("manualNote"):
            assert target == api and Path(cwd).name == "service"
            assert payload["manualNote"] == REVISED_NOTE
            assert payload["previous"]["role"] == role
            role = REVISED_ROLE
        return dict(role=role, interfaces=["GET /search"] if target != "@docs" else [], evidence=[path])
    if stage == "select":
        return dict(candidates=[dict(target=k, reason=profiles[k][0]) for k in (api, web)], questions=[])
    if stage == "investigate":
        scope, path = profiles[target]
        return dict(role="modify", scope=scope, evidence=[path], interfaces=["GET /search"],
                    plan="空结果采用统一的响应格式。" if target == api else "空列表展示无匹配结果。",
                    related=[web if target == api else api], tests=["无匹配结果"], questions=[])
    if stage == "merge":
        fixed = "空数组" in payload["requirement"]["note"]
        contract = dict(name="GET /search", provider=api, consumers=[web],
                        fields=[dict(name="items", type="Item[]" if fixed else "Item[] | null", meaning="匹配项")],
                        behavior="无结果时返回空数组" if fixed else "无结果时仍返回 null",
                        compatibility="保留旧字段名", example='{"items":[]}' if fixed else '{"items":null}',
                        acceptance="搜索无匹配项时，页面正确显示空状态。")
        return dict(tasks=[dict(target=api, scope=profiles[api][0], after=[]),
                           dict(target=web, scope=profiles[web][0], after=[api])],
                    contracts=[contract], questions=[])
    assert stage == "check"
    reject = target == web and "null" in payload["contracts"][0]["fields"][0]["type"]
    return dict(agreed=not reject, reason="页面会调用 items.map，无法处理 null。" if reject else "可兼容该契约。",
                evidence=[profiles[target][1]], questions=["空列表能否统一返回空数组？"] if reject else [])


def wait(fn):
    for _ in range(85):
        value = fn()
        if value:
            return value
        time.sleep(.18)
    raise AssertionError("Timed out waiting for UI")


def exercise(app, activity_seen, retry_seen):
    app.source = app.source.replace("const root = surface.attachShadow", "const root = globalThis.__test = surface.attachShadow")
    app.source = app.source.replace("board=createBoard", "globalThis.__panels=taskPanels;board=createBoard")
    wait(lambda: "ready" in app.tick())
    pipe = app.pipe
    for sid, cid in list(app.contexts.items()):
        if app.evaluate(sid,cid,'globalThis.bridgeStatus()') == 'ready':
            break
    def js(expression):
        return app.evaluate(sid, cid, expression)

    # A native editor may claim printable keys in capture phase, before Shadow DOM bubbling.
    js("""globalThis.leakedKeys=0;
        window.addEventListener('keydown', e=>{
            if(document.querySelector('#codexbridge-view')?.getClientRects().length && e.key==='k') {
                globalThis.leakedKeys++;
                e.preventDefault();
            }
        },true)""")

    def key(name,code,vk,text="",modifiers=0):
        for event in ("keyDown","keyUp"):
            pipe.call("Input.dispatchKeyEvent",dict(type=event,key=name,code=code,
                windowsVirtualKeyCode=vk,modifiers=modifiers,text=text if event=="keyDown" else ""),sid)

    def locate(query):
        return 'globalThis.__test.querySelector(' + json.dumps(query) + ')'

    def choose(query, value):
        js("(()=>{const e="+locate(query)+";e.value="+json.dumps(value)+";"
           "e.dispatchEvent(new Event('change',{bubbles:true}));})()")
        assert js(locate(query)+'.value')==value,query

    def click(query, text=None):
        source = locate(query) if query.startswith(("#", ".", "[")) else locate('[data-act="'+query+'"]')
        if query == "#codexbridge-spaces":
            source = 'document.getElementById("codexbridge-spaces")'
        pos = wait(lambda: js("""(()=>{const e="""+source+""";if(!e||e.disabled)return null;
            e.scrollIntoView({block:'nearest'});const r=e.getBoundingClientRect();
            const offset=e.ownerDocument===document?{x:0,y:0}:document.getElementById('codexbridge-view').getBoundingClientRect();
            return r.width>0?[offset.x+r.x+r.width/2,offset.y+r.y+r.height/2]:null})()"""))
        if query=='#codexbridge-spaces':
            wait(lambda:js("""(()=>{const b=document.getElementById("codexbridge-spaces");if(!b)return false;
                const r=b.getBoundingClientRect();return r.width && b.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))})()"""))
            pos=js("""(()=>{const r=document.getElementById('codexbridge-spaces').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})()""")
            if os.getenv("BRIDGE_TEST_SHOTS"):
                import base64
                bounds=js("""(()=>{const r=document.getElementById('codexbridge-spaces').getBoundingClientRect();return {x:r.left,y:r.top,width:r.width,height:r.height,scale:1}})()""")
                shot=pipe.call("Page.captureScreenshot",dict(format="png",clip=bounds),sid)
                (Path(os.environ["BRIDGE_TEST_SHOTS"])/"entry.png").write_bytes(base64.b64decode(shot["data"]))
        for event in ("mousePressed", "mouseReleased"):
            pipe.call("Input.dispatchMouseEvent",dict(type=event,x=pos[0],y=pos[1],button="left",clickCount=1),sid)
        if query=='#codexbridge-spaces':
            wait(lambda:js('!!__test.querySelector("main")'))
        if text:
            before=js(source+'.value')
            key("k","KeyK",75,"k")
            assert js('globalThis.leakedKeys')==0, f"{query}: host intercepted keydown"
            assert js(source+'.value.length')==len(before)+1, f"{query}: keyboard focus lost"
            key("Backspace","Backspace",8)
            assert js(source+'.value')==before
            pipe.call("Input.imeSetComposition",dict(text=text,selectionStart=len(text),selectionEnd=len(text)),sid)
            pipe.call("Input.insertText",dict(text=text),sid)
            assert text in js(source+'.value'), f"{query}: IME commit failed"
        wait(lambda:js('!__test.querySelector(\'.app[aria-busy=true]\')'))
        time.sleep(.08)
        print(query, flush=True)

    def shot(name):
        if not os.getenv("BRIDGE_TEST_SHOTS"):
            return
        # Only the test board itself. No native desktop chats in captures.
        box = js("""(()=>{const b=document.querySelector('#codexbridge-view');if(!b||!b.contains(document.elementFromPoint(innerWidth-60,innerHeight-60)))return null;
             const r=b.getBoundingClientRect();return {x:Math.ceil(r.x),y:r.y,width:Math.floor(r.width),height:r.height,scale:0.5}})()""")
        if box:
            import base64
            shot = pipe.call("Page.captureScreenshot",dict(format="png",clip=box),sid)
            (Path(os.environ['BRIDGE_TEST_SHOTS'])/(name+'.png')).write_bytes(base64.b64decode(shot['data']))

    try:
        time.sleep(.85)
        click('#codexbridge-spaces')
        wait(lambda:js(locate('[data-project]')+'!=null'))
        def learn(action):
            click('[data-learn=' + action + ']')

        def present(selector):
            wait(lambda: js(locate(selector) + '!=null'))

        def pane_width(side='.learn-aside'):
            return js(locate(side)+'.getBoundingClientRect().width')

        def drag_splitter(delta):
            left, right = pane_width(), pane_width('.learn-reading')
            x, y = js("""(()=>{
                const bar=__test.querySelector('.learn-splitter'), r=bar.getBoundingClientRect();
                const frame=bar.ownerDocument===document?{x:0,y:0}:document.getElementById('codexbridge-view').getBoundingClientRect();
                return [frame.x+r.x+r.width/2,frame.y+r.y+r.height/2];
            })()""")
            for event, offset in [('mousePressed',0), ('mouseMoved',delta/2),
                                  ('mouseMoved',delta), ('mouseReleased',delta)]:
                pipe.call('Input.dispatchMouseEvent',dict(type=event, x=x+offset, y=y, button='left',
                          buttons=0 if event=='mouseReleased' else 1, clickCount=1),sid)
            wait(lambda: abs(pane_width()-left-delta) <= 2)
            assert abs(pane_width('.learn-reading')-right+delta) <= 2
            return pane_width()

        def node_title(expected):
            for selector in ('.learn-bar strong', '#learn-graph [aria-current=true] strong',
                             '.learn-tree [aria-current=true] .learn-node-title'):
                label = js(locate(selector)+'.textContent')
                assert expected in label, (selector, expected, label)

        def rename_node(title, cancel=False):
            learn('rename-node')
            present('#learn-node-title')
            js(locate('#learn-node-title')+'.select()')
            pipe.call('Input.insertText',dict(text=title),sid)
            assert js(locate('#learn-node-title')+'.value') == title
            if cancel:
                key("Escape","Escape",27)
            else:
                key("Enter","Enter",13)
            wait(lambda: js(locate('#learn-node-title') + '==null'))

        def wheel_over_answer(selector):
            # Start each gesture over the nested scroller, away from either end of the answer.
            target = locate(selector)
            assert js(target+'.scrollWidth > '+target+'.clientWidth'), selector
            for dx,dy in [(0,90),(0,-90),(90,0)]:
                js(target+".scrollIntoView({block:'center',inline:'nearest'})")
                time.sleep(.2)
                x,y,top,left = js("""(()=>{
                    const box="""+target+""", r=box.getBoundingClientRect();
                    const frame=box.ownerDocument===document?{x:0,y:0}:document.getElementById('codexbridge-view').getBoundingClientRect();
                    return [frame.x+r.x+r.width/2,frame.y+r.y+r.height/2,
                            __test.querySelector('#learn-scroll').scrollTop,box.scrollLeft];
                })()""")
                pipe.call('Input.dispatchMouseEvent',dict(type='mouseWheel',x=x,y=y,deltaX=dx,deltaY=dy),sid)
                if dy:
                    wait(lambda: (js(locate('#learn-scroll')+'.scrollTop')-top)*dy > 0)
                else:
                    wait(lambda: js(target+'.scrollLeft') > left)

        assert js('document.getElementById("codexbridge-spaces").title') == '工作空间'
        click('learn')
        learn('example')
        present('.learn-answer')
        assert js('__test.querySelectorAll(".learn-tree button").length') == 10
        assert js('__test.querySelectorAll("#learn-log article").length') == 4
        assert js('__test.querySelectorAll("#learn-graph [data-learn=node]").length') == 10
        assert js('__test.querySelectorAll("#learn-graph .lg-edge").length') == 9
        shot('onlineps')
        default_map_width = pane_width()
        map_width = drag_splitter(-60)
        learn('list')
        list_width = drag_splitter(60)
        learn('map')
        wait(lambda: abs(pane_width()-map_width) <= 2)
        shot('resized-map')
        learn('expand-map')
        click('[data-graph=fit]')
        time.sleep(.25)
        shot('expanded')
        click('#learn-graph .lg-card:nth-child(2) [data-learn=node]')
        assert "FID" in js(locate('.learn-bar strong') + '.textContent')
        assert js(locate('#learn-graph [aria-current=true]') + '.textContent.includes("FID")')
        learn('parent')
        learn('list')
        assert js(locate('.learn-tree') + '.clientWidth>0')
        wait(lambda: abs(pane_width()-list_width) <= 2)
        learn('map')
        wait(lambda: abs(pane_width()-map_width) <= 2)
        click('.learn-splitter')
        key("ArrowRight","ArrowRight",39)
        wait(lambda: pane_width() > map_width)
        key("Enter","Enter",13)
        wait(lambda: abs(pane_width()-default_map_width) <= 2)
        print('PASS · dragged map and list dividers / independent widths / keyboard resize and reset',flush=True)
        click('[data-graph=focus]')
        time.sleep(.25)
        click('#learn-graph [data-learn=graph-fork]')
        present('#learn-main .learn-quote')
        assert js('__test.querySelectorAll("#learn-context").length') == 1
        learn('cancel-fork')
        assert not js(locate('.learn-quote') + '!=null')
        learn('questions')
        learn('locate')
        assert "FID" in js(locate('.learn-bar strong') + '.textContent')
        learn('summary')
        present('.learn-entry:last-child .learn-answer')
        assert "2 个子分支" in js(locate('.learn-scope') + '.textContent')
        click('#learn-question','/总结 用一句话说清楚')
        assert "总结当前会话" in js(locate('#learn-mode')+'.textContent')
        learn('send')
        present('.learn-entry:last-child .learn-answer')
        assert js('__test.querySelectorAll(".learn-scope").length') == 2
        learn('parent')
        # Select a span inside the answer as a reader would. The trusted click on
        # the selected paragraph invokes the same mouseup handler as text selection.
        js("""(()=>{const p=__test.querySelector('.learn-answer p');
            p.addEventListener('mouseup',()=>{const r=document.createRange();
            r.selectNodeContents(p);const sel=p.ownerDocument.getSelection();
            sel.removeAllRanges();sel.addRange(r);},{once:true})})()""")
        click('.learn-answer p')
        present('#learn-selection [data-learn=fork]')
        click('#learn-selection [data-learn=fork]')
        assert 'OnlinePS' in js(locate('.learn-quote')+'.textContent')
        learn('cancel-fork')
        def check_main_draft():
            value = js(locate('#learn-question') + '.value')
            assert value == '先留在主线的草稿', repr(value)

        click('#learn-question','先留在主线的草稿')
        check_main_draft()
        learn('fork')
        click('#learn-question','这个例子中的视频 ID 代表什么？')
        js(locate('#learn-scroll') + '.scrollTop=92')
        saved = js(locate('#learn-scroll') + '.scrollTop')
        assert saved > 0
        learn('send')
        present('.learn-answer')
        node_title('视频特征标识')
        assert js(locate('#learn-target')+'.value') == 'stay'
        click('[data-tool=model]')
        click('[data-model="gpt-6-luna"]')
        click('[data-tool=effort]')
        click('[data-effort=low]')
        click('[data-tool=skills]')
        present('.tool-items [data-skill]')
        shot('skills')
        click('[data-skill]')
        click('[data-remove-skill]')
        click('#learn-question','再举一个例子')
        key("$","Digit4",52,"$")
        present('.tool-items [data-skill]')
        key("Enter","Enter",13)
        present('[data-remove-skill]')
        assert js(locate('#learn-question')+'.value') == '再举一个例子'
        choose('#learn-target','branch')
        shot('composer')
        key("Enter","Enter",13)
        wait(lambda:js('__test.querySelectorAll("#learn-graph [data-learn=node]").length===12'))
        present('.learn-answer')
        shot('deep-branch')
        assert js('__test.querySelectorAll("#learn-graph [data-learn=node]").length') == 12
        assert js(locate('.learn-entry-tools')+'.textContent.includes("$explain")')
        assert js(locate('#learn-target')+'.value') == 'stay'
        click('#learn-question','在这里继续')
        key("Enter","Enter",13)
        wait(lambda:js('__test.querySelectorAll("#learn-log article").length===2'))
        present('.learn-entry:last-child .learn-answer')
        assert js('__test.querySelectorAll("#learn-log article").length') == 2
        assert js('__test.querySelectorAll("#learn-graph [data-learn=node]").length') == 12
        learn('parent')
        assert js(locate('#learn-target')+'.value') == 'stay'
        learn('parent')
        assert abs(js(locate('#learn-scroll') + '.scrollTop')-saved) <= 1
        check_main_draft()
        assert js('__test.querySelectorAll("#learn-log article").length') == 4
        click('collaborate')
        click('learn')
        present('#learn-question')
        check_main_draft()
        click('home')
        learn('new')
        click('#learn-name','全新空项目测试')
        click('#learn-first','1. 项目里有什么？\n2. 怎么表示特征向量？\n3. 用表格举个例子。')
        click('#first-tools [data-tool=model]')
        click('[data-model="gpt-6-luna"]')
        learn('project')
        choose('#learn-project',js(locate('#learn-project')+'.options[__test.querySelector("#learn-project").options.length-1].value'))
        learn('create')
        present('.learn-answer')
        assert "空项目" in js(locate('.learn-answer') + '.textContent')
        assert not js(locate('.learn-answer img') + '!=null')
        node_title('项目内容概览')
        assert js(locate('#learn-target')+'.value') == 'stay'
        colors = js("""(()=>{
            const user=__test.querySelector('.learn-user'), answer=__test.querySelector('.learn-answer');
            const box=user.getBoundingClientRect(), entry=user.closest('.learn-entry').getBoundingClientRect();
            const bg=e=>e.ownerDocument.defaultView.getComputedStyle(e).backgroundColor;
            return [bg(user),bg(answer),entry.right-box.right,box.left-entry.left,
                    Array.from(user.querySelectorAll('ol li'),li=>li.value)];
        })()""")
        assert colors[:2] == ['rgb(231, 243, 255)', 'rgba(0, 0, 0, 0)'], colors
        assert abs(colors[2]) <= 2 and colors[3] > 10 and colors[4] == [1,2,3], colors
        shot('learning-bubble')
        for selector in ('.learn-answer pre', '.learn-table'):
            wheel_over_answer(selector)
        shot('learning-wide')
        print('PASS · aligned question bubble / transparent answer / wheel up, down and sideways on code and table',flush=True)
        click('#learn-question','演示两次审批')
        rename_node('临时名称', cancel=True)
        node_title('项目内容概览')
        rename_node('项目目录检查')
        node_title('项目目录检查')
        assert js(locate('[data-learn=delete-node]')+'==null')
        assert js(locate('.learn-name h2')+'.textContent') == '全新空项目测试'
        assert js(locate('#learn-question')+'.value') == '演示两次审批'
        print('PASS · default continuation / explicit child / generated title / rename / cancel',flush=True)

        # A pending request belongs to its branch, even when reading another node.
        choose('#learn-target','branch')
        learn('send')
        present('.learn-pending')
        click('#learn-question','等审批时保留这份草稿')
        assert pane_width('[data-learn=stop]') > 0
        # Enter on a draft must never activate the stop button.
        key("Enter","Enter",13)
        assert js(locate('.learn-pending')+'!=null')
        learn('parent')
        node_title('项目目录检查')
        present('#learn-approvals [data-learn=node]')
        assert not js(locate('#learn-approvals [data-response]') + '!=null')
        click('#learn-approvals [data-learn=node]')
        accept = '#learn-approvals [data-response="1"]'
        present(accept)
        assert js(locate(accept) + '.textContent') == '允许一次'
        for selector in ('#learn-graph', '#learn-mode', '.learn-pending'):
            assert '等待确认' in js(locate(selector) + '.textContent')
        detail = js(locate('#learn-approvals') + '.textContent')
        assert 'onlineps-empty' in detail and 'echo "<img src=x>"' in detail
        assert not js(locate('#learn-approvals img') + '!=null')
        rename_node('我的审批笔记')
        node_title('我的审批笔记')
        assert js(locate('#learn-question') + '.value') == '等审批时保留这份草稿'
        shot('learning-command')
        click(accept)
        wait(lambda: js(locate('#learn-approvals') + '.textContent.includes("模拟额外联网请求")'))
        decline = '#learn-approvals [data-response="2"]'
        assert js(locate(decline) + '.textContent') == '拒绝'
        shot('learning-permissions')
        click(decline)
        present('.learn-answer')
        assert '已收到两次选择' in js(locate('.learn-answer') + '.textContent')
        node_title('我的审批笔记')
        assert not js(locate('.learn-request') + '!=null')
        assert '等待确认' not in js(locate('#learn-graph') + '.textContent')
        assert js(locate('#learn-question') + '.value') == '等审批时保留这份草稿'
        assert not js(locate('[data-learn=send]') + '.disabled')
        print('PASS · simulated approvals / branch routing / allow once / deny network / retained draft',flush=True)

        # Stop a second request without pressing any of its approval buttons.
        learn('send')
        present(accept)
        click('#learn-question','停止后继续提问')
        shot('learning-stop')
        learn('stop')
        present('.learn-entry:last-child .learn-stopped')
        assert js(locate('.learn-request')+'==null')
        assert js(locate('#learn-question')+'.value') == '停止后继续提问'
        assert js('__test.querySelectorAll(".learn-answer").length') == 1
        learn('send')
        present('.learn-entry:last-child .learn-answer')
        assert js(locate('.learn-entry:last-child .learn-answer')+'.textContent') == '可以继续提问。'
        assert js('__test.querySelectorAll(".learn-stopped").length') == 1
        node_title('我的审批笔记')
        print('PASS · stop during approval / saved draft / follow-up on same branch',flush=True)

        def branch_count(expected):
            assert js('__test.querySelectorAll(".learn-tree button").length') == expected+1
            assert js('__test.querySelectorAll("#learn-graph [data-learn=node]").length') == expected+1
            assert js('__test.querySelectorAll("#learn-graph .lg-edge").length') == expected

        # Root -> notes -> child -> grandchild. Removing notes must preserve both lower levels.
        for title in ('保留的子分支','保留的孙分支'):
            click('#learn-question',title)
            choose('#learn-target','branch')
            learn('send')
            present('.learn-answer')
            node_title(title)
        branch_count(3)
        learn('parent')
        learn('parent')
        node_title('我的审批笔记')
        learn('delete-node')
        present('dialog.learn-delete[open]')
        assert js(locate('.learn-delete input[name=delete-mode][value=promote]')+'.checked')
        shot('learning-delete-branch')
        learn('cancel-delete')
        node_title('我的审批笔记')
        branch_count(3)
        learn('delete-node')
        learn('confirm-delete')
        node_title('项目目录检查')
        branch_count(2)
        click('.learn-child [data-learn=node]')
        node_title('保留的子分支')
        assert '项目里有什么' in js(locate('.learn-source')+'.textContent')
        click('.learn-child [data-learn=node]')
        node_title('保留的孙分支')
        learn('parent')
        node_title('保留的子分支')
        learn('delete-node')
        click('.learn-delete input[name=delete-mode][value=subtree]')
        learn('confirm-delete')
        node_title('项目目录检查')
        branch_count(0)
        assert js(locate('.learn-child')+'==null')
        assert js(locate('[data-learn=delete-node]')+'==null')
        print('PASS · protected root / cancel / promote children / source / delete subtree',flush=True)
        click('#learn-question','模拟请求限额')
        learn('send')
        activity = locate('.learn-entry:last-child .learn-pending')
        wait(lambda: js(activity+'?.textContent.includes("正在执行命令")'))
        assert '正在核对特征编号' in js(activity+'.textContent')
        click('#learn-question','保留下一问的草稿')
        def in_view(selector):
            return js(locate(selector)+'.getBoundingClientRect().bottom<='+
                      locate('#learn-scroll')+'.getBoundingClientRect().bottom+1')
        assert in_view('.learn-pending')
        shot('learning-progress')
        js(locate('#learn-scroll')+'.scrollTop=150')
        activity_seen.set()
        wait(lambda: js(activity+'?.textContent.includes("正在重试")'))
        assert '1/5' in js(activity+'.textContent')
        assert abs(js(locate('#learn-scroll')+'.scrollTop')-150)<=1
        js(locate('#learn-scroll')+'.scrollTop=1e8')
        retry_seen.set()
        present('.learn-entry:last-child .learn-error')
        error = js(locate('.learn-error')+'.textContent')
        assert '已达到 Codex 使用限额' in error and 'usage limit' in error
        assert '额度重置时间' in error and js(locate('.learn-error time')+'!=null')
        assert js(locate('[data-learn=stop]')+'.hidden')
        assert js(locate('#learn-question')+'.value') == '保留下一问的草稿'
        assert in_view('.learn-error [data-learn=retry]')
        shot('learning-quota')
        learn('retry')
        present('.learn-entry:last-child .learn-answer')
        assert js(locate('.learn-entry:last-child .learn-answer')+'.textContent') == '重试成功。'
        assert js(locate('.learn-error')+'==null')
        assert js(locate('#learn-question')+'.value') == '保留下一问的草稿'
        print('PASS · live activity / server retry / simulated usage limit / user retry / retained draft',flush=True)
        click('home')
        assert '全新空项目测试' in js(locate('.learn-shelf strong')+'.textContent')
        test_id = js(locate('.learn-shelf [data-learn=open]')+'.dataset.id')
        learn('archive')
        learn('archived')
        learn('restore')
        delete_space = f'[data-learn=delete-space][data-id="{test_id}"]'
        click(delete_space)
        present('dialog.learn-delete[open]')
        assert '全新空项目测试' in js(locate('.learn-delete')+'.textContent')
        shot('learning-delete-space')
        learn('cancel-delete')
        click(delete_space)
        learn('confirm-delete')
        wait(lambda: js(locate(delete_space)+'==null'))
        assert js('__test.querySelectorAll(".learn-shelf").length') == 1
        assert js(locate('.learn-shelf em')+'.textContent') == '示例'
        empty = app.api.base / "onlineps-empty"
        assert empty.is_dir() and not list(empty.iterdir())
        print('PASS · delete only the test space / keep example and project directory',flush=True)
        click('collaborate')
        print('PASS · learning tabs / selection / nested forks / return / drafts / summary / new empty project / archive',flush=True)
        if os.getenv("BRIDGE_LEARNING_ONLY"):
            return
        click('#space-name','跨项目集成演练')
        click('[data-project="0"]')
        click('[data-project="1"]')
        assert js(locate('[data-act="save-space"]')+'.disabled')
        click('[data-root="1"][data-n="1"]')
        shot('create')
        click('save-space')
        click('models')
        wait(lambda:js(locate('#model-plan')+'!=null'))
        choose('#model-default','gpt-6.3-astra')
        choose('#effort-default','medium')
        assert js(locate('#effort-chat')+'.options[0].textContent.includes("中")')
        choose('#effort-plan','high')
        choose('#model-run','gpt-6-luna')
        assert not js(locate('#effort-run')+'.querySelector("option[value=high]")!=null')
        choose('#effort-run','low')
        shot('models')
        click('save-models')
        wait(lambda:js(locate('[data-stage=run]')+'.textContent=="gpt-6-luna · 低"'))
        assert js(locate('[data-stage=plan]')+'.textContent=="gpt-6.3-astra · 高"')
        local = app.api.base / 'web-console' / 'local.txt'
        local.write_text('fixture')
        click('new')
        click('#feature-name','统一搜索结果的展示与筛选')
        click('#criteria','无结果时保留筛选条件，清除后显示全部')
        click('add-line')
        click('.scope','补充空结果展示')
        click('add-line')
        click('.task-line:last-child .scope','统一响应字段')
        click('save-feature')
        click('[data-act=plan][data-id=""]')
        wait(lambda:js(locate('#turn-model')+'?.value=="gpt-6.3-astra"'))
        assert js(locate('#turn-effort')+'.value=="high"')
        key('Escape','Escape',27)
        wait(lambda:js(locate('.drawer')+'!=null'))
        click('.drawer h1')
        key('Escape','Escape',27)
        wait(lambda:js(locate('.drawer')+'==null'))
        click('detail')
        click('[data-act=plan][data-id=""]')
        click('confirm')
        wait(lambda:js(locate('[data-act=run]')+'!=null'))
        assert js(locate('.receipt')+'.textContent.includes("高")')
        click('[data-panel=tests]')
        assert js(locate('[data-view=tests]')+'.textContent.includes("测试计划")')
        click('[data-panel=plan]')
        shot('details')
        click('[data-act=plan][data-id="@web-console"]')
        click('#note','补充分析清空筛选条件后的行为')
        click('confirm')
        wait(lambda:js(locate('[data-act=run][data-id="@web-console"]')+'!=null'))
        click('[data-act=run][data-id=""]')
        wait(lambda:js(locate('#turn-model')+'?.value=="gpt-6-luna"'))
        assert js(locate('#turn-effort')+'.value=="low"')
        choose('#turn-effort','medium')
        shot('execution')
        assert js(locate('[data-act=confirm]')+'.disabled')
        assert js(locate('.job details')+'.textContent.includes("local.txt")')
        click('.preserve')
        assert not js(locate('[data-act=confirm]')+'.disabled')
        click('confirm')
        wait(lambda:js(locate('[data-act=verify]')+'!=null'))
        click('verify')
        click('#evidence','临时测试')
        click('[data-act=confirm]')
        wait(lambda:js(locate('[data-act=revise]')+'!=null'))
        click('revise')
        click('#note','补充无结果测试')
        click('confirm')
        wait(lambda:js(locate('[data-act=verify]')+'!=null'))
        click('[data-panel=tests]')
        assert js(locate('[data-view=tests]')+'.textContent.includes("3 项通过")')
        click('[data-panel=repo]')
        assert js(locate('[data-view=repo]')+'.textContent.includes("local.txt")')
        click('[data-panel=history]')
        assert js('globalThis.__test.querySelectorAll(".event").length')==4
        assert js(locate('.event')+'.dataset.phase=="revise"')
        assert js(locate('.event')+'.textContent.includes("gpt-6-luna · 低")')
        assert js(locate('.event[data-phase=run]')+'.textContent.includes("gpt-6-luna · 中")')
        click('.event summary')
        shot('history')
        # Render legacy entries in the same isolated document without altering the saved board.
        assert js("""(()=>{
          const panel=__test.querySelector('.activity'), t='2026-12-20T12:00:00+08:00 ';
          const history=['plan 先核对','planned · 旧方案 · 计划 · ','本次确认保留已有工作区修改 · 1 项',
            'run ','blocked · 失败 ·  · 受阻','revise 补用例 · 请求模型 m','revise · 服务端模型 m',
            'review · 已修复 · 历史命令 · ','plan 再检查','planned · 新方案 · 检查 · 多个 · 分隔符'].map(x=>t+x);
          const task={history,state:'planned',plan:'新方案',summary:'<img onerror=oops>',tests:'新计划'};
          if(!__panels(task,'tests').includes('不计入本轮')||__panels(task,'plan').includes('<img'))return false;
          panel.innerHTML=__panels(task,'history');
          return panel.querySelectorAll('.event').length===4&&panel.innerText.includes('分析规划')
              &&panel.textContent.includes('保留 1 项')&&panel.textContent.includes('多个 · 分隔符');
        })()""")
        click('[data-history=blocked]')
        assert js('globalThis.__test.querySelectorAll(".event:not([hidden])").length')==1
        click('[data-history=write]')
        assert js('globalThis.__test.querySelectorAll(".event:not([hidden])").length')==2
        click('verify')
        js(locate('#verdict')+'.value="pass"')
        click('#evidence','fixture passed')
        click('confirm')
        click('accept')
        click('confirm')
        wait(lambda:js(locate('.drawer .actions')+'?.innerText.includes("已验收")'))
        click('dismiss')
        shot('board')
        assert local.read_text()=='fixture'
        local.unlink()
        click('#say','请拆解筛选结果导出')
        click('exit')
        click('#codexbridge-spaces')
        assert js(locate('#say')+'.value')=='请拆解筛选结果导出'
        click('#say','。')
        key('Enter','Enter',13,modifiers=4)
        wait(lambda:js(locate('[data-act=adopt]')+'!=null'))
        shot('proposal')
        click('adopt')
        wait(lambda:js(locate('#transcript')+'?.innerText.includes("两项规划已返回")'))
        click('#say','实施 F2 的 @web-console')
        click('send')
        wait(lambda:js(locate('[data-act=review-proposal]')+'!=null'))
        click('review-proposal')
        assert js(locate('[data-act=confirm]')+'.innerText.includes("确认修改代码")')
        shot('gate')
        click('dismiss')
        check=app.api.handle(dict(op="spaces"))["spaces"][0]["id"]
        assert app.api.saved_feature(check, "F2")["tasks"]["@web-console"]["state"]=="planned"
        click('review-proposal')
        click('confirm')
        wait(lambda:app.api.saved_feature(check, "F2")["tasks"]["@web-console"]["state"]=="review")
        wait(lambda: not app.api.handle(dict(op="conversation",space=check,session="main"))["busy"])
        click('tasks')
        click('new')
        click('#description','筛选失败要能重试')
        click('refine-settings')
        click('#guidance','保留原始筛选')
        click('refine')
        wait(lambda:js(locate('[data-act=apply-all]')+'!=null'))
        assert js(locate('#description')+'.value')=='筛选失败要能重试'
        shot('refiner')
        click('apply-all')
        assert js(locate('#description')+'.value').endswith("重试入口。")
        click('save-feature')
        saved=app.api.saved_feature(check,"F3")
        assert saved["original"]=="筛选失败要能重试" and saved["refiner"]
        assert saved["tasks"]["@web-console"]["state"]=="todo"
        click('edit')
        wait(lambda:js(locate('[data-act=apply-all]')+'!=null'))
        click('dismiss')
        for fid in ["F1","F2"]:
            click(f'[data-act=detail][data-id="{fid}"]')
            click('close-feature')
            click('back')
            assert not app.api.saved_feature(check, fid).get("closed")
            click('close-feature')
            shot('close')
            click('confirm')
            assert not js(locate(f'[data-act=detail][data-id="{fid}"]')+'!=null')
            assert app.api.saved_feature(check, fid)["tasks"]=={}
        assert js(locate('#closed-count')+'.textContent=="2"')
        click('config')
        click('[data-act=unselect][data-id="1"]')
        click('[data-project="2"]')
        click('save-space')
        click('closed')
        shot('closed-list')
        click('[data-act=detail][data-id="F1"]')
        click('[data-panel=history]')
        assert js('globalThis.__test.querySelectorAll(".event").length')==4
        assert not js(locate('[data-act=run],[data-act=plan],[data-act=verify],[data-act=edit]')+'!=null')
        shot('closed')
        click('reopen-feature')
        click('confirm')
        wait(lambda:js(locate('[data-act=apply-all]')+'!=null'))
        assert not js(locate('.task-line')+'!=null')
        assert not app.api.saved_feature(check,"F1")["accepted"]
        shot('reassignment')
        click('apply-all')
        click('save-feature')
        current=app.api.saved_feature(check,"F1")
        assert list(current["tasks"])==["@storage"] and current["tasks"]["@storage"]["state"]=="todo"
        assert current["archives"][0]["accepted"] and not current["verification"]
        assert not js(locate('[data-act=run],[data-act=accept]')+'!=null')
        choose('#round','0')
        assert js(locate('.drawer')+'.innerText.includes("@service")')
        click('current-round')
        click('[data-act=plan][data-id=""]')
        click('confirm')
        wait(lambda:js(locate('[data-act=run]')+'!=null'))
        assert app.api.saved_feature(check,"F1")["tasks"]["@storage"]["state"]=="planned"
        shot("replanned")
        click('dismiss')
        click('home')
        click('new-space')
        click('#space-name','独立验证空间')
        click('save-space')
        wait(lambda:js(locate('.lanes')+'!=null'))
        assert not js(locate('.card')+'!=null')
        click('config')
        click('[data-project="0"]')
        click('[data-project="1"]')
        click('[data-root="1"][data-n="1"]')
        click('[data-project="4"]')
        click('save-space')
        wait(lambda:js(locate('.lanes')+'!=null'))
        # No manual task selection. A consumer can block the contract until the user clarifies it.
        sid2 = js(locate('#switch')+'.value')
        # A user can start the first read-only capability scan without creating a card.
        click('projects')
        click('[data-act=capability][data-id="@docs"]')
        assert "开始分析" in js(locate('[data-act=analyze-capability]')+'.innerText')
        click('analyze-capability')
        wait(lambda: js(locate('.capability-detail[data-state=idle] .cap-result')
                        + '?.textContent.includes("维护发布说明")'))
        assert not app.api.handle(dict(op="list", space=sid2))["features"]
        key('Escape','Escape',27)
        click('tasks')
        click('new')
        click('#description','搜索无匹配结果时显示空状态')
        assert not js(locate('.task-line')+'!=null')
        shot('autoplan')
        click('autoplan')
        wait(lambda:js(locate('.drawer [data-planning=blocked] .plan-questions')+'?.textContent.includes("空数组")'))
        assert not js(locate('[data-act=run]')+'!=null')
        assert not app.api.saved_feature(sid2, "F1")["tasks"]
        shot('conflict')
        click('replan')
        click('#plan-guidance','无匹配时返回空数组')
        click('autoplan')
        contract = '.drawer [data-planning=ready] .plan-contract'
        wait(lambda:js(locate(contract)+'?.textContent.includes("GET /search")'))
        assert '"items":[]' in js(locate(contract)+'.textContent')
        for alias in ('@web-console','@service'):
            assert js(locate(f'.plan-finding[data-target="{alias}"]')+'!=null')
            assert js(locate(f'.plan-check[data-target="{alias}"]')+'!=null')
        assert not js(locate('.plan-finding[data-target="@docs"]')+'!=null')
        shot('contract')
        click('[data-act=run][data-id=""]')
        assert js(locate('[data-act=confirm]')+'.innerText.includes("确认修改代码")')
        assert js('Array.from(__test.querySelectorAll(".job strong"), e => e.textContent)') == ["@service"]
        click('back')
        current=app.api.saved_feature(sid2,"F1")
        assert current["planning"]["status"]=="ready"
        assert set(current["tasks"])=={"@web-console","@service"}
        assert all(t["state"]=="planned" for t in current["tasks"].values())
        click('dismiss')
        click('projects')
        wait(lambda:js('globalThis.__test.querySelectorAll(".project-capability").length===3'))
        # A note can be saved without a model call, then revised and used to regenerate one profile.
        service = '.project-capability[data-target="@service"]'
        open_service = '[data-act=capability][data-id="@service"]'
        assert "提供搜索接口" in js(locate(service + ' .cap-role') + '.innerText')
        click(open_service)
        detail = js(locate('.capability-detail') + '.textContent')
        assert "GET /search" in detail and "search.py:1" in detail
        click('#capability-note', SERVICE_NOTE)
        click('save-capability')
        wait(lambda: js(locate(service + ' .cap-note') + '?.textContent.includes(' + json.dumps(SERVICE_NOTE) + ')'))
        view = app.api.handle(dict(op="list", space=sid2))
        state = view["capabilityState"]["@service"]
        assert state["status"] == "idle" and state["note"] == SERVICE_NOTE
        assert state["needsRefresh"]
        original = {c["target"]: c for c in view["capabilities"]}
        assert original["@service"]["role"] == "提供搜索接口"
        key('Escape','Escape',27)
        wait(lambda: js(locate('.capability-detail') + '==null'))
        click(open_service)
        assert js(locate('#capability-note') + '.value') == SERVICE_NOTE
        click('clear-capability')
        assert not js(locate('#capability-note') + '.value')
        click('#capability-note', REVISED_NOTE)
        click('analyze-capability')
        wait(lambda: js(locate('.capability-detail[data-state=idle] .cap-result')
                        + '?.textContent.includes(' + json.dumps(REVISED_ROLE) + ')'))
        assert js(locate('#capability-note') + '.value') == REVISED_NOTE
        shot('capability-detail')
        key('Escape','Escape',27)
        wait(lambda: js(locate('.capability-detail') + '==null'))
        assert REVISED_ROLE in js(locate(service + ' .cap-role') + '.innerText')
        assert REVISED_NOTE in js(locate(service + ' .cap-note') + '.textContent')
        view = app.api.handle(dict(op="list", space=sid2))
        state = view["capabilityState"]["@service"]
        assert state["note"] == REVISED_NOTE and not state["needsRefresh"]
        assert {c["target"]: c for c in view["capabilities"] if c["target"] != "@service"} == {
            k: v for k, v in original.items() if k != "@service"}
        shot('capabilities')
        click('home')
        wait(lambda:js('globalThis.__test.querySelectorAll(".tile").length===2'))
        shot('spaces')
        if os.getenv("BRIDGE_TEST_SHOTS"):
            import base64
            print("entry styles",js('''(()=>{let e=document.getElementById("codexbridge-spaces"),a=[];while(e){
              const c=getComputedStyle(e);a.push([e.tagName,c.color,c.opacity,c.visibility,c.backgroundColor]);e=e.parentElement;}return a})()'''))
            bounds=js('''(()=>{const r=document.getElementById('codexbridge-spaces').getBoundingClientRect();return {x:r.left,y:r.top,width:r.width,height:r.height,scale:1}})()''')
            shotdata=pipe.call("Page.captureScreenshot",dict(format="png",clip=bounds),sid)
            (Path(os.environ["BRIDGE_TEST_SHOTS"])/"active-entry.png").write_bytes(base64.b64decode(shotdata["data"]))
        click('exit')
        wait(lambda:js('!document.querySelector("#codexbridge-view")?.getClientRects().length'))
        assert js('!document.querySelector("#codexbridge-view")?.getClientRects().length && !document.querySelector("[data-cb-inert]")')
        print("PASS · native entry / two spaces / overlap / dispatch / revise / acceptance / chat / write gate / refine / close / reassign / replan / autoplan / resolve contract / confirm only / capability notes and regeneration / restore",flush=True)
    except Exception:
        print('diagnostics',js("""[!!document.querySelector('#codexbridge-view'),__test.querySelector('h1')?.innerText,
            __test.querySelector('.top')?.innerText,__test.querySelector('#notice')?.innerText,
            __test.querySelectorAll('[data-project]').length,__test.querySelectorAll('.job').length]"""))
        shot('failure')
        raise


def run():
    with tempfile.TemporaryDirectory(prefix="bridge-test-") as tmp:
        base = Path(tmp).resolve()
        catalog = fixtures(base)
        empty = base / "onlineps-empty"
        empty.mkdir()
        catalog.append(dict(id="new-empty", name="空项目", roots=[str(empty)]))
        activity_seen, retry_seen = Event(), Event()

        def learner(*, cwd, resolve_project, records, question, summary, options, interactive, want_title=False,
                    cancelled=None, progress=None):
            def reply(answer, title):
                return (answer, 'test', title) if want_title else (answer, 'test')

            project = resolve_project() if resolve_project else None
            if question=='再举一个例子':
                assert options==dict(model='gpt-6-luna',effort='low',skills=[dict(id="a"*64,name="explain")])
            if question=='在这里继续':
                assert options==dict(model='gpt-6-luna',effort='low',skills=[])
            if project:
                assert options['model']=='gpt-6-luna'
                assert Path(project) == empty and not list(empty.iterdir())
                if question == '模拟请求限额':
                    if retry_seen.is_set():
                        return reply('重试成功。','重试')
                    status = TurnStatus(progress)
                    status("item/completed", dict(item=dict(type="agentMessage", phase="commentary",
                                                           text="正在核对特征编号，稍后会给出一个例子。")))
                    status("item/started", dict(item=dict(type="commandExecution")))
                    assert activity_seen.wait(15)
                    status("error", dict(willRetry=True, error=dict(message="Reconnecting... 1/5")))
                    assert retry_seen.wait(15)
                    raise LearningError("You've hit your usage limit.", "usageLimitExceeded", int(time.time())+3600)
                if question == '等审批时保留这份草稿':
                    interactive('item/commandExecution/requestApproval', dict(
                        cwd=project, command='echo stop', reason='在确认前停止',
                        availableDecisions=['decline', 'accept']))
                    raise AssertionError('The stopped command must not be approved')
                if question == '停止后继续提问':
                    assert [r['question'] for r in records if r['relation']=='current'] == ['演示两次审批']
                    return reply('可以继续提问。','继续提问')
                if question in ('保留的子分支','保留的孙分支'):
                    return reply('这条回答应随分支保留。',question)
                if question == '演示两次审批':
                    command = interactive('item/commandExecution/requestApproval', dict(
                        cwd=project, command='echo "<img src=x>"', reason='模拟命令请求',
                        availableDecisions=['decline', 'accept']))
                    assert command == {'decision': 'accept'}
                    permission = interactive('item/permissions/requestApproval', dict(
                        cwd=project, reason='模拟额外联网请求', permissions={'network': {'enabled': True}}))
                    assert permission == {'permissions': {}, 'scope': 'turn'}
                    assert not list(empty.iterdir())
                    return reply('已收到两次选择', '两次审批流程')
                # Both wide blocks need enough material above and below for bidirectional scroll.
                rows = [f'- 示例 {i} 使用特征编号 {2000+i}，向量包含 24 个维度。' for i in range(1,31)]
                values = [f'{i/100:.2f}' for i in range(1,25)]
                wide = ['~~~python', 'embedding = ['+', '.join(values)+']', '~~~',
                        '|'.join(f'维度 {i}' for i in range(1,25)), '|'.join(['---']*24), '|'.join(values)]
                return reply('\n'.join(['这是一个空项目，以下数据仅用于举例。', '## 特征编号与向量',
                                        *rows, *wide, '', *rows, '纯文本示例 <img src=x>']), '项目内容概览')
            if summary:
                assert len(records) == 5 and all("serving" not in r["answer"] for r in records)
                return "FID 标识特征，向量会随训练更新。", "test"
            assert records and "OnlinePS" in records[0]["answer"]
            return reply("这里的 **视频 ID** 标识这条视频。", '视频特征标识')

        api = Dashboard(base, executor=worker, catalog=lambda: catalog, converse=conversation, planner=planner,
                        learner=learner, skills=lambda cwd: [
                            dict(id="a"*64,name="explain",description="用一个贴近生活的例子解释概念",scope="user")],
                        models=lambda: dict(default="gpt-6.3-astra", defaultEffort="low", options=[
                            dict(id="gpt-6.3-astra", label="GPT-6.3-Astra", efforts=["low","medium","high"], defaultEffort="low"),
                            dict(id="gpt-6-luna", label="GPT-6-Luna", efforts=["low","medium"], defaultEffort="medium")]))
        app = Launcher(base / 'Desktop', api)
        try:
            exercise(app, activity_seen, retry_seen)
        finally:
            api.close()
            app.pool.shutdown()
            try:
                app.pipe.call('Browser.close', timeout=2)
            except (OSError, RuntimeError):
                pass
            if not app.pipe.closed.wait(4):
                os.kill(app.pipe.pid,15)
            os.waitpid(app.pipe.pid,0)


if __name__ == '__main__':
    run()
