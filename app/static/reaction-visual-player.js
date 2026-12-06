'use strict';
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.GAReaderVisual=api;})(typeof window==='object'?window:globalThis,()=>{
 const springFrames=[{transform:'scale(.8) rotate(-7deg)',offset:0},{transform:'scale(1.5) rotate(8deg)',offset:.22},{transform:'scale(.92) rotate(-4deg)',offset:.55},{transform:'scale(1.08) rotate(2deg)',offset:.76},{transform:'scale(1) rotate(0)',offset:1}];
 const palette=['#e9b632','#ef704d','#4eaa91','#9274d2'];
 function particleVectors(small=false){return Array.from({length:12},(_,i)=>{const a=i*Math.PI*2/12-Math.PI/2,r=(small?26:76)+(i%3)*(small?4:11);return {x:Math.cos(a)*r,y:Math.sin(a)*r,color:palette[i%4],rotation:i*47};});}
 function create({assets,fetcher=fetch,reduced=()=>false,eligible=()=>true,onMetrics=()=>{},document:doc=document,URL:urls=URL,setTimer=setTimeout,clearTimer=clearTimeout,maxActive=2}){
  const items=new Map(assets.map(a=>[a.id,a])),active=new Map(),cache=new Map();let serial=0;
  const metrics={requests:0,bytes:0,active:0,particles:0,peakActive:0,peakParticles:0,plays:0,staticActions:0,objectURLs:0,failures:0};
  function report(){metrics.active=active.size;metrics.peakActive=Math.max(metrics.peakActive,metrics.active);metrics.particles=[...active.values()].reduce((sum,p)=>sum+p.particles.length,0);metrics.peakParticles=Math.max(metrics.peakParticles,metrics.particles);onMetrics({...metrics});}
  function stop(node){const p=active.get(node);if(!p)return;active.delete(node);for(const timer of p.timers)clearTimer(timer);for(const animation of p.effects)animation.cancel();for(const el of p.particles)el.remove();if(p.url){urls.revokeObjectURL(p.url);metrics.objectURLs--;}if(p.img.isConnected)p.img.src=p.asset.poster;node.classList.remove('is-playing');report();}
  function stopAll(){for(const node of [...active.keys()])stop(node);}
  function render(node,id){stop(node);const asset=items.get(id);if(!asset)throw Error('Unknown visual asset');node.dataset.asset=id;node.replaceChildren();const img=doc.createElement('img');img.alt='';img.draggable=false;img.width=160;img.height=160;img.src=asset.poster;node.append(img);return node;}
  function animate(p,mode,small){if(mode!=='b'||reduced())return;const run=(target,frames,options)=>{if(typeof target.animate!=='function')return;p.effects.push(target.animate(frames,options));};run(p.img,springFrames,{duration:640,easing:'cubic-bezier(.2,.8,.2,1)',fill:'none'});
   for(const v of particleVectors(small)){const el=doc.createElement('i');el.className='particle';el.setAttribute('aria-hidden','true');el.style.background=v.color;el.style.opacity='0';p.node.append(el);p.particles.push(el);run(el,[{transform:'translate(-50%,-50%) scale(.3)',opacity:0,offset:0},{opacity:1,offset:.12},{transform:`translate(calc(-50% + ${v.x}px),calc(-50% + ${v.y}px)) rotate(${v.rotation}deg) scale(.35)`,opacity:0,offset:1}],{duration:580,easing:'cubic-bezier(.16,.65,.3,1)',fill:'none'});}
   p.timers.push(setTimer(()=>{for(const el of p.particles)el.remove();p.particles=[];report();},620));report();
  }
  function load(path){if(!cache.has(path)){metrics.requests++;const pending=fetcher(path).then(r=>{if(!r.ok)throw Error('动画资源加载失败');return r.blob();}).then(blob=>{metrics.bytes+=blob.size;report();return blob;}).catch(e=>{cache.delete(path);throw e;});cache.set(path,pending);report();}return cache.get(path);}
  async function play(node,mode='a',small=false){stop(node);const asset=items.get(node.dataset.asset);if(!asset)return false;if(reduced()||!eligible(node)){metrics.staticActions++;report();return false;}
   while(active.size>=maxActive)stop(active.keys().next().value);
   const p={node,asset,img:node.querySelector('img'),token:++serial,timers:[],effects:[],particles:[],url:null};active.set(node,p);node.classList.add('is-playing');metrics.plays++;report();
   const path=small?asset.reaction_animation:asset.animation;
   try{const blob=path?await load(path):null;if(active.get(node)!==p||reduced()||!node.isConnected||!eligible(node)){if(active.get(node)===p)stop(node);return false;}if(blob){p.url=urls.createObjectURL(blob);metrics.objectURLs++;p.img.src=p.url;}animate(p,mode,small);p.timers.push(setTimer(()=>stop(node),Math.max(asset.duration_ms||0,mode==='b'?680:0)+60));report();return true;}
   catch(error){if(active.get(node)===p){metrics.failures++;stop(node);}return false;}
  }
  return {render,play,stop,stopAll,metrics:()=>({...metrics,active:active.size}),destroy(){stopAll();cache.clear();}};
 }
 return {create,springFrames,particleVectors};
});
