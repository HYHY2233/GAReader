'use strict';
(() => {
  const copy=document.querySelector('[data-copy-start]');
  copy?.addEventListener('click',async()=>{
    const input=document.getElementById('task-start'), status=document.querySelector('[data-copy-status]');
    try {await navigator.clipboard.writeText(input.value);status.textContent='提示词已复制。';}
    catch {input.hidden=false;input.focus();input.select();status.textContent='请复制已选中的提示词。';}
  });
  for(const form of document.querySelectorAll('[data-package-form]')){
    form.addEventListener('submit',()=>{
      if(form.hasAttribute('data-batch-submit')&&window.GAReaderBatchEnabled)return;
      form.querySelector('[data-package-status]').textContent=form.dataset.busyText;
      for(const button of form.querySelectorAll('button[type="submit"], button:not([type])'))button.disabled=true;
      form.setAttribute('aria-busy','true');
    });
  }
  window.addEventListener('pageshow',()=>{
    for(const form of document.querySelectorAll('[data-package-form]')){
      form.removeAttribute('aria-busy');
      form.querySelector('[data-package-status]').textContent='';
      form.querySelectorAll('button').forEach(button=>button.disabled=false);
    }
  });
  for(const zone of document.querySelectorAll('[data-drop-zone]')){
    const input=zone.querySelector('input[type=file]');
    zone.addEventListener('dragover',event=>{event.preventDefault();zone.classList.add('drag-over');});
    zone.addEventListener('dragleave',()=>zone.classList.remove('drag-over'));
    zone.addEventListener('drop',event=>{
      event.preventDefault();zone.classList.remove('drag-over');
      const status=zone.closest('form').querySelector('[data-package-status]');
      if(!event.dataTransfer.files.length)return;
      if(event.dataTransfer.files.length>(input.multiple?5:1)){
        status.textContent=input.multiple?'每次最多选择 5 份文件。':'请选择一份文件。';
        return;
      }
      input.files=event.dataTransfer.files;
      status.textContent='';
    });
  }
})();

(() => {
 const form=document.querySelector('[data-metadata-draft]');
 if(form){const key=`gareader:metadata:${document.body.dataset.readerInstance}:${document.body.dataset.readerUser}:${location.pathname}`;
  const fields=()=>[...form.elements].filter(e=>e.name&&!['csrfmiddlewaretoken','confirm'].includes(e.name)&&e.type!=='submit');
  try{const draft=JSON.parse(localStorage.getItem(key)||'null');if(draft)for(const e of fields()){if(!(e.name in draft))continue;if(e.type==='checkbox'||e.type==='radio')e.checked=draft[e.name].includes(e.value);else if(e.multiple)[...e.options].forEach(o=>o.selected=draft[e.name].includes(o.value));else e.value=draft[e.name][0]||'';}for(const e of fields())if(e.tagName==='SELECT')e.dispatchEvent(new Event('change',{bubbles:true}));form.dispatchEvent(new Event('gareader:category-restored'));}catch{}
  form.addEventListener('input',()=>{const data={};for(const e of fields()){if(e.type==='checkbox'||e.type==='radio'){data[e.name]||=[];if(e.checked)data[e.name].push(e.value);}else data[e.name]=e.multiple?[...e.selectedOptions].map(o=>o.value):[e.value];}try{localStorage.setItem(key,JSON.stringify(data));}catch{}});
 }
 document.querySelector('[data-review-errors]')?.focus();
})();
