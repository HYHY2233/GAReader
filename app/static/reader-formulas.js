'use strict';
(() => {
 const reader=document.getElementById('reader'),article=document.getElementById('article');if(!reader||!article)return;
 const dialog=document.getElementById('formula-dialog'),view=document.getElementById('formula-view'),scene=document.getElementById('formula-scene'),notes=document.getElementById('formula-notes'),card=document.getElementById('formula-symbol-card'),connector=document.getElementById('formula-connector');
 const title=document.getElementById('formula-title'),scale=document.getElementById('formula-scale'),scaleLabel=document.getElementById('formula-scale-label'),help=document.getElementById('formula-help-toggle'),status=document.getElementById('formula-status');
 const originalMode=document.getElementById('formula-original-mode'),notesMode=document.getElementById('formula-notes-mode');
 const node=(tag,text)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el;};
 const upper=node('div'),lower=node('div');upper.className='formula-labels formula-labels-top';lower.className='formula-labels formula-labels-bottom';upper.hidden=lower.hidden=true;view.before(upper);view.after(lower);
 const groups=node('span'),previous=node('button','上一组'),next=node('button','下一组'),groupLabel=node('span');groups.className='formula-groups';groups.hidden=true;previous.type=next.type='button';groups.append(previous,groupLabel,next);help.after(groups);
 let opener=null,currentUnit=null,selected=null,selectedEntry=null,frame=0,matches=[],enabled=false,group=0;
 let mode='notes',mathNode=null,originalNode=null,originalImage=null,positions={},helpWasEnabled=false,viewEpoch=0,returnFocus=true;
 document.addEventListener('gareader:view',()=>viewEpoch++);
 function sourceFallback(message){
  const box=node('div');box.className='formula-source-missing';box.append(node('p',message));
  if(reader.dataset.hasPdf==='true'){
   const core=window.GAReader,sourceId=core?.manifest?.pdf_source?.id;
   const hints=core?.manifest?.units?.[currentUnit?.dataset.unit]?.source_hint||[];
   const pages=[...new Set(hints.filter(ref=>ref.source_id===sourceId&&Number.isInteger(ref.page_index)).map(ref=>ref.page_index))];
   const page=pages.length===1?pages[0]:null;
   const button=node('button','查看'+(core?.manifest?.pdf_label||'原文 PDF')+(page===null?'':' · 第 '+(page+1)+' 页'));button.type='button';
   button.addEventListener('click',async()=>{
    core.setView('pdf');const epoch=viewEpoch,isCurrent=()=>core.view==='pdf'&&epoch===viewEpoch;
    if(!isCurrent())return;returnFocus=false;dialog.close();
    if(page!==null&&window.GAReaderPDF)try{
     await window.GAReaderPDF.locate({page_index:page,precision:'page'},{isCurrent});
     const target=window.GAReaderPDF.pages.get(page)?.section;
     if(isCurrent()&&target){const top=document.querySelector('.readerbar').getBoundingClientRect().bottom;window.scrollTo({top:scrollY+target.getBoundingClientRect().top-top-8,behavior:'instant'});}
    }catch{/* PDF viewer owns its retry/error display. */}
   });box.append(button);
  }return box;
 }
 function setMode(value){
  if(mode===value){if(value==='notes'&&!enabled&&!help.hidden)toggleHelp();return;}
  positions[mode]={left:view.scrollLeft,top:view.scrollTop};
  if(mode==='notes')helpWasEnabled=enabled;if(enabled)toggleHelp();
  mode=value;selected=null;selectedEntry=null;card.hidden=true;connector.replaceChildren();view.replaceChildren(mode==='original'?originalNode:mathNode);
  originalMode.setAttribute('aria-pressed',String(mode==='original'));notesMode.setAttribute('aria-pressed',String(mode==='notes'));
  help.hidden=mode==='original'||!notes.childElementCount;
  status.textContent=mode==='original'?'原图与公式注释分别保留滚动位置，不强行对齐不同布局。':'';
  if(mode==='notes'&&helpWasEnabled&&!help.hidden)toggleHelp();
  setScale();requestAnimationFrame(()=>{view.scrollLeft=positions[mode]?.left||0;view.scrollTop=positions[mode]?.top||0;queueDraw();});
 }
 originalMode.addEventListener('click',()=>setMode('original'));notesMode.addEventListener('click',()=>setMode('notes'));
 function paintLabels(){
  upper.replaceChildren();lower.replaceChildren();upper.hidden=lower.hidden=!enabled;groups.hidden=!enabled||matches.length<=8;
  groupLabel.textContent=`${group+1} / ${Math.max(1,Math.ceil(matches.length/8))} 组`;previous.disabled=group===0;next.disabled=(group+1)*8>=matches.length;
  matches.slice(group*8,group*8+8).forEach((entry,index)=>{const button=node('button');button.type='button';button.className='formula-symbol-label';button.setAttribute('aria-label',entry.symbol+'：'+entry.row.cells[1].textContent);button.setAttribute('aria-pressed',String(entry===selectedEntry));button.append(node('strong',entry.symbol),node('span',entry.row.cells[1].childNodes[0]?.textContent||'原文未定义'));button.addEventListener('click',()=>{entry.tokens[0].scrollIntoView({block:'nearest',inline:'nearest'});choose(entry,entry.tokens[0]);});entry.button=button;(index<4?upper:lower).append(button);});
 }
 function changeGroup(step){group+=step;selected=null;selectedEntry=null;card.hidden=true;connector.replaceChildren();for(const entry of matches)for(const token of entry.tokens)token.classList.remove('formula-symbol-active');paintLabels();}
 previous.addEventListener('click',()=>changeGroup(-1));next.addEventListener('click',()=>changeGroup(1));
 function cloneClean(el){const copy=el.cloneNode(true);[copy,...copy.querySelectorAll('[id]')].forEach(n=>n.removeAttribute('id'));for(const im of [copy,...copy.querySelectorAll('img')].filter(n=>n.tagName==='IMG')){im.removeAttribute('role');im.removeAttribute('tabindex');im.removeAttribute('aria-label');}return copy;}
 function draw(){
  frame=0;connector.replaceChildren();if(!dialog.open||!enabled||!selected||!selectedEntry?.button||window.innerWidth<=600||card.hidden)return;
  const a=selected.getBoundingClientRect(),clip=view.getBoundingClientRect(),b=selectedEntry.button.getBoundingClientRect(),s=scene.getBoundingClientRect();
  if(a.width===0||a.right<clip.left||a.left>clip.right||a.bottom<clip.top||a.top>clip.bottom)return;
  connector.setAttribute('viewBox',`0 0 ${s.width} ${s.height}`);connector.setAttribute('width',s.width);connector.setAttribute('height',s.height);
  const above=b.bottom<=clip.top;
  const x=Math.max(clip.left,Math.min(clip.right,a.left+a.width/2))-s.left,y=(above?Math.max(clip.top,a.top):Math.min(clip.bottom,a.bottom))-s.top;
  const tx=b.left+b.width/2-s.left,ty=(above?b.bottom:b.top)-s.top,mid=(y+ty)/2;
  const path=document.createElementNS('http://www.w3.org/2000/svg','path');path.setAttribute('d',`M ${x} ${y} L ${x} ${mid} L ${tx} ${mid} L ${tx} ${ty}`);connector.append(path);
 }
 function queueDraw(){if(!frame)frame=requestAnimationFrame(draw);}
 function choose(entry,token){
  if(!enabled)return;selected=token;selectedEntry=entry;const wanted=Math.floor(matches.indexOf(entry)/8);if(wanted!==group||!entry.button?.isConnected){group=wanted;paintLabels();}for(const item of matches)item.button?.setAttribute('aria-pressed',String(item===entry));
  for(const match of matches)for(const element of match.tokens)element.classList.toggle('formula-symbol-active',match===entry);
  card.replaceChildren(node('strong',entry.symbol),node('p',entry.row.cells[1].childNodes[0]?.textContent||'原文未定义'),node('small',entry.row.cells[1].querySelector('.equation-note-basis')?.textContent||''),node('small','原文单位：'+entry.row.cells[2].textContent));card.hidden=false;queueDraw();
 }
 function buildMatches(){
  matches=[];const rows=[...notes.querySelectorAll('[data-equation-symbol]')],counts=new Map();
  const key=text=>text.normalize('NFC').trim();for(const row of rows){const k=key(row.dataset.equationSymbol);counts.set(k,(counts.get(k)||0)+1);}
  for(const row of rows){
   const symbol=key(row.dataset.equationSymbol);if(counts.get(symbol)!==1)continue;
   // Exact visible <mi> token only. No LaTeX guessing, OCR, composite or global-page matching.
   const tokens=[...view.querySelectorAll('math mi')].filter(el=>{
    if(el.closest('annotation,annotation-xml')||key(el.textContent)!==symbol)return false;
    // An accented/subscripted base is a different expression (p, p-bar, p_i).
    // Do not attach a bare-symbol definition to that composite by coincidence.
    for(let parent=el.parentElement;parent&&parent.localName!=='math';parent=parent.parentElement){
     if(parent.localName==='mmultiscripts')return false;
     if(['msub','msup','msubsup','mover','munder','munderover'].includes(parent.localName)&&parent.firstElementChild?.contains(el))return false;
    }
    return true;
   });
   if(!tokens.length)continue;const entry={symbol,row,tokens};matches.push(entry);
   const button=node('button','定位符号');button.type='button';button.className='formula-symbol-jump';button.setAttribute('aria-label','定位符号 '+symbol);row.cells[0].append(button);
   button.addEventListener('click',()=>{tokens[0].scrollIntoView({block:'nearest',inline:'nearest'});choose(entry,tokens[0]);tokens[0].focus({preventScroll:true});});
   for(const token of tokens){token.classList.add('formula-symbol-token');token.setAttribute('tabindex','-1');token.addEventListener('pointerenter',()=>choose(entry,token));token.addEventListener('click',()=>choose(entry,token));token.addEventListener('focus',()=>choose(entry,token));token.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();choose(entry,token);}});}
  }
 }
 function toggleHelp(){
  enabled=!enabled;notes.hidden=!enabled;help.setAttribute('aria-expanded',String(enabled));selected=null;selectedEntry=null;group=0;card.hidden=true;connector.replaceChildren();paintLabels();
  for(const entry of matches)for(const token of entry.tokens){token.setAttribute('tabindex',enabled?'0':'-1');token.classList.remove('formula-symbol-active');if(enabled){token.setAttribute('role','button');token.setAttribute('aria-label',entry.symbol+'：查看中文含义');}else{token.removeAttribute('role');token.removeAttribute('aria-label');}}
  view.classList.toggle('show-symbols',enabled);
  status.textContent=enabled?(matches.length?(window.innerWidth<=600?'点击下方符号标签查看释义；手机使用列表显示。':'点击符号或中文标签，只突出当前对应关系；不明确的符号请看符号表。'):'没有可可靠定位的符号；请查看下方说明或符号表。'):'';
 }
 function setScale(){const value=Math.min(300,Math.max(100,Number(scale.value)||100));scale.value=value;scaleLabel.textContent=value+'%';view.style.setProperty('--formula-scale',value/100);if(mode==='original'&&originalImage?.naturalWidth)originalImage.style.width=Math.round(Math.min(originalImage.naturalWidth,Math.max(160,view.clientWidth-30))*value/100)+'px';queueDraw();}
 function open(unit,button){
  opener=button;currentUnit=unit;returnFocus=true;selected=null;selectedEntry=null;enabled=false;group=0;upper.hidden=lower.hidden=groups.hidden=true;card.hidden=true;connector.replaceChildren();notes.replaceChildren();notes.hidden=true;view.replaceChildren();view.classList.remove('show-symbols');help.setAttribute('aria-expanded','false');
  const expression=unit.querySelector('.standard-equation,.equation-line,.equation-math,math')||unit.querySelector('img');if(!expression)return;
  mode='notes';positions={};helpWasEnabled=false;originalImage=null;originalMode.setAttribute('aria-pressed','false');notesMode.setAttribute('aria-pressed','true');
  const copy=cloneClean(expression),wrapper=node('div');wrapper.className='formula-enlarged';wrapper.append(copy);mathNode=wrapper;view.append(wrapper);
  const sourceNotes=[...article.querySelectorAll('.equation-help')].find(el=>el.dataset.equationFor===unit.id);
  if(sourceNotes){for(const child of sourceNotes.children)if(child.tagName!=='SUMMARY')notes.append(cloneClean(child));}
  const original=[...article.querySelectorAll('.equation-original')].find(el=>el.dataset.equationFor===unit.id),sourceImage=original?.querySelector('img')||(!unit.querySelector('math')?unit.querySelector('img'):null);
  originalNode=node('div');originalNode.className='formula-original-frame';
  if(sourceImage){
   const image=cloneClean(sourceImage);originalImage=image;originalNode.append(image);if(original?.querySelector('small'))originalNode.append(cloneClean(original.querySelector('small')));
   image.addEventListener('load',()=>{if(mode==='original'&&image===originalImage)setScale();});
   image.addEventListener('error',()=>{if(image!==originalImage)return;image.hidden=true;originalNode.append(sourceFallback('原图加载失败；可以查看原文，或重新打开后重试。'));if(mode==='original')status.textContent='原图加载失败，公式注释仍可使用。';});
  }else originalNode.append(sourceFallback('此包未提供公式原图。这里不会用重新渲染的公式代替原图。'));
  help.hidden=!sourceNotes;buildMatches();
  title.textContent='公式放大'+(unit.querySelector('.equation-number,.standard-equation>span')?.textContent?' · '+unit.querySelector('.equation-number,.standard-equation>span').textContent:'');
  status.textContent=sourceNotes?'':'此公式尚未提供中文符号说明，可添加公式批注。';scale.value=100;setScale();dialog.showModal();if(sourceNotes)toggleHelp();
 }
 function annotate(unit){const core=window.GAReader;if(!unit.dataset.unit||!window.GAReaderComposer)return;window.GAReaderComposer.open({source:{revision_id:reader.dataset.revision,created_view:core.view,source_language:'shared',kind:'object',segments:[{unit_id:unit.dataset.unit}]}});}
 const units=new Set(article.querySelectorAll('.equation'));for(const detail of article.querySelectorAll('.equation-help,.equation-original')){const unit=document.getElementById(detail.dataset.equationFor);if(unit?.querySelector('img'))units.add(unit);}
 for(const unit of units){
  if(!unit.querySelector('math,img'))continue;const tools=node('div');tools.className='formula-tools';tools.dataset.readerControl='';
  const zoom=node('button','放大公式');zoom.type='button';zoom.addEventListener('click',()=>open(unit,zoom));tools.append(zoom);
  if(unit.dataset.unit){const note=node('button','标注公式');note.type='button';note.addEventListener('click',()=>annotate(unit));tools.append(note);}unit.after(tools);
 }
 document.getElementById('formula-close').addEventListener('click',()=>dialog.close());
 document.getElementById('formula-annotate').addEventListener('click',()=>{const unit=currentUnit;returnFocus=false;dialog.close();annotate(unit);});
 scale.addEventListener('input',setScale);help.addEventListener('click',toggleHelp);view.addEventListener('scroll',queueDraw,{passive:true});window.addEventListener('resize',()=>{setScale();queueDraw();});
 if(window.ResizeObserver)new ResizeObserver(queueDraw).observe(scene);
 dialog.addEventListener('close',()=>{selected=null;originalImage=null;enabled=false;card.hidden=true;connector.replaceChildren();if(frame)cancelAnimationFrame(frame);frame=0;if(returnFocus&&!window.GAReaderComposer?.visible)opener?.focus({preventScroll:true});});
})();
