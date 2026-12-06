'use strict';
(() => {
  const core=window.GAReader,reader=document.getElementById('reader');
  if(!core?.api||!reader)return;
  const notice=core.node('aside',undefined,'reader-activity');
  notice.id='reader-activity';notice.hidden=true;notice.setAttribute('aria-label','本文的新讨论');
  const message=core.node('span');message.id='reader-activity-message';
  message.setAttribute('role','status');message.setAttribute('aria-live','polite');
  message.setAttribute('aria-atomic','true');
  const comments=core.node('button','查看评论'),annotations=core.node('button','查看批注'),dismiss=core.node('button','收起');
  comments.id='activity-comments';annotations.id='activity-annotations';dismiss.id='activity-dismiss';
  for(const button of [comments,annotations,dismiss])button.type='button';
  notice.append(message,comments,annotations,dismiss);reader.append(notice);
  const pending={comments:0,annotations:0};
  let cursor=null,inflight=false,stopped=false;
  function paint(){
    comments.hidden=!pending.comments;annotations.hidden=!pending.annotations;
    notice.hidden=!pending.comments&&!pending.annotations;
    message.textContent=notice.hidden?'':`本文有新讨论：${[
      pending.comments?`${pending.comments} 条评论／回复`:'',
      pending.annotations?`${pending.annotations} 条批注／回复`:''
    ].filter(Boolean).join('，')}`;
  }
  async function poll(){
    if(inflight||stopped||document.hidden)return;
    inflight=true;
    try{
      const data=await core.api('activity/'+(cursor===null?'':'?since='+encodeURIComponent(cursor)));
      if(typeof data.cursor!=='string'||!/^\d+$/.test(data.cursor))return;
      if(cursor!==null){
        let added=false;
        for(const kind of ['comments','annotations'])if(Number.isSafeInteger(data[kind])&&data[kind]>0){pending[kind]+=data[kind];added=true;}
        if(added)paint();
      }
      cursor=data.cursor;
    }catch(error){
      // Retain the last successful cursor. Temporary disconnects retry on the
      // next normal tick without popups, focus changes or repeated errors.
      if([401,403,404].includes(error.status)){stopped=true;notice.hidden=true;}
    }finally{inflight=false;}
  }
  comments.addEventListener('click',async()=>{
    await core.openComments();pending.comments=0;paint();
  });
  annotations.addEventListener('click',async()=>{
    await window.GAReaderAnnotations?.refresh();
    if(document.getElementById('panel').open)document.getElementById('panel').close();
    document.getElementById('annotations-toggle').click();pending.annotations=0;paint();
  });
  dismiss.addEventListener('click',()=>{pending.comments=pending.annotations=0;paint();});
  // Native modal dialogs make the rest of the document inert. Keep this same
  // quiet status inside the open panel so it stays readable and actionable.
  const panel=document.getElementById('panel');
  panel.addEventListener('toggle',()=>{(panel.open?panel:reader).append(notice);});
  setInterval(poll,25000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll();});
  poll();
})();
