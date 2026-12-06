'use strict';
(() => {
 window.GAReaderBatchEnabled=true;
 const active=new Set(['uploading','receiving','queued','running','cancelling']);
 const csrf=()=>document.querySelector('[name=csrfmiddlewaretoken]')?.value||document.cookie.split('; ').find(v=>v.startsWith('pl_csrf_'))?.split('=').slice(1).join('=')||'';
 const n=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
 async function api(url,body){const r=await fetch(url,{method:body===undefined?'GET':'POST',headers:body===undefined?{}:{'Content-Type':'application/json','X-CSRFToken':csrf()},body:body===undefined?undefined:JSON.stringify(body)});let d;try{d=await r.json();}catch{throw Error('状态未能读取，请刷新或重新登录。');}if(!r.ok)throw Error(d.error||'操作未完成。');return d;}
 const statusText={uploading:'等待上传',receiving:'接收文件',queued:'等待处理',running:'处理中',cancelling:'正在取消，等待当前解析安全结束',cancelled:'已取消',interrupted:'服务重启后待恢复',completed:'已完成',partial:'部分完成',failed:'未完成',pending:'等待处理',ready:'检查通过',published:'已发布'};
 const storageKey=kind=>`gareader:batch:${document.body.dataset.readerInstance}:${document.body.dataset.readerUser}:${kind}`;
 const controls=(form,busy)=>{form.setAttribute('aria-busy',String(busy));for(const b of form.querySelectorAll('button:not([type=button]),select[name=document_type]'))b.disabled=busy;};
 for(const form of document.querySelectorAll('[data-batch-submit]')){
  const input=form.querySelector('input[type=file][name=source],input[type=file][name=result]');if(!input)continue;
  const kind=input.name==='source'?'task':'result',status=form.querySelector('[data-package-status]');let busy=false,xhr=null,current=null;
  const box=n('div');box.className='batch-upload-progress';box.hidden=true;const bar=n('progress'),text=n('p'),cancel=n('button','取消'),link=n('a','查看进度与结果 →');bar.max=100;bar.value=0;bar.setAttribute('aria-label','上传与处理进度');text.setAttribute('role','status');cancel.type='button';link.className='button';link.hidden=true;box.append(bar,text,cancel,link);form.append(box);
  cancel.addEventListener('click',async()=>{if(!current)return;cancel.disabled=true;try{const d=await api(`/batches/${current}/cancel/`,{});xhr?.abort();text.textContent=statusText[d.state];controls(form,false);busy=false;}catch(e){text.textContent=e.message;}finally{cancel.disabled=false;}});
  form.addEventListener('submit',async event=>{event.preventDefault();if(busy)return;const files=[...input.files];if(!files.length)return;
   const per=kind==='task'?150:files.length===1?400:200;if(files.length>5||files.some(f=>f.size===0||f.size>per*1024**2)||files.reduce((a,f)=>a+f.size,0)>400*1024**2){status.textContent='每批最多5篇、合计400 MiB；原文单篇150 MiB，结果单篇200 MiB。';return;}
   busy=true;controls(form,true);box.hidden=false;bar.value=0;text.textContent='创建批次…';status.textContent='';
   try{const retry=form.querySelector('[name=retry]')?.value,documentType=form.querySelector('[name=document_type]')?.value||'paper';const job=await api('/batches/',{kind,...(kind==='task'?{document_type:documentType}:{material_type:form.querySelector('[name=material_type]')?.value || undefined}),files:files.map(f=>({name:f.name,size:f.size})),client_key:window.GAReaderRequestId(),...(retry?{retry}: {})});current=job.id;try{localStorage.setItem(storageKey(kind),job.id);}catch{}link.href=job.url;link.hidden=false;
    const data=new FormData();for(const file of files)data.append('files',file);xhr=new XMLHttpRequest();xhr.open('POST',`/batches/${job.id}/upload/`);xhr.setRequestHeader('X-CSRFToken',csrf());
    const upload=new Promise((resolve,reject)=>{xhr.onload=()=>{let value;try{value=JSON.parse(xhr.responseText);}catch{return reject(Error('上传状态未确认，请查看批次。'));}if(xhr.status>=200&&xhr.status<300)resolve(value);else reject(Error(value.error||'上传未完成。'));};xhr.onerror=()=>reject(Error('连接中断，上传状态未确认；请查看批次。'));xhr.onabort=()=>reject(Error('上传已停止，请查看批次状态。'));});
    xhr.send(data);
    const poll=async()=>{try{const d=await api(`/batches/${job.id}/status/`);if(!busy)return;bar.value=d.state==='uploading'||d.state==='receiving'?d.upload_percent:d.percent;text.textContent=(d.state==='uploading'||d.state==='receiving'?`接收文件 ${d.upload_percent}%`:`处理批次 ${d.percent}%`)+' · '+statusText[d.state];}catch(e){text.textContent=e.message;}if(busy)setTimeout(poll,900);};poll();
    const done=await upload;busy=false;location.assign(done.url + '?continue=1');
   }catch(e){busy=false;controls(form,false);text.textContent=e.message;}
  });
 }
 const host = document.querySelector('[data-batch-detail]');
 if (!host) return;

 const id = host.dataset.batchId;
 const list = host.querySelector('[data-batch-items]');
 const summary = host.querySelector('[data-batch-summary]');
 const total = host.querySelector('[data-batch-total]');
 const message = host.querySelector('[data-batch-message]');
 const cancel = host.querySelector('[data-batch-cancel]');
 const retry = host.querySelector('[data-batch-retry]');
 const download = host.querySelector('[data-batch-download]');
 const reupload = host.querySelector('[data-batch-reupload]');
 const continueOnCompletion = new URLSearchParams(location.search).has('continue');
 const rows = new Map();
 let state = JSON.parse(document.getElementById('batch-state').textContent);
 let timer = null;
 let epoch = 0;

 function addLink(container, text, url, primary = false) {
  const link = n('a', text);
  link.href = url;
  link.className = primary ? 'button primary' : 'button';
  container.append(link);
 }

 function paint(data) {
  if (state.revision && data.revision && data.revision < state.revision) return;
  state = data;
  if (continueOnCompletion && data.continue_url && !document.hidden) {
   location.replace(data.continue_url);
   return;
  }

  const ready = data.items.filter(item => item.state === 'ready' && item.url).length;
  const published = data.items.filter(item => item.state === 'published').length;
  const receiving = data.state === 'uploading' || data.state === 'receiving';
  const progress = receiving ? data.upload_percent : data.percent;
  summary.textContent = data.kind === 'result' && !receiving
   ? `${statusText[data.state]} · ${ready} 份待核对 · ${published} 份已发布 · ${progress}%`
   : `${statusText[data.state]} · ${ready}/${data.items.length} 份完成 · ${progress}%`;
  total.value = progress;
  message.textContent = data.message;
  cancel.hidden = !active.has(data.state);
  cancel.disabled = data.cancel_requested;
  retry.hidden = !data.retry_available;
  download.hidden = !data.download_url;
  if (data.download_url) download.href = data.download_url;
  reupload.hidden = active.has(data.state) ||
   !data.items.some(item => ['failed', 'cancelled', 'pending', 'ready'].includes(item.state) && !item.url);
  reupload.href = data.reupload_url;

  const itemIds = new Set(data.items.map(item => item.id));
  for (const [itemId, row] of rows) {
   if (!itemIds.has(itemId)) {
    row.card.remove();
    rows.delete(itemId);
   }
  }

  for (const item of data.items) {
   let row = rows.get(item.id);
   if (!row) {
    const card = n('section');
    card.className = 'batch-item';
    const title = n('h2'), status = n('p'), bar = n('progress');
    const error = n('p'), links = n('div');
    error.className = 'error';
    links.className = 'batch-actions';
    bar.max = 100;
    bar.setAttribute('aria-label', '本份处理进度');
    card.append(title, status, bar, error, links);
    list.append(card);
    row = {card, title, status, bar, error, links};
    rows.set(item.id, row);
   }
   let label = statusText[item.state];
   if (data.kind === 'result' && item.state === 'ready') {
    label = !item.url ? '预览已失效，请重新上传' : item.reference_review ? '检查完成，参考文献待核对' : '检查通过，待核对正文';
   }
   row.title.textContent = item.title || item.name;
   row.status.textContent = item.title && item.title !== item.name ? `${label} · ${item.name}` : label;
   if (item.state === 'running') {
    row.status.textContent += ` · ${item.stage}` + (item.stage_total ? ` ${item.stage_done}/${item.stage_total}` : '');
   }
   row.bar.hidden = !active.has(data.state);
   row.bar.value = item.percent;
   row.error.textContent = item.error || item.publish_error;
   row.error.hidden = !row.error.textContent;

   const linksKey = [item.state, item.url, item.repair_url, item.download_url].join('|');
   if (row.links.dataset.key !== linksKey) {
    row.links.replaceChildren();
    row.links.dataset.key = linksKey;
    if (item.url) {
     const action = item.state === 'published' ? '打开资料'
      : item.state === 'failed' ? (item.repair_url ? '查看错误并重新上传' : '查看失败原因')
      : data.kind === 'task' ? '查看任务与提示词' : '预览并核对';
     addLink(row.links, action, item.url, item.state === 'ready' && data.kind === 'result');
    }
    if (item.repair_url) addLink(row.links, '下载修复包', item.repair_url);
    if (item.download_url) addLink(row.links, '下载本份任务包', item.download_url);
   }
  }
 }

 async function poll() {
  clearTimeout(timer);
  if (document.hidden) return;
  const ticket = epoch;
  try {
   const data = await api(`/batches/${id}/status/`);
   if (ticket === epoch) paint(data);
  } catch (error) {
   if (ticket === epoch) message.textContent = error.message;
  }
  if (ticket === epoch && active.has(state.state)) timer = setTimeout(poll, 1000);
 }

 async function act(action, button) {
  epoch++;
  clearTimeout(timer);
  button.disabled = true;
  try {
   paint(await api(`/batches/${id}/${action}/`, {}));
  } catch (error) {
   message.textContent = error.message;
  } finally {
   button.disabled = action === 'cancel' && state.cancel_requested;
   if (active.has(state.state)) timer = setTimeout(poll, 1000);
  }
 }
 cancel.addEventListener('click', () => act('cancel', cancel));
 retry.addEventListener('click', () => act('retry', retry));
 document.addEventListener('visibilitychange', () => {
  if (document.hidden) clearTimeout(timer);
  else poll();
 });
 paint(state);
 if (active.has(state.state)) poll();
})();

