'use strict';
(() => {
 const core=window.GAReaderReactions,library=window.GAReaderVisual,manifest=window.GAReaderFluentAssets;
 const reader=document.getElementById('reader');
 if(!core||!library||!manifest||!reader)return;
 const base=new URL(document.currentScript.dataset.assetBase,location.href);
 const assets=manifest.items.map(item=>({...item,poster:new URL(item.poster,base).href,
  animation:item.animation?new URL(item.animation,base).href:null,
  reaction_animation:item.reaction_animation?new URL(item.reaction_animation,base).href:null}));
 const byEmoji=new Map(assets.map(item=>[item.emoji,item]));
 const system=matchMedia('(prefers-reduced-motion: reduce)');
 const reduced=()=>system.matches||document.documentElement.classList.contains('reduce-motion');
 const intents=new WeakMap(),playingIntents=new WeakMap(),epochs=new WeakMap(),intersecting=new WeakMap();
 let lifecycle=0;
 function visible(node){
  if(!node.isConnected||document.hidden||reduced()||node.dataset.fallback==='true'||node.closest('button')?.disabled||intersecting.get(node)===false)return false;
  if(node.closest('[hidden],[inert],dialog:not([open]),details:not([open])'))return false;
  for(let parent=node;parent;parent=parent.parentElement){const style=getComputedStyle(parent);if(style.display==='none'||style.visibility==='hidden'||style.visibility==='collapse'||style.contentVisibility==='hidden')return false;}
  const rect=node.getBoundingClientRect();
  if(rect.width>0&&rect.height>0&&(rect.bottom<=0||rect.right<=0||rect.top>=innerHeight||rect.left>=(document.documentElement.clientWidth||innerWidth)))return false;
  return true;
 }
 const eligible=(intent,node)=>!!intent?.eligible&&intent.lifecycle===lifecycle&&intent.epoch===(epochs.get(node)||0)&&visible(node);
 const player=library.create({assets,reduced,eligible:node=>eligible(playingIntents.get(node),node)}),icons=new Set();
 function cancel(node){epochs.set(node,(epochs.get(node)||0)+1);player.stop(node);}
 const viewport='IntersectionObserver' in window?new IntersectionObserver(entries=>{
  for(const entry of entries){intersecting.set(entry.target,entry.isIntersecting);if(!entry.isIntersecting)cancel(entry.target);}
 }):null;
 function fallback(node,emoji){cancel(node);node.dataset.fallback='true';node.textContent=emoji;}
 core.setRenderer(emoji=>{
  const asset=byEmoji.get(emoji);if(!asset)return core.renderIcon(emoji);
  const node=document.createElement('span');node.className='reaction-icon fluent-reaction-icon';
  node.setAttribute('aria-hidden','true');player.render(node,asset.id);
  const image=node.querySelector('img');image.loading='lazy';image.decoding='async';
  image.addEventListener('error',()=>fallback(node,emoji));
  icons.add(node);viewport?.observe(node);return node;
 });
 // Capture the visual intent before the unchanged core starts its API request.
 // Busy clicks must not replace a previously cancelled in-flight intent.
 reader.addEventListener('click',event=>{
  const button=event.target.closest?.('.reaction-bar button');
  if(!button||button.disabled||button.closest('.reaction-bar').getAttribute('aria-busy')==='true')return;
  const node=button.querySelector('.fluent-reaction-icon');if(!node)return;
  if(!icons.has(node)){icons.add(node);viewport?.observe(node);}
  intents.set(node,{lifecycle,epoch:epochs.get(node)||0,eligible:visible(node)});
 },true);
 function stopAll(){lifecycle++;player.stopAll();}
 function cleanup(){for(const node of icons)if(!node.isConnected){cancel(node);intents.delete(node);playingIntents.delete(node);intersecting.delete(node);viewport?.unobserve(node);icons.delete(node);}}
 let cleaning=false;
 function scheduleCleanup(){if(cleaning)return;cleaning=true;queueMicrotask(()=>{cleaning=false;cleanup();});}
 // Consume only the existing component's accepted-reaction hook. Requests,
 // authorization, version barriers and counters remain owned by that component.
 new MutationObserver(records=>{
  for(const record of records){
   if(record.type==='childList'){scheduleCleanup();continue;}
   const target=record.target;
   if(target.matches('.fluent-reaction-icon')&&target.classList.contains('reaction-burst')){
    target.classList.remove('reaction-burst');target.dispatchEvent(new Event('animationend'));
    const intent=intents.get(target);intents.delete(target);
    if(eligible(intent,target)){playingIntents.set(target,intent);player.play(target,'b',true);}
   }else if(target.matches('.reaction-bar button')&&(target.disabled||target.getAttribute('aria-pressed')!=='true')){
    const icon=target.querySelector('.fluent-reaction-icon');if(icon){if(target.disabled)cancel(icon);else player.stop(icon);}
   }else if(record.attributeName==='hidden'||record.attributeName==='open'){stopAll();}
  }
 }).observe(reader,{subtree:true,childList:true,attributes:true,attributeFilter:['class','disabled','aria-pressed','hidden','open']});
 new MutationObserver(()=>{if(reduced())stopAll();}).observe(document.documentElement,{attributes:true,attributeFilter:['class']});
 system.addEventListener('change',()=>{if(reduced())stopAll();});
 window.addEventListener('gareader:preferences-changed',()=>{if(reduced())stopAll();});
 document.addEventListener('visibilitychange',()=>{if(document.hidden)stopAll();});
 document.addEventListener('close',stopAll,true);
 // Keep observers for back/forward-cache restoration, while releasing every
 // active object URL and effect as soon as this document leaves the screen.
 window.addEventListener('pagehide',stopAll);
})();
