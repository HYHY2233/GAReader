'use strict';
(() => {
 const csrf=()=>document.querySelector('[name=csrfmiddlewaretoken]')?.value||document.getElementById('reader')?.dataset.csrf;
 async function create(name){const res=await fetch('/api/categories/',{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':csrf()},body:JSON.stringify({name})});const value=await res.json();if(!res.ok)throw Error(value.error||'分类未保存。');return value;}
 function bind(host,{createAllowed=true}={}){
  const status=host.querySelector('[data-category-status]'),count=host.querySelector('[data-category-count]');
  const inputs=()=>[...host.querySelectorAll('input[type=checkbox][name=categories]')];

  function paint(){count.textContent=`已选 ${inputs().filter(x=>x.checked).length} 个；0 个为未分类。`;}
  host.addEventListener('change',()=>{paint();host.dispatchEvent(new Event('input',{bubbles:true}));});
  host.closest('form')?.addEventListener('gareader:category-restored',paint);
  // Keep the existing server field-count limit even with many selected categories.
  host.closest('form')?.addEventListener('formdata',e=>{e.formData.delete('categories');e.formData.set('categories_json',JSON.stringify(inputs().filter(x=>x.checked&&!x.disabled).map(x=>Number(x.value))));});
  const button=host.querySelector('[data-create-category]'),input=host.querySelector('[data-category-new]');
  button?.addEventListener('click',async()=>{if(!createAllowed||button.disabled)return;button.disabled=true;
   try{const item=await create(input.value),existing=inputs().find(x=>x.value===String(item.id));if(existing)existing.checked=true;else{const label=document.createElement('label'),checkbox=document.createElement('input');checkbox.type='checkbox';checkbox.name='categories';checkbox.value=item.id;checkbox.checked=true;label.append(checkbox,' '+item.name);(host.querySelector('[data-category-options]')||host.querySelector('[id^=id_categories]')||host).append(label);}input.value='';paint();host.dispatchEvent(new Event('input',{bubbles:true}));status.textContent='分类已创建并选中，保存文章后生效。';}catch(e){status.textContent=e.message;}finally{button.disabled=false;}});
  input?.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();button.click();}});paint();
 }
 document.querySelectorAll('[data-category-picker]').forEach(host=>bind(host));window.GAReaderCategories={bind,create};
})();
