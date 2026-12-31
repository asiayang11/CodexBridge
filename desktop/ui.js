// All user, repository and worker strings pass through esc before entering markup.
const esc = text=>String(text??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const lines={
  chat:'<path d="M21 11.5a9 9 0 0 1-9.5 9 10 10 0 0 1-4-.9L3 21l1.4-4.4a9 9 0 1 1 16.6-5.1Z"/><path d="M8 10h8M8 14h5"/>',
  send:'<path d="M12 20V4m-7 7 7-7 7 7"/>',
  spark:'<path d="m10 3 2.3 6.7L19 12l-6.7 2.3L10 21l-2.3-6.7L1 12l6.7-2.3L10 3Zm9-2v6m-3-3h6"/>',
  layers:'<path d="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5"/>',
  plus:'<path d="M5 12h14M12 5v14"/>',
  search:'<circle cx="10.5" cy="10.5" r="7"/><path d="m16 16 5 5"/>',
  archive:'<path d="M3 4h18v4H3zM5 8v12h14V8m-9 4h4"/>',
  close:'<path d="m6 6 12 12M6 18 18 6"/>',
  folder:'<path d="M3 7V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18"/>',
  board:'<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16M15 4v16"/>',
  down:'<path d="m6 9 6 6 6-6"/>',right:'<path d="m9 6 6 6-6 6"/>',
  back:'<path d="m10 5-7 7 7 7M3 12h18"/>',
  refresh:'<path d="M20 11a8 8 0 1 0-2 6M20 5v6h-6"/>',
  edit:'<path d="m15 5 4 4M4 20l5-1L21 7l-4-4L5 15z"/>',
  check:'<path d="m4 12 5 5L20 6"/>',
  branch:'<circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M6 8.5v7M18 8.5V11a3 3 0 0 1-3 3h-5a4 4 0 0 0-3 2"/>',
  space:'<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>'
};
function icon(name,size=16) {return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${lines[name]}</svg>`;}
function btn(action,label,symbol='',tone='',id='',disabled=false) {
  return `<button type="button" class="${tone}" data-act="${action}" data-id="${esc(id)}" ${disabled?'disabled':''}>${symbol?icon(symbol):''}${esc(label)}</button>`;
}
function mini(action,tip,symbol,id='') {
  return `<button type="button" class="mini" title="${esc(tip)}" aria-label="${esc(tip)}" data-act="${action}" data-id="${esc(id)}">${icon(symbol,17)}</button>`;
}
const baseName=p=>p.split('/').pop();
