'use strict';
(() => {
 const core=window.GAReader,section=document.getElementById('article-comments'),list=document.getElementById('comment-list');
 if(!core?.api||!section||!list)return;
 let busy=false,stopped=false;
 const visible=()=>{const r=section.getBoundingClientRect();return !document.hidden&&r.bottom>0&&r.top<innerHeight&&!document.querySelector('dialog:modal');};
 async function refresh(){
  if(busy||stopped||!visible())return;busy=true;
  try{
   const ids=[...new Set([...list.querySelectorAll('.comment[data-id]')].map(el=>Number(el.dataset.id)).filter(Number.isSafeInteger))];
   for(let offset=0;offset<ids.length&&visible();offset+=200){
    const request=window.GAReaderReactions.beginRequest();
    const result=await core.api('comments/reactions/?ids='+ids.slice(offset,offset+200).join(','));
    if(visible())window.GAReaderReactions.applyStates(result.states,request);
   }
  }catch(error){if([401,403,404].includes(error.status))stopped=true;}
  finally{busy=false;}
 }
 setInterval(refresh,25000);
 if(window.IntersectionObserver)new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting))refresh();}).observe(section);
 document.addEventListener('visibilitychange',refresh);
 window.GAReaderCommentReactions={refresh,intervalMs:25000};
})();
