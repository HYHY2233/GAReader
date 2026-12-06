'use strict';
(() => {
 // randomUUID is secure-context-only; getRandomValues also supports LAN HTTP.
 window.GAReaderRequestId = function requestId(){
  const secure=globalThis.crypto;
  if(typeof secure?.randomUUID==='function')return secure.randomUUID();
  if(typeof secure?.getRandomValues!=='function')throw Error('当前浏览器无法生成安全请求标识，请更新浏览器后重试。');
  const bytes=secure.getRandomValues(new Uint8Array(16));
  bytes[6]=(bytes[6]&0x0f)|0x40;bytes[8]=(bytes[8]&0x3f)|0x80;
  const hex=Array.from(bytes,value=>value.toString(16).padStart(2,'0')).join('');
  return `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`;
 };
 const user=document.body.dataset.readerUser,instance=document.body.dataset.readerInstance,key=`gareader:preferences:v2:${user}`;let preferences={};
 try{preferences=JSON.parse(localStorage.getItem(key)||'{}');}catch{}
 const system=matchMedia('(prefers-color-scheme: dark)'),picker=document.getElementById('site-theme'),motion=document.getElementById('reduce-motion');
 const persist=()=>{try{const latest=JSON.parse(localStorage.getItem(key)||'{}');localStorage.setItem(key,JSON.stringify({...latest,theme:preferences.theme||'auto',reduceMotion:!!preferences.reduceMotion}));}catch{}};
 const apply=()=>{if(document.getElementById('reader'))return;const theme=preferences.theme||'auto';document.documentElement.classList.toggle('dark',theme==='dark'||theme==='auto'&&system.matches);document.documentElement.classList.toggle('sepia',theme==='sepia');document.documentElement.classList.toggle('reduce-motion',!!preferences.reduceMotion);if(picker)picker.value=theme;if(motion)motion.checked=!!preferences.reduceMotion;};
 apply();system.addEventListener('change',apply);const reloadPreferences=()=>{try{preferences=JSON.parse(localStorage.getItem(key)||'{}');}catch{}apply();};window.addEventListener('gareader:preferences-changed',reloadPreferences);window.addEventListener('storage',event=>{if(event.key===key)reloadPreferences();});
 picker?.addEventListener('change',()=>{preferences.theme=picker.value;persist();apply();});
 if(!document.getElementById('reader'))motion?.addEventListener('change',()=>{preferences.reduceMotion=motion.checked;persist();apply();});
 const prefix=`gareader:home:v3:${instance}:${user}:`,home=document.getElementById('library-home');
 if(home){
   const url=location.pathname+location.search,slot=prefix+url;
   const remember=()=>{try{sessionStorage.setItem(slot,String(scrollY));sessionStorage.setItem(prefix+'last',url);}catch{}};
   document.addEventListener('click',e=>{if(e.target.closest('a'))remember();});window.addEventListener('pagehide',remember);
   window.addEventListener('load',()=>{try{if(!location.hash)window.scrollTo(0,Number(sessionStorage.getItem(slot)||0));}catch{}});
   const links=[...document.querySelectorAll('.section-nav a[href^="#"]')];
   if(window.IntersectionObserver){const sections=[...document.querySelectorAll('.home-section')];const visible=new Set();     const observer=new IntersectionObserver(entries=>{entries.forEach(e=>e.isIntersecting?visible.add(e.target):visible.delete(e.target));const first=sections.find(s=>visible.has(s));if(first)links.forEach(a=>{if(a.hash==='#'+first.id)a.setAttribute('aria-current','location');else a.removeAttribute('aria-current');});},{rootMargin:'-70px 0px -45% 0px'});sections.forEach(s=>observer.observe(s));}
 }else{try{const url=sessionStorage.getItem(prefix+'last');if(url&&/^\/(?:\?[^#]*)?$/.test(url)){const back=document.querySelector('.reader-heading .back');if(back)back.href=url;}}catch{}}
 for(const select of document.querySelectorAll('[data-tag-select]')){
   const host=select.closest('.tag-field'),search=document.createElement('input'),chosen=document.createElement('div'),results=document.createElement('div'),status=document.createElement('p');
   search.type='search';search.placeholder='输入标签名筛选…';search.setAttribute('aria-label','筛选可选标签');search.autocomplete='off';chosen.className='tag-chosen';results.className='tag-results';status.className='muted';status.setAttribute('role','status');select.hidden=true;select.required=false;host.append(chosen,search,results,status);
   const historical=[...select.form.querySelectorAll('[name=remove_inactive_tags]')];
   const render=()=>{const retained=historical.filter(o=>!o.checked).length,options=[...select.options],selected=options.filter(o=>o.selected);chosen.replaceChildren();for(const option of selected){const b=document.createElement('button');b.type='button';b.textContent=option.text+' ×';b.setAttribute('aria-label','移除标签 '+option.text);b.onclick=()=>{option.selected=false;select.dispatchEvent(new Event('change',{bubbles:true}));};chosen.append(b);}results.replaceChildren();const matches=options.filter(o=>!o.selected&&o.text.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()));for(const option of matches.slice(0,12)){const b=document.createElement('button');b.type='button';b.textContent=option.text;b.disabled=selected.length+retained>=5;b.onclick=()=>{option.selected=true;select.dispatchEvent(new Event('change',{bubbles:true}));search.focus();};results.append(b);}status.textContent=`已选 ${selected.length} / 5`+(retained?` · 另保留 ${retained} 个历史标签`:'')+(matches.length>12?' · 继续输入以缩小候选范围':'');search.setCustomValidity(selected.length+retained<(select.dataset.tagOptional==='true'?0:1)?'请至少选择1个标签。':selected.length+retained>5?'新增与历史标签合计最多5个。':'');};select.addEventListener('change',()=>{render();select.form.dispatchEvent(new Event('input',{bubbles:true}));});search.addEventListener('input',render);historical.forEach(el=>el.addEventListener('change',render));render();
 }
})();
window.notify=function(text,error=false){const n=document.getElementById('toast');n.textContent=text;n.classList.toggle('error',error);n.classList.add('visible');clearTimeout(window.toastTimer);window.toastTimer=setTimeout(()=>n.classList.remove('visible'),5000);};
