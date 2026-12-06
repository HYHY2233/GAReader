'use strict';
(() => {
 const root=document.getElementById('reader-tag-editor');if(!root)return;
 const core=window.GAReader,list=root.querySelector('[data-reader-tags]'),input=root.querySelector('input'),status=root.querySelector('[role=status]'),candidates=root.querySelector('[data-tag-candidates]');
 const n=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};let busy=false;
 function paint(data){list.replaceChildren();for(const t of data.tags){const b=n('button',`${t.name} ×`);b.type='button';b.setAttribute('aria-label',`移除标签 ${t.name}`);b.addEventListener('click',()=>change({action:'remove',tag_id:t.id}));list.append(b);}
  document.querySelectorAll('.paper-tags').forEach(h=>{h.replaceChildren();for(const t of data.tags){const s=n('span',t.name+(t.active?'':'（已停用）'));s.className='paper-tag';h.append(s);}if(!data.tags.length)h.append(n('span','尚未补充标签'));});
  candidates.replaceChildren();for(const t of data.candidates){const b=n('button',t.name);b.type='button';b.title=`${{object:'对象',method:'方法',theme:'主题'}[t.kind]} · ${t.aliases.join(' / ')}`;b.addEventListener('click',()=>change({action:'add',name:t.id}));candidates.append(b);}}
 async function change(data){if(busy)return;busy=true;root.setAttribute('aria-busy','true');try{paint(await core.api('tags/','POST',data));input.value='';status.textContent='标签已保存，重新导入会保留手动修改。';}catch(e){status.textContent=e.message||'未保存，请重试。';}finally{busy=false;root.removeAttribute('aria-busy');}}
 root.querySelector('form').addEventListener('submit',e=>{e.preventDefault();change({action:'add',name:input.value});});core.api('tags/').then(paint).catch(e=>{status.textContent=e.message;});
})();
