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
    args["on_bound"](args["thread_id"] or str(uuid.uuid4()))
    return json.dumps(dict(status="passed" if args["write"] else "planned",
                           summary="模拟回执 · 核对接口和空值场景", tests="fixture", risk=""))


def wait(fn):
    for _ in range(85):
        value = fn()
        if value:
            return value
        time.sleep(.18)
    raise AssertionError("Timed out waiting for UI")


def exercise(app):
    app.source = app.source.replace("const root = host.attachShadow", "const root = globalThis.__test = host.attachShadow")
    wait(lambda: "ready" in app.tick())
    pipe = app.pipe
    for sid, cid in list(app.contexts.items()):
        if app.evaluate(sid,cid,'globalThis.bridgeStatus()') == 'ready':
            break
    def js(expression):
        return app.evaluate(sid, cid, expression)

    def locate(query):
        return 'globalThis.__test.querySelector(' + json.dumps(query) + ')'

    def click(query, text=None):
        source = locate(query) if query.startswith(("#", ".", "[")) else locate('[data-act="'+query+'"]')
        if query == "#codexbridge-spaces":
            source = 'document.getElementById("codexbridge-spaces")'
        pos = wait(lambda: js("""(()=>{const e="""+source+""";if(!e||e.disabled)return null;
            e.scrollIntoView({block:'nearest'});const r=e.getBoundingClientRect();
            return r.width>0?[r.x+r.width/2,r.y+r.height/2]:null})()"""))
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
            pipe.call("Input.insertText",dict(text=text),sid)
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
        click('new')
        click('#feature-name','统一搜索结果的展示与筛选')
        click('#criteria','无结果时保留筛选条件，清除后显示全部')
        click('add-line')
        click('.scope','补充空结果展示')
        click('add-line')
        click('.task-line:last-child .scope','统一响应字段')
        click('save-feature')
        click('[data-act=plan][data-id=""]')
        click('confirm')
        wait(lambda:js(locate('[data-act=run]')+'!=null'))
        shot('details')
        click('[data-act=run][data-id=""]')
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
        wait(lambda:js('!document.querySelector("#codexbridge-view")'))
        assert js('!document.querySelector("#codexbridge-view") && !document.querySelector("[data-cb-inert]")')
        print("PASS · native entry / two spaces / overlap / dispatch / revise / acceptance / restore",flush=True)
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
        api = Dashboard(base, executor=worker, catalog=lambda: catalog)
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
