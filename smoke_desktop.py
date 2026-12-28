"""Opt-in macOS UI test. Uses real host + temporary profiles, Git repositories and stub replies."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

from desktop import Launcher
from desktop_api import Dashboard


def fixtures(base):
    result = []
    for i, name in enumerate(["web-console", "service", "storage", "integration-tests", "docs", "platform"]):
        root = base / name
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=local@example.org",
                        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                        "commit", "-qm", "fixture", "--allow-empty"], check=True)
        paths = [str(root)]
        if i == 1:
            paths.append(result[0]["roots"][0])
        result.append(dict(id=str(i), name=name, roots=paths))
    return result


def worker(**args):
    args["on_model"](args["model"] or "fast")
    args["on_bound"](args["thread_id"] or str(uuid.uuid4()))
    return json.dumps(dict(status="passed" if args["write"] else "planned",
                           summary="模拟回执 · 核对接口和空值场景", tests="fixture", risk=""))


def conversation(**args):
    args["on_model"](args["model"] or "fast")
    args["on_bound"](args["thread_id"] or str(uuid.uuid4()))
    snapshot = json.loads(args["prompt"].splitlines()[-1])
    data = dict(action="chat", reply="两项规划已返回，请检查契约和空值场景。", note="", fid="", targets=[],
                title="", description="", criteria="", tasks=[])
    if snapshot["mode"] == "refine":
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


def wait(fn):
    for _ in range(85):
        value = fn()
        if value:
            return value
        time.sleep(.18)
    raise AssertionError("Timed out waiting for UI")


def exercise(app):
    app.source = app.source.replace("const root = surface.attachShadow", "const root = globalThis.__test = surface.attachShadow")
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
        click('#space-name','跨项目集成演练')
        click('[data-project="0"]')
        click('[data-project="1"]')
        assert js(locate('[data-act="save-space"]')+'.disabled')
        click('[data-root="1"][data-n="1"]')
        shot('create')
        click('save-space')
        click('models')
        wait(lambda:js(locate('#model-plan')+'!=null'))
        js(locate('#model-plan')+'.value="fast"')
        js(locate('#model-run')+'.value="deep"')
        shot('models')
        click('save-models')
        wait(lambda:js(locate('[data-stage=run]')+'.textContent=="deep"'))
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
        wait(lambda:js(locate('#turn-model')+'?.value=="fast"'))
        click('confirm')
        wait(lambda:js(locate('[data-act=run]')+'!=null'))
        shot('details')
        click('[data-act=run][data-id=""]')
        wait(lambda:js(locate('#turn-model')+'?.value=="deep"'))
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
        click('home')
        click('new-space')
        click('#space-name','独立验证空间')
        click('save-space')
        wait(lambda:js(locate('.lanes')+'!=null'))
        assert not js(locate('.card')+'!=null')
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
        print("PASS · native entry / two spaces / overlap / dispatch / revise / acceptance / chat / write gate / refine / restore",flush=True)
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
        api = Dashboard(base, executor=worker, catalog=lambda: catalog, converse=conversation,
                        models=lambda: dict(options=[dict(id=x, label=x) for x in ("fast", "deep")], default="fast"))
        app = Launcher(base / 'Desktop', api)
        try:
            exercise(app)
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
