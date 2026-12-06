'use strict';
(() => {
 const reader=document.getElementById('reader'); if(!reader)return;
 history.scrollRestoration='manual';
 const article=document.getElementById('article'), panel=document.getElementById('panel');
 const apiBase=`/api/papers/${reader.dataset.paper}/`;
 const titles={scores:'两项评分',comments:'全文评论',contents:'阅读目录',search:'文内查找',categories:'文章分类',more:'论文信息'};
 const toolbar=document.querySelector('.readerbar');
 function measureToolbar(){document.documentElement.style.setProperty('--readerbar-height',Math.ceil(toolbar.getBoundingClientRect().height)+'px');}
 measureToolbar();window.addEventListener('resize',measureToolbar);
 if(window.ResizeObserver)new ResizeObserver(measureToolbar).observe(toolbar);
 let opener=null, activeSection='';
 const $=id=>document.getElementById(id);
 const node=(tag,text,cls)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;};
 async function api(path,method='GET',data){
  let res;try{res=await fetch(apiBase+path,{method,headers:{'Content-Type':'application/json','X-CSRFToken':reader.dataset.csrf},...(data===undefined?{}:{body:JSON.stringify(data)})});}
  catch{const error=Error('无法连接网站，请恢复连接后重试。');error.network=true;throw error;}
  let result;try{result=await res.json();}catch{throw Error('请求未保存，请刷新登录状态后重试。');}
  if(!res.ok){const error=Error(result.error||'请求未保存，请稍后重试。');error.status=res.status;throw error;}return result;
 }
 window.GAReader.openComments=()=>openPanel('comments');
 function closePanel(){panel.close();if(opener)opener.focus({preventScroll:true});}
 async function openPanel(kind,button){
  if(kind==='scores'||kind==='comments'){
   // Both entry points use the one article-level form and rating state.
   // Keep feedback outside the selectable scientific article and annotations.
   opener=null;if(panel.open)panel.close();
   const target=$(kind==='scores'?'article-ratings-title':'article-comments-title');
   target.focus({preventScroll:true});target.scrollIntoView({block:'start',behavior:'instant'});
   if(kind==='scores')await loadRatings();else await loadComments();
   return;
  }
  activeSection=kind;opener=button||document.querySelector(`[data-panel="${kind}"]`);
  $('panel-title').textContent=titles[kind];
  // Both category entry points share the existing editor, draft and save handler.
  const section=kind==='categories'?'more':kind;
  panel.querySelectorAll('[data-section]').forEach(s=>s.hidden=s.dataset.section!==section);
  const categoryEditor=kind==='categories'?$('reader-category-editor'):null;
  if(categoryEditor)categoryEditor.open=true;
  if(!panel.open)panel.showModal();
  if(categoryEditor){
   const summary=categoryEditor.querySelector('summary');
   summary.focus({preventScroll:true});
   // Scroll only the dialog; leave the reader's position unchanged.
   panel.scrollTop+=summary.getBoundingClientRect().top-panel.querySelector('.panel-head').getBoundingClientRect().bottom-12;
  }
  if(kind==='search'){find();$('in-paper-search').focus();}
 }
 document.querySelectorAll('[data-panel]').forEach(b=>b.addEventListener('click',()=>openPanel(b.dataset.panel,b)));
 panel.querySelector('[data-close]').addEventListener('click',closePanel);
 $('view-original-pdf')?.addEventListener('click',()=>{if(window.GAReaderComposer?.composing)return;closePanel();window.GAReader?.setView('pdf');});
 panel.addEventListener('click',e=>{if(e.target===panel&&e.clientX<panel.getBoundingClientRect().left)closePanel();});
 panel.addEventListener('close',()=>{if(opener)opener.focus({preventScroll:true});});
 if(window.GAReader){window.GAReader.api=api;window.GAReader.node=node;}
 // Tables scroll locally even when the original markup did not provide a wrapper.
 article.querySelectorAll('table').forEach(t=>{const wrapper=node('div',undefined,'table-viewport');t.before(wrapper);wrapper.append(t);});
 // Keep the source's full front matter, collapsed by default.
 const sourceHeader=article.querySelector('main>header');
 if(sourceHeader){
  const details=node('details'), summary=node('summary','来源与译稿说明');details.append(summary);
  [...sourceHeader.children].filter(x=>!x.classList.contains('pair')).forEach(x=>details.append(x));sourceHeader.append(details);
 }
 const ammoniaMain=article.querySelector('main.paper');
 if(ammoniaMain){
  const title=ammoniaMain.firstElementChild,details=node('details');details.append(node('summary','来源与译稿说明'));
  let next=title.nextSibling;while(next&&!(next.nodeType===1&&next.classList.contains('heading-pair'))){const current=next;next=next.nextSibling;details.append(current);}
  title.after(details);
 }
 const nav=JSON.parse($('article-nav').textContent);
 for(const [kind,label] of Object.entries({sections:'章节',figures:'图片',tables:'表格',equations:'公式'})){
  const details=node('details');details.open=kind==='sections';details.append(node('summary',`${label} · ${nav[kind].length}`));
  nav[kind].forEach((item,i)=>{const a=node('a',`${kind==='sections'?'':(i+1)+'. '}${item.label}`);a.href='#'+item.id;a.addEventListener('click',event=>{
   if(window.GAReader.view!=='pdf'){closePanel();return;}
   event.preventDefault();window.GAReader.setView('both',{restore:false});
   if(window.GAReader.view==='pdf')return;
   closePanel();
   // The outline describes HTML units, not mapped PDF destinations.
   requestAnimationFrame(()=>requestAnimationFrame(()=>{
    if(window.GAReader.view==='pdf')return;
    const target=document.getElementById(item.id);if(!target)return;
    location.hash=item.id;target.scrollIntoView({block:'start',behavior:'instant'});
    window.GAReader.announce('已切换到网页正文并定位目录目标。');
   }));
  });details.append(a);});$('nav-list').append(details);
 }
 $('to-top').addEventListener('click',()=>window.scrollTo({top:0,behavior:'smooth'}));
 const imageDialog=$('image-dialog'), zoom=$('zoom-image');let zoomIndex=2;const zooms=[50,75,100,150,200];
 function applyZoom(){zoom.className='zoom-'+zooms[zoomIndex];$('zoom-label').textContent=zooms[zoomIndex]+'%';}
 article.querySelectorAll('img').forEach(im=>{im.tabIndex=0;im.setAttribute('role','button');im.setAttribute('aria-label','放大：'+im.alt);const open=()=>{opener=im;zoom.src=im.src;zoom.alt=im.alt;zoomIndex=2;applyZoom();imageDialog.showModal();};im.addEventListener('click',open);im.addEventListener('keydown',e=>{if(e.key==='Enter')open();});});
 $('zoom-in').addEventListener('click',()=>{zoomIndex=Math.min(4,zoomIndex+1);applyZoom();});
 $('zoom-out').addEventListener('click',()=>{zoomIndex=Math.max(0,zoomIndex-1);applyZoom();});
 $('image-close').addEventListener('click',()=>imageDialog.close());
 imageDialog.addEventListener('close',()=>opener?.focus({preventScroll:true}));
 let ranges=[],hit=-1,searchTimer;
 function highlight(){if(CSS.highlights){CSS.highlights.set('search-results',new Highlight(...ranges));CSS.highlights.set('search-active',new Highlight(...(hit>=0?[ranges[hit]]:[])));}}
 function find(){
  ranges=[];hit=-1;const query=$('in-paper-search').value.trim().toLocaleLowerCase();
  const pdf=window.GAReader.view==='pdf';
  if($('search-html'))$('search-html').hidden=!pdf;
  if(pdf){highlight();$('search-prev').disabled=true;$('search-next').disabled=true;$('search-status').textContent='原版 PDF 视图不支持此项网页正文查找。请切换到网页正文后查找。';return;}
  if(query){const walker=document.createTreeWalker(article,NodeFilter.SHOW_TEXT,{acceptNode:n=>n.parentElement.closest('annotation,script,style,summary,[data-reader-control]')||!n.parentElement.getClientRects().length?NodeFilter.FILTER_REJECT:NodeFilter.FILTER_ACCEPT});let text;
   while((text=walker.nextNode())){const content=text.textContent.toLocaleLowerCase();let start=0,idx;while((idx=content.indexOf(query,start))>=0){const range=new Range();range.setStart(text,idx);range.setEnd(text,idx+query.length);ranges.push(range);start=idx+query.length;if(ranges.length>=3000)break;}if(ranges.length>=3000)break;}}
  highlight();$('search-prev').disabled=!ranges.length;$('search-next').disabled=!ranges.length;
  $('search-status').textContent=query?`找到 ${ranges.length} 处${ranges.length===3000?'（最多显示 3000 处）':''}`:'范围为当前显示的网页正文；输入关键词后按 Enter 定位。';
 }
 function jump(step){if(!ranges.length)return;hit=(hit+step+ranges.length)%ranges.length;highlight();const el=ranges[hit].startContainer.parentElement;let d=el.closest('details');while(d){d.open=true;d=d.parentElement.closest('details');}closePanel();el.scrollIntoView({block:'center'});$('search-status').textContent=`第 ${hit+1} / ${ranges.length} 处`;}
 $('in-paper-search').addEventListener('input',()=>{clearTimeout(searchTimer);searchTimer=setTimeout(find,150);});
 $('in-paper-search').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();clearTimeout(searchTimer);find();jump(1);}});
 $('search-next').addEventListener('click',()=>jump(1));$('search-prev').addEventListener('click',()=>jump(-1));
 $('search-clear').addEventListener('click',()=>{$('in-paper-search').value='';find();$('in-paper-search').focus();});
 $('search-html')?.addEventListener('click',()=>{window.GAReader.setView('both');if(window.GAReader.view!=='pdf')requestAnimationFrame(()=>{find();$('in-paper-search').focus();});});
 const ratingHints={interesting:['兴趣较低','有一点启发','值得了解','很有启发','非常有意思'],importance:['背景资料','有参考价值','相关人员值得读','建议优先读','核心参考']};
 let ratingState={},ratingBusy=new Set(),ratingEpoch={interesting:0,importance:0};
 function previewStars(dim,value,preview=false){
  const row=$('rating-'+dim);
  if(!row)return;
  for(const button of row.querySelectorAll('[data-score]')){
   const filled=Number(button.dataset.score)<=value;
   button.classList.toggle('is-filled',filled);
   button.textContent=filled?'★':'☆';
  }
  row.querySelector('.star-hint').textContent=preview?`${value} 星 · ${ratingHints[dim][value-1]}`:
   value?`我的评分 ${value} 星`:'点星评分';
 }
 function paintRating(dim){
  const value=ratingState[dim];if(!value)return;
  let row=$('rating-'+dim);
  if(!row){
   const label=dim==='interesting'?'有意思':'重要性';
   row=node('div',undefined,'rating-row');
   row.id='rating-'+dim;
   const summary=node('div',undefined,'rating-summary');
   const average=node('div',undefined,'rating-average-line');
   average.append(node('strong','—','rating-average'),node('span','/ 5','rating-scale'));
   summary.append(node('h3',label),average,node('small','','rating-count'));
   const input=node('div',undefined,'rating-input');
   const buttons=node('div',undefined,'rating-buttons star-buttons');
   buttons.setAttribute('role','group');
   buttons.setAttribute('aria-label',`${label}，1—5 星`);
   ratingHints[dim].forEach((hint,index)=>{
    const score=index+1;
    const star=node('button','☆');
    star.type='button';
    star.dataset.score=score;
    star.title=`${score} 星 · ${hint}`;
    star.setAttribute('aria-label',star.title);
    star.addEventListener('click',()=>saveRating(dim,score));
    const preview=()=>{if(!ratingBusy.has(dim))previewStars(dim,score,true);};
    star.addEventListener('pointerenter',preview);
    star.addEventListener('focus',preview);
    star.addEventListener('keydown',event=>{
     const moves={ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1};
     let next;
     if(event.key in moves)next=(index+moves[event.key]+5)%5;
     else if(event.key==='Home')next=0;
     else if(event.key==='End')next=4;
     else return;
     event.preventDefault();
     buttons.children[next].focus();
    });
    buttons.append(star);
   });
   const restore=()=>previewStars(dim,ratingState[dim]?.mine||0);
   buttons.addEventListener('pointerleave',restore);
   buttons.addEventListener('focusout',event=>{if(!buttons.contains(event.relatedTarget))restore();});
   const personal=node('div',undefined,'rating-personal');
   const undo=node('button','撤回','undo');
   undo.type='button';
   undo.setAttribute('aria-label',`撤回${label}评分`);
   undo.addEventListener('click',()=>saveRating(dim,null));
   personal.append(node('small','','star-hint'),undo);
   input.append(buttons,personal);
   row.append(summary,input);
   $('rating-rows').append(row);
  }
  const average=row.querySelector('.rating-average');
  average.textContent=value.count?Number(value.average).toFixed(1):'—';
  row.querySelector('.rating-average-line').dataset.empty=String(!value.count);
  row.querySelector('.rating-scale').hidden=!value.count;
  row.querySelector('.rating-count').textContent=value.count?`${value.count} 人评分`:'暂无评分';
  average.title=value.count?`平均原值 ${value.average} / 5`:'';
  row.setAttribute('aria-busy',String(ratingBusy.has(dim)));
  row.querySelectorAll('[data-score]').forEach(b=>{const chosen=value.mine===Number(b.dataset.score);b.classList.toggle('selected',chosen);b.setAttribute('aria-pressed',String(chosen));b.setAttribute('aria-disabled',String(ratingBusy.has(dim)));});
  const undo=row.querySelector('.undo');
  if(!value.mine&&undo===document.activeElement)row.querySelector('[data-score]').focus({preventScroll:true});
  undo.hidden=!value.mine;
  undo.disabled=ratingBusy.has(dim);
  previewStars(dim,value.mine||0);
 }
 let ratingLoad=0;
 async function loadRatings(){const serial=++ratingLoad,epoch={...ratingEpoch};$('rating-refresh').disabled=true;try{const state=await api('ratings/');if(serial!==ratingLoad)return;for(const dim of Object.keys(ratingHints)){if(!ratingBusy.has(dim)&&epoch[dim]===ratingEpoch[dim]){ratingState[dim]=state[dim];paintRating(dim);}}}catch(e){if(serial===ratingLoad)$('rating-status').textContent=e.message||'加载失败，请刷新评分重试。';}finally{if(serial===ratingLoad)$('rating-refresh').disabled=false;}}
 async function saveRating(dim,value){if(ratingBusy.has(dim))return;ratingEpoch[dim]++;ratingBusy.add(dim);paintRating(dim);$('rating-status').textContent='正在保存…';try{const res=await api(`ratings/${dim}/`,value===null?'DELETE':'PUT',value===null?{}:{value});ratingState[dim]=res[dim];$('rating-status').textContent='已保存';}catch(e){$('rating-status').textContent=e.message||'连接失败，未保存。';}finally{ratingBusy.delete(dim);paintRating(dim);}}
 const commentForm=$('comment-form'),commentWrite=$('comment-write'),commentToggle=$('comment-toggle'),commentList=$('comment-list');
 const commentPreviewSize=3;
 let commentMode={parent:null,reply_to:null,edit:null,version:null},requestKey=null,requestSignature='',commentRows=[];
 let commentsExpanded=false;
 function showCommentForm(open){
  if(!open&&commentForm.contains(document.activeElement))commentWrite.focus({preventScroll:true});
  commentForm.hidden=!open;
  commentWrite.setAttribute('aria-expanded',String(open));
  commentWrite.textContent=open?'收起编辑框':'写评论';
  if(open)$('comment-body').focus();
 }
 function resetComment(){
  commentMode={parent:null,reply_to:null,edit:null,version:null};
  $('comment-body').value='';
  $('reply-state').textContent='';
  requestKey=null;
  requestSignature='';
  commentForm.querySelector('.primary').textContent='发表评论';
  showCommentForm(false);
 }
 function editComment(c,reply){
  commentMode={parent:reply?(c.parent||c.id):null,reply_to:reply?c.id:null,edit:reply?null:c.id,version:c.version};
  $('comment-body').value=reply?'':c.body;
  $('reply-state').textContent=reply?'回复 '+c.author+'：'+c.body.slice(0,100):'编辑自己的评论';
  commentForm.querySelector('.primary').textContent=reply?'发表回复':'保存修改';
  showCommentForm(true);
 }
 function paintComments(){
  const roots=[];
  const replies=new Map();
  for(const row of commentRows){
   if(row.parent){
    if(!replies.has(row.parent))replies.set(row.parent,[]);
    replies.get(row.parent).push(row);
   }else{
    roots.push(row);
   }
  }
  const ordered=roots.flatMap(row=>[row,...(replies.get(row.id)||[])]);
  const preview=new Set();
  for(const row of commentRows.filter(row=>row.body!==null).slice(-commentPreviewSize)){
   preview.add(row.id);
   if(row.parent)preview.add(row.parent);
  }
  const visiblePreview=ordered.filter(row=>preview.has(row.id));
  const collapsible=ordered.length>commentPreviewSize&&visiblePreview.length<ordered.length;
  const shown=collapsible&&!commentsExpanded?visiblePreview:ordered;
  commentToggle.hidden=!collapsible;
  commentToggle.textContent=commentsExpanded?'收起部分评论':'展开全部评论';
  commentToggle.setAttribute('aria-expanded',String(collapsible&&commentsExpanded));
  commentList.replaceChildren();
  for(const row of shown)commentList.append(paintComment(row));
  $('comment-empty').hidden=shown.length>0;
 }
 let commentLoad=0;
 async function loadComments(){
  const serial=++commentLoad,request=window.GAReaderReactions.beginRequest();
  $('comment-refresh').disabled=true;
  $('comment-load-status').textContent='正在加载评论…';
  try{
   const result=await api('comments/');
   if(serial!==commentLoad)return;
   window.GAReaderReactions.applyComments(result.comments,request);
   commentRows=result.comments;
   $('comment-count').textContent=`${result.count} 条评论与回复`;
   paintComments();
   $('comment-load-status').textContent='';
  }catch(e){
   if(serial===commentLoad)$('comment-load-status').textContent=e.message||'加载评论失败，请刷新重试。';
  }finally{
   if(serial===commentLoad)$('comment-refresh').disabled=false;
  }
 }
 function paintComment(c){
  const block=node('article',undefined,'comment'+(c.parent?' reply':''));block.dataset.id=c.id;
  const body=node('p',c.body===null?c.placeholder:c.body,'comment-body');
  block.append(node('strong',c.author),node('small',c.created_at+(c.edited?' · 已编辑':'')),body);
  if(c.conflicts?.length){const versions=node('details');versions.append(node('summary','查看并发编辑的草稿'));for(const draft of c.conflicts){
    versions.append(node('p',draft));
    if(c.can_edit){const use=node('button','选用这版草稿');use.type='button';use.addEventListener('click',async()=>{use.disabled=true;try{await api(`comments/${c.id}/`,'PATCH',{version:c.version,body:draft});await loadComments();}catch(e){$('comment-status').textContent=e.message;use.disabled=false;}});versions.append(use);}
  }block.append(versions);}
  if(c.reply_preview)block.append(node('blockquote',`回复 ${c.reply_preview.author}：${c.reply_preview.body}`,'reply-preview'));
  const announce=message=>{$('comment-status').textContent=message;};
  const reactions=window.GAReaderReactions.mountComment(c,api,announce);
  block.append(reactions.host);
  const actions=node('div',undefined,'actions');
  function action(text,fn){const b=node('button',text);b.addEventListener('click',async()=>{b.disabled=true;try{await fn();}catch(e){$('comment-status').textContent=e.message||'未保存，请稍后重试。';}finally{b.disabled=false;}});actions.append(b);}
  if(c.body!==null)action('回复',()=>editComment(c,true));
  if(c.can_edit){action('编辑',()=>editComment(c,false));action('删除',async()=>{if(!confirm('删除这条评论？已有回复会保留。'))return;await api(`comments/${c.id}/`,'DELETE',{version:c.version});await loadComments();});}
  if(c.can_hide)action(c.hidden?'恢复显示':'隐藏',async()=>{await api(`comments/${c.id}/hide/`,'POST',{hidden:!c.hidden,version:c.version});await loadComments();});
  if(reactions.trigger)window.GAReaderCommentMenu.bind(body,reactions,actions,announce);
  block.append(actions);
  return block;
 }
 commentWrite.addEventListener('click',()=>showCommentForm(commentForm.hidden));
 commentToggle.addEventListener('click',()=>{
  commentsExpanded=!commentsExpanded;
  paintComments();
  if(commentsExpanded)window.GAReaderCommentReactions?.refresh();
 });
 $('cancel-comment').addEventListener('click',resetComment);
 commentForm.addEventListener('submit',async e=>{e.preventDefault();const body=$('comment-body').value.trim();if(!body||body.length>5000)return;const button=e.target.querySelector('.primary');if(button.disabled)return;button.disabled=true;$('comment-status').textContent='正在保存…';
  try{if(commentMode.edit)await api(`comments/${commentMode.edit}/`,'PATCH',{body,version:commentMode.version});else{const signature=JSON.stringify([commentMode.parent,commentMode.reply_to,body]);if(signature!==requestSignature){requestSignature=signature;requestKey=window.GAReaderRequestId();}await api('comments/','POST',{body,parent:commentMode.parent,reply_to:commentMode.reply_to||null,request_key:requestKey});}resetComment();$('comment-status').textContent='已保存';await loadComments();}catch(err){$('comment-status').textContent=err.message||'连接失败，未保存。可重试，不会重复发布。';}finally{button.disabled=false;}});
 document.addEventListener('gareader:view',find);
 $('rating-refresh').addEventListener('click',loadRatings);$('comment-refresh').addEventListener('click',loadComments);
 const nearbyFeedback=new Map([[$('article-comments'),loadComments],[$('article-ratings'),loadRatings]]);
 if(window.IntersectionObserver){
  const observer=new IntersectionObserver(entries=>{
   for(const entry of entries){
    if(!entry.isIntersecting)continue;
    observer.unobserve(entry.target);
    nearbyFeedback.get(entry.target)();
   }
  },{rootMargin:'300px'});
  for(const section of nearbyFeedback.keys())observer.observe(section);
 }else{
  const loadNearby=()=>{
   for(const [section,load] of nearbyFeedback){
    const rect=section.getBoundingClientRect();
    if(rect.height&&rect.top<innerHeight+300&&rect.bottom>0){nearbyFeedback.delete(section);load();}
   }
   if(!nearbyFeedback.size)window.removeEventListener('scroll',loadNearby);
  };
  window.addEventListener('scroll',loadNearby,{passive:true});
  loadNearby();
 }
 window.addEventListener('load',()=>{if(location.hash==='#comments')openPanel('comments');else if(location.hash==='#scores')openPanel('scores');});
})();
