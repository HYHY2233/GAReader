'use strict';
(() => {
 const host=document.getElementById('reader-category-editor');if(!host)return;const core=window.GAReader,content=host.querySelector('[data-category-editor-content]'),status=host.querySelector('[role=status]');
 const n=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
 core.api('categories/').then(data=>{
  const summary=n('p',data.categories.length?data.categories.map(c=>c.name).join(' · '):'未分类');content.append(summary);
  let version=data.version;const overview=n('a','分类说明与操作历史');overview.href='/categories/';content.append(overview);
  if(!data.can_edit){content.append(n('p','注册账号可调整论文分类，临时身份在首次发布后不能修改。'));return;}
  const form=n('form'),picker=n('fieldset'),options=n('div');picker.dataset.categoryPicker='';options.dataset.categoryOptions='';
  picker.append(n('legend','选择分类（可多选）'));for(const c of data.choices){const label=n('label'),input=n('input');input.type='checkbox';input.name='categories';input.value=c.id;input.checked=data.categories.some(v=>v.id===c.id);label.append(input,' '+c.name);options.append(label);}picker.append(options);
  const count=n('p');count.dataset.categoryCount='';picker.append(count);const label=n('label','创建分类 '),input=n('input'),create=n('button','创建并选中');input.type='text';input.maxLength=60;input.dataset.categoryNew='';label.append(input);create.type='button';create.dataset.createCategory='';picker.append(label,create);const result=n('p');result.dataset.categoryStatus='';result.setAttribute('role','status');picker.append(result);form.append(picker);const save=n('button','保存分类');save.type='submit';form.append(save);content.append(form);window.GAReaderCategories.bind(picker);
  form.addEventListener('submit',async e=>{e.preventDefault();save.disabled=true;try{const categories=[...form.querySelectorAll('[name=categories]:checked')].map(i=>Number(i.value));const updated=await core.api('categories/','PUT',{categories,version});version=updated.version;summary.textContent=updated.categories.length?updated.categories.map(c=>c.name).join(' · '):'未分类';status.textContent='文章分类已保存。重新导入不会覆盖本次归属。';}catch(err){status.textContent=err.message;}finally{save.disabled=false;}});
 }).catch(e=>{status.textContent=e.message;});
})();
