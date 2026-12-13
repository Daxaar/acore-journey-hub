"use strict";

(() => {
  const themes = ["forest", "wrath", "frost", "crimson", "arcane", "parchment"];
  const fonts = ["classic", "modern", "bookish", "monospace"];
  const cacheKey = "lemmings-dashboard-settings-v1";
  function preview(appearance) {
    if (themes.includes(appearance?.theme)) document.documentElement.dataset.theme = appearance.theme;
    if (fonts.includes(appearance?.font)) document.documentElement.dataset.font = appearance.font;
  }
  function publish(settings, persist = true) {
    window.dashboardSettings = settings;
    preview(settings.appearance);
    if (persist) {
      try { localStorage.setItem(cacheKey, JSON.stringify(settings)); } catch { /* Storage is optional. */ }
    }
    window.dispatchEvent(new CustomEvent("dashboard-settings", { detail: settings }));
  }
  try { preview(JSON.parse(localStorage.getItem(cacheKey))?.appearance); } catch { /* Default theme. */ }
  window.JourneyHubAppearance = { preview, publish };
  window.dashboardSettingsReady = fetch("/api/settings", { cache: "no-store" })
    .then((response) => response.json()).then((data) => {
      if (!data.ok) throw new Error("Could not load saved settings.");
      publish(data.settings);
      return data.settings;
    });
  // Other open tabs adopt a saved appearance and SQL policy label without needing a page reload.
  window.addEventListener("storage", (event) => {
    if (event.key === cacheKey && event.newValue) {
      try { publish(JSON.parse(event.newValue), false); } catch { /* Invalid cache is ignored. */ }
    }
  });
  window.dashboardSettingsReady.catch(() => {});
})();

// A monitoring session belongs to the browser tab, not to the Combat Dashboard page.
(() => {
  const key = 'journey-hub-combat-tab-v1';
  const random = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), x=>x.toString(16).padStart(2,'0')).join('');
  let tab, owned = false, token;
  try { tab=sessionStorage.getItem(key); owned=Boolean(tab); } catch { return; }
  const page=random();
  async function send(action) {
    if(!owned || !tab) return null;
    try {
      token ||= await fetch('/api/session',{cache:'no-store'}).then(r=>r.json()).then(d=>d.token);
      const response=await fetch('/api/combat-dashboard/watch',{
        method:'POST',headers:{'Content-Type':'application/json','X-Dashboard-Token':token},
        body:JSON.stringify({action,tab,page}),keepalive:action==='depart'
      });
      if(!response.ok) { if(response.status===403)token=null; return null; }
      const result=await response.json();
      if(action==='presence'&&!result.active) clear();
      return result;
    } catch { token=null; return null; }
  }
  function clear(){owned=false;try{sessionStorage.removeItem(key);}catch{}}
  window.JourneyHubCombatTab={
    prepare(){tab=random();return tab;},
    started(){owned=true;try{sessionStorage.setItem(key,tab);}catch{}return send('presence');},
    clear, heartbeat:()=>send('presence'), get owned(){return owned;}
  };
  // A new Hub page renews presence immediately, cancelling the departure grace.
  // Background tab throttling is tolerated by the server-side 30-minute fallback.
  if(owned)send('presence');
  setInterval(()=>send('presence'),15000);
  addEventListener('pageshow',()=>send('presence'));
  addEventListener('pagehide',()=>{if(owned&&token)send('depart');});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)send('presence');});
})();

// All realms share the same page templates. Optional server-module tabs are discovered locally.
(() => {
  const optional=new Set(['/chronicles','/live-world','/transactions','/guild-tax','/combat-dashboard']);
  const ready=fetch('/api/capabilities',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Capabilities unavailable');return r.json();});
  function apply(result){
    const settings=document.querySelector('.page-nav a[href="/settings"]');
    if(settings && result?.features?.chronicles?.visible && !document.querySelector('.page-nav a[href="/chronicles"]')){
      const link=document.createElement('a');
      link.href='/chronicles'; link.className='page-switch'; link.textContent='Chronicles';
      if(location.pathname==='/chronicles')link.setAttribute('aria-current','page');
      settings.before(link);
    }
    for(const a of document.querySelectorAll('.page-nav a.page-switch')){
      const path=new URL(a.href,location.href).pathname;
      if(optional.has(path))a.hidden=result?.features?.[path.slice(1)]?.visible!==true;
    }
    const path=location.pathname;
    if(optional.has(path)&&result?.features?.[path.slice(1)]?.visible===false){
      const main=document.querySelector('main');
      if(main&&!document.getElementById('realm-capability-note')){
        const note=document.createElement('p');note.id='realm-capability-note';note.className='error-banner';
        note.textContent=result.features[path.slice(1)].reason||'This feature is unavailable on this realm.';
        main.prepend(note);
      }
    }
  }
  function initialise(){ready.then(apply).catch(()=>{ /* Existing navigation remains usable on unexpected transport failure. */ });}
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',initialise,{once:true});else initialise();
})();

(() => {
  function initialise() {
    const subtitle = document.querySelector('.topbar .brand small');
    if (!subtitle) return;

    const realm = document.createElement('small');
    realm.className = 'brand-realm';
    realm.textContent = 'Realm loading…';
    subtitle.after(realm);
    const connection = document.getElementById('server-identity');

    function show(element, text) {
      if (element && element.textContent !== text) element.textContent = text;
    }

    async function refresh() {
      try {
        const response = await fetch('/api/server-identity', {cache: 'no-store'});
        if (!response.ok) throw new Error('Identity unavailable');
        const data = await response.json();
        show(realm, data.realm || 'Realm unavailable');
        const version = data.hub_version && data.hub_version !== 'unknown'
          ? 'v' + data.hub_version : 'version unavailable';
        show(connection, `Host: ${data.host || 'unavailable'} · Hub ${version}`);
      } catch {
        show(realm, 'Realm unavailable');
        show(connection, 'Host unavailable');
      }
    }

    refresh();
    setInterval(() => { if (!document.hidden) refresh(); }, 60000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initialise, {once: true});
  } else {
    initialise();
  }
})();
