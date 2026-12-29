// Runs only in a private top-frame execution context created by desktop.py.
if (window !== top || location.protocol !== "app:" || location.host !== "-") return;
if (globalThis.bridgeStatus) return;
const waiters = new Map();
let serial = 0;
function request(data) {
  return new Promise((resolve,reject)=>{
    const n = ++serial;
    const payload = JSON.stringify([n,data]);
    if (payload.length > 240000) return reject(new Error("提交内容太长，请缩短后再试"));
    const timer = setTimeout(()=>{
      waiters.delete(n);
      reject(new Error("未收到回执，请先刷新确认状态，避免重复操作"));
    },60000);
    waiters.set(n, v=>{
      clearTimeout(timer);
      v.ok ? resolve(v.data) : reject(new Error(v.error));
    });
    globalThis.bridgeRequest(payload);
  });
}
globalThis.bridgeReply = (n,value)=>{waiters.get(n)?.(value);waiters.delete(n);};
const entryId = 'codexbridge-spaces';
const host = document.createElement('div');
host.id = 'codexbridge-view';
// A shadow boundary retargets composed keyboard events to a non-editable div.
// Give the board its own document so native capture listeners never own its keystrokes.
const shell=host.attachShadow({mode:'closed'});
const frameView=document.createElement('iframe');
frameView.title=title;
frameView.style.cssText='display:block;width:100%;height:100%;border:0';
shell.appendChild(frameView);
let surface;
function handleEscape(e){
  if(!active||!board||!e.isTrusted||e.key!=='Escape'||e.defaultPrevented||
     e.isComposing||e.keyCode===229||e.repeat||e.metaKey||e.ctrlKey||e.altKey||e.shiftKey)return;
  e.preventDefault();
  e.stopPropagation();
  board.escape();
}
function mount(){
  const doc=frameView.contentDocument;
  if(!doc?.body)return false;
  if(surface===doc.body)return true;
  board?.pause();
  surface=doc.body;
  surface.style.cssText='margin:0;height:100vh;overflow:hidden';
  const root = surface.attachShadow({mode:'closed'});
  const sheet = new frameView.contentWindow.CSSStyleSheet();
  sheet.replaceSync(css);
  root.adoptedStyleSheets=[sheet];
  board=createBoard(root,request,close);
  // Clicking non-focusable text returns focus to the iframe body, outside the shadow root.
  doc.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&CSS.supports('selector(select:open)')&&root.activeElement?.matches('select:open'))return;
    handleEscape(e);
  },true);
  board.show();
  return true;
}
let entry, active=false, frame=0, previous, page, board;
const find = sel=>document.querySelector(sel);
function reference() {
  const rail=find('nav[data-app-navigation-rail]');
  const list=find('[data-sidebar-nav-list]') || find('[data-app-action-sidebar-scroll]');
  const group=rail||list;
  if(!group) return null;
  const buttons = Array.from(group.querySelectorAll('button')).filter(el=>el!==entry && el.id!==entryId && !el.closest('[data-app-action-sidebar-section]'));
  const anchor = buttons.find(el=>/^(plugins|插件|explore|探索)$/i.test((el.getAttribute('aria-label')||el.textContent).trim())) ||
                 buttons.filter(el=>el.hasAttribute("data-sidebar-destination")).at(-1) || buttons.at(0);
  return anchor && {anchor, rail:!!rail};
}
function sync() {
  frame=0;
  const ref=reference();
  if (!ref) { if(active) close(); return; }
  if (!entry?.isConnected || entry.parentNode!==ref.anchor.parentNode || entry.dataset.rail !== String(ref.rail)) {
    entry?.remove();
    entry=document.createElement("button");
    entry.id=entryId;
    entry.type='button';
    entry.dataset.rail=String(ref.rail);
    entry.className=ref.anchor.className;
    entry.title=title;
    entry.setAttribute("aria-label",title);
    const inner=document.createElement("div");
    inner.className=ref.rail?'flex items-center justify-center':ref.anchor.firstElementChild?.className?.toString()||'';
    inner.style.cssText="display:flex;align-items:center;gap:var(--spacing-nav-row-content,9px);font:inherit;min-width:0";
    inner.innerHTML=icon('layers',ref.rail?21:18);
    const text=document.createElement('span'); text.textContent=title;
    if(ref.rail) text.className='sr-only';
    inner.append(text);entry.append(inner);
    entry.addEventListener("click",e=>{
      if(!e.isTrusted)return;
      e.preventDefault();e.stopPropagation();
      active ? close() : open();
    });
    ref.anchor.after(entry);
  }
  if(entry.previousElementSibling!==ref.anchor)ref.anchor.after(entry);
  entry.setAttribute('aria-pressed',String(active));
  if(active)entry.style.backgroundColor="var(--color-background-secondary, color-mix(in srgb,currentColor 9%,transparent))";
  if(!active)return;
  if(location.href!==page || find('nav[aria-label="Settings"],nav[aria-label="设置"]'))return close();
  if(!host.isConnected)document.body.appendChild(host);
  const side=find('nav[data-app-navigation-rail]') || entry.closest('aside') || entry.closest('nav');
  const main=find('[data-app-shell-main-surface], [data-app-shell-main-content-layout], main');
  const x=Math.max(0,side?.getBoundingClientRect().right||main?.getBoundingClientRect().left||0);
  const y=Math.max(0,find('[data-app-shell-titlebar]')?.getBoundingClientRect().bottom||0);
  host.style.left=x+'px';host.style.top=y+'px';
  const dark = document.documentElement.matches('.dark,[data-theme=dark],[data-color-theme=dark]') ||
    getComputedStyle(document.documentElement).colorScheme==='dark' ||
    (getComputedStyle(document.documentElement).colorScheme==='normal' && matchMedia('(prefers-color-scheme:dark)').matches);
  if(mount())surface.classList.toggle('dark',dark);
  if(main && !main.contains(entry) && !main.contains(host) && !main.inert){
    main.inert=true; main.dataset.cbInert="1";
  }
}
function open() {
  if(active)return;
  previous=document.activeElement;page=location.href;active=true;
  host.style.cssText='position:fixed;right:0;bottom:0;z-index:9998;display:block;pointer-events:auto;-webkit-app-region:no-drag;isolation:isolate';
  entry.style.backgroundColor="var(--color-background-secondary, color-mix(in srgb,currentColor 9%,transparent))";
  const resume=host.isConnected && surface===frameView.contentDocument?.body;
  sync();
  if(!active)return;
  if(resume)board?.show();
  frameView.contentWindow.focus();
}
function close() {
  if(!active)return;
  active=false;host.style.display="none";board?.pause();
  document.querySelectorAll('[data-cb-inert="1"]').forEach(e=>{e.inert=false;delete e.dataset.cbInert;});
  if(entry){entry.style.backgroundColor="";entry.setAttribute('aria-pressed','false');}
  if(previous?.isConnected)previous.focus({preventScroll:true});
}
const schedule=()=>{if(!frame)frame=requestAnimationFrame(sync)};
window.addEventListener('keydown',e=>{
  if(e.target===document.body||e.target===entry||e.target===host)handleEscape(e);
},true);
document.addEventListener('click',e=>{
  if(!active || e.target===host || entry?.contains(e.target))return;
  if(e.target.closest?.('aside,nav[data-app-navigation-rail],[data-app-shell-titlebar]')) close();
},true);
new MutationObserver(schedule).observe(document.documentElement,{childList:true,subtree:true,attributes:true,
  attributeFilter:['data-theme','data-color-theme','class','data-app-shell-active-page']});
new ResizeObserver(schedule).observe(document.documentElement);
window.addEventListener('resize',schedule);
window.addEventListener('popstate',close);
globalThis.bridgeShow=()=>{if(entry?.isConnected&&!active)open(); return active};
globalThis.bridgeStatus=()=>{schedule();return entry?.isConnected?'ready':'waiting'};
sync();
