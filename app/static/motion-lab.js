'use strict';
(() => {
 const box=document.getElementById('demo-reduced');if(!box)return;
 const system=matchMedia('(prefers-reduced-motion: reduce)'),key=`gareader:preferences:v2:${document.body.dataset.readerUser}`;
 let preference=document.documentElement.classList.contains('reduce-motion');
 function read(){try{preference=!!JSON.parse(localStorage.getItem(key)||'{}').reduceMotion;}catch{}}
 function sync(){box.checked=preference||system.matches;box.disabled=system.matches;document.documentElement.classList.toggle('reduce-motion',preference);document.getElementById('demo-motion-status').textContent=system.matches?'系统已启用减少动效，保持静态。':preference?'当前站内偏好：减少动效。':'当前站内偏好：启用交互动效。';}
 read();sync();system.addEventListener('change',sync);
 box.addEventListener('change',()=>{preference=box.checked;try{const old=JSON.parse(localStorage.getItem(key)||'{}');localStorage.setItem(key,JSON.stringify({...old,reduceMotion:preference}));}catch{}sync();window.dispatchEvent(new Event('gareader:preferences-changed'));});
 window.addEventListener('storage',event=>{if(event.key===key){read();sync();}});
 document.querySelectorAll('[data-demo]').forEach(button=>button.addEventListener('click',()=>{
  const icon=button.querySelector('span'),cls=button.dataset.demo;icon.classList.remove('reaction-burst','strong-feedback');
  const reduced=preference||system.matches;
  if(!reduced){void icon.offsetWidth;icon.classList.add(cls);icon.addEventListener('animationend',()=>icon.classList.remove(cls),{once:true});}
  document.getElementById('demo-status').textContent=reduced?'反馈已触发；减少动效模式保持静态。':'播放一次，点击可重播。';
 }));
})();
