const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'test-runs/v5/workflow-01');
const credentials=JSON.parse(fs.readFileSync(path.join(data,'browser-credentials.json'),'utf8'));
const fixture=JSON.parse(fs.readFileSync(path.join(data,'regression-fixtures.json'),'utf8'));
const base='http://127.0.0.1:8075',out=path.join(root,'evidence/v5/regression');
fs.mkdirSync(out,{recursive:true});
const report={time:new Date().toISOString(),checks:[],layout:[],errors:[],downloads:[]};
let browser,context,page;
const settle=()=>page.evaluate(async()=>{await document.fonts.ready;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));});
async function check(name,fn){
  try{report.checks.push({name,status:'PASS',details:await fn()});console.log('PASS '+name);}
  catch(error){report.checks.push({name,status:'FAIL',error:error.stack});await page.screenshot({path:path.join(out,'failure.png')});throw error;}
}
async function read(id,view='both'){
  await page.goto(`${base}/papers/${id}/?view=${view}`);await page.evaluate(()=>GAReader.ready);
  await page.evaluate(()=>GAReaderAnnotations.refresh({full:true}));await settle();
}
async function view(name){
  await page.locator(`button[data-view="${name}"]`).click();
  await page.evaluate(()=>GAReaderAnnotations.refresh({full:true}));await settle();
}
async function locate(id,segment=null){
  await page.evaluate(async([id,segment])=>GAReaderAnnotations.locate(GAReaderAnnotations.notes.get(id),{segment}),[id,segment]);await settle();
}
async function create(source,body){
  return page.evaluate(async({source,body})=>{
    const old=[...GAReaderAnnotations.notes.values()].find(n=>n.body===body||n.body===body+' (edited)');
    if(old)return old.id;
    const result=await GAReader.api('annotations/','POST',{source,body,request_key:crypto.randomUUID()});
    await GAReaderAnnotations.refresh({full:true});return result.id;
  },{source,body});
}
async function login(){
  const h=await(await page.request.get(base+'/healthz/')).json();assert.equal(h.instance,credentials.instance);report.build=h.build;
  await page.goto(base+'/account/login/');await page.locator('[name=username]').fill(credentials.username);
  await page.locator('[name=password]').fill(credentials.password);
  await Promise.all([page.waitForURL(base+'/'),page.getByRole('button',{name:'登录',exact:true}).click()]);
}
async function main(){
  browser=await chromium.launch({channel:'msedge',headless:true});report.browser=browser.version();
  context=await browser.newContext({viewport:{width:1366,height:900},reducedMotion:'reduce'});
  await context.route('**/*',route=>route.request().url().startsWith(base)||/^(data:|blob:)/.test(route.request().url())?route.continue():route.abort());
  page=await context.newPage();page.on('pageerror',e=>report.errors.push(e.message));
  page.on('download',d=>report.downloads.push(d.suggestedFilename()));await login();
  await check('Complete English translated and Arabic RTL specimens render real source languages',async()=>{
    const details=[];
    for(const key of ['translated','rtl']){
      await read(fixture.extras[key].paper);
      const result=await page.evaluate(()=>({
        sourceLanguage:GAReader.manifest.source_language,views:GAReader.manifest.view_languages,
        labels:[...document.querySelectorAll('.view-switch button')].map(e=>e.textContent),
        sources:[...document.querySelectorAll('#article .en[data-representation]')].map(e=>({lang:e.lang,direction:getComputedStyle(e).direction,text:e.textContent})),
        count:document.querySelectorAll('#article .standard-unit').length,
      }));
      assert.ok(result.count>=2);
      if(key==='rtl'){
        assert.equal(result.sourceLanguage,'ar');assert.ok(result.labels.some(t=>t.includes('阿拉伯')));
        assert.ok(result.sources.length>0&&result.sources.every(e=>e.lang==='ar'&&e.direction==='rtl'));
        const id=await page.evaluate(async()=>{
          const rep=Object.values(GAReader.manifest.representations).find(r=>r.language==='ar'&&r.text.length>12);
          const response=await GAReader.api('annotations/','POST',{body:'v5 Arabic actual language anchor',request_key:crypto.randomUUID(),source:{
            revision_id:GAReader.manifest.revision_id,created_view:'en',source_language:'ar',kind:'text',segments:[{
              unit_id:rep.unit_id,representation_id:rep.id,start:0,end:12,quote:[...rep.text].slice(0,12).join(''),text_hash:rep.text_hash,normalization_version:GAReader.manifest.normalization_version}]}});
          await GAReaderAnnotations.refresh({full:true});return response.id;
        });
        await view('zh');
        const plan=await page.evaluate(id=>GAReaderGeometry.plan(GAReaderAnnotations.notes.get(id)).map(p=>p.precision),id);
        assert.deepEqual(plan,['block']);
        await view('en');await locate(id);
        await page.screenshot({path:path.join(out,'rtl-source.png')});
      }
      details.push({key,...result});
    }
    return details;
  });
  let mixedId,crossId,pageId;
  await check('Real two-paragraph source retains independent exact and block PDF fragments',async()=>{
    await read(fixture.mixed.paper,'en');
    mixedId=await create(fixture.mixed.source,'v5 regression real mixed source');
    const before=await page.evaluate(id=>GAReaderGeometry.plan(GAReaderAnnotations.notes.get(id)).map(t=>({segment:t.source_segment_index,precision:t.precision})),mixedId);
    assert.equal(before.length,2);assert.ok(before.every(t=>t.precision==='exact'));
    await view('pdf');await page.evaluate(()=>GAReaderPDF.load());
    const after=await page.evaluate(id=>GAReaderGeometry.plan(GAReaderAnnotations.notes.get(id)).map(t=>({segment:t.source_segment_index,precision:t.precision})),mixedId);
    assert.equal(new Set(after.map(t=>t.segment)).size,2);assert.ok(after.some(t=>t.precision==='exact'));assert.ok(after.some(t=>t.precision==='block'));
    for(const segment of [0,1]){
      await locate(mixedId,segment);
      const drawn=await page.evaluate(([id,segment])=>GAReaderGeometry.targets.filter(t=>t.thread_id===id&&t.source_segment_index===segment).map(t=>t.rects.length),[mixedId,segment]);
      assert.ok(drawn.length&&drawn.some(n=>n>0));
    }
    await page.screenshot({path:path.join(out,'mixed-source-pdf.png')});
    return {before,after};
  });
  await check('PDF text across two actual pages preserves both source segments and page boundaries',async()=>{
    await read(fixture.cross_page.paper,'pdf');await page.evaluate(()=>GAReaderPDF.load());
    crossId=await create(fixture.cross_page.source,'v5 regression two-page PDF');
    const plan=await page.evaluate(id=>GAReaderGeometry.plan(GAReaderAnnotations.notes.get(id)).map(t=>({segment:t.source_segment_index,page:t.projection.page_index,precision:t.precision})),crossId);
    assert.equal(new Set(plan.map(t=>t.segment)).size,2);assert.ok(plan.every(t=>t.precision==='exact'));
    for(const index of [0,1]){
      await locate(crossId,index);
      const inside=await page.evaluate(([id,index])=>GAReaderGeometry.targets.filter(t=>t.thread_id===id&&t.source_segment_index===index).map(t=>{
        const bounds=GAReaderPDF.pages.get(t.projection.page_index).surface.getBoundingClientRect();
        return t.rects.length>0&&t.rects.every(r=>r.top>=bounds.top-2&&r.bottom<=bounds.bottom+2);
      }),[crossId,index]);
      assert.ok(inside.length&&inside.every(Boolean));
    }
    return plan;
  });
  await check('Scanned PDF stays page-only, unmapped HTML stays honest, no reading download',async()=>{
    await read(fixture.extras.scan.paper,'pdf');await page.evaluate(()=>GAReaderPDF.load());
    const downloads=report.downloads.length;
    pageId=await page.evaluate(async()=>{
      const r=await GAReader.api('annotations/','POST',{body:'v5 regression page only',request_key:crypto.randomUUID(),source:{
        revision_id:GAReader.manifest.revision_id,created_view:'pdf',source_language:'und',kind:'pdf_page',pdf_sha256:GAReader.manifest.pdf_sha256,coordinate_system:'pdf-user-space',segments:[{page_index:1}]}});
      await GAReaderAnnotations.refresh({full:true});return r.id;
    });
    await locate(pageId);
    assert.deepEqual(await page.evaluate(id=>GAReaderGeometry.plan(GAReaderAnnotations.notes.get(id)).map(t=>t.precision),pageId),['page']);
    await view('zh');
    assert.deepEqual(await page.evaluate(id=>GAReaderGeometry.plan(GAReaderAnnotations.notes.get(id)).map(t=>t.precision),pageId),['unmapped']);
    await page.locator('#annotations-toggle').click();
    await page.locator(`#annotation-list [data-thread="${pageId}"]`).getByText('当前定位：当前视图未定位',{exact:true}).waitFor();
    await page.locator('#annotations-close').click();
    assert.equal(report.downloads.length,downloads);
  });
  await check('Old-revision source navigation changes only revision and selected thread, then restores reading position',async()=>{
    const f=fixture.old_revision;
    await read(f.paper,'zh');await locate(f.thread);
    const card=page.locator(`.annotation-card[data-thread="${f.thread}"]:visible`);
    await card.getByRole('heading',{name:/来自旧修订/}).waitFor();
    const before=await page.evaluate(()=>GAReaderNavigation.capture());
    await card.locator('.source-object').first().click();
    await page.waitForURL(`**/revisions/${f.old_revision}/?**`);
    await page.evaluate(()=>GAReader.ready);await page.waitForFunction(()=>!document.getElementById('source-return').hidden);
    assert.equal(await page.locator('#annotation-overview').isVisible(),false);
    await page.locator('#source-return').click();
    await page.waitForURL(base+'/papers/'+f.paper+'/?view=zh');
    await page.evaluate(()=>GAReader.ready);await page.waitForFunction(()=>document.getElementById('source-return').hidden);await settle();
    const after=await page.evaluate(()=>GAReaderNavigation.capture());
    assert.equal(after.revision,before.revision);assert.equal(after.position.view,before.position.view);
    assert.equal(after.position.unit_id,before.position.unit_id);
    return {beforeRevision:before.revision,sourceRevision:f.old_revision,afterRevision:after.revision,unit:after.position.unit_id};
  });
  await check('Reply/edit/save/polling do not open overview; IME and collapsed drafts preserve text',async()=>{
    await read(fixture.mixed.paper,'en');await locate(mixedId);
    const card=()=>page.locator(`.annotation-card[data-thread="${mixedId}"]:visible`);
    await card().getByRole('button',{name:'回复',exact:true}).click();
    await page.locator('#annotation-body').fill('v5 输入法草稿与轮询核对');
    await page.locator('#annotation-body').dispatchEvent('compositionstart');
    await page.locator('#annotation-body').press('Control+Enter');
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('#annotation-composer').isVisible(),true);
    assert.equal(await page.locator('#annotation-body').inputValue(),'v5 输入法草稿与轮询核对');
    await page.locator('#annotation-body').dispatchEvent('compositionend');
    const poll=await page.waitForResponse(r=>r.request().method()==='GET'&&r.url().includes('/annotations/?')&&r.url().includes('since='),{timeout:35000});
    assert.equal(poll.status(),200);assert.equal(await page.locator('#annotation-overview').isVisible(),false);
    assert.equal(await page.locator('#annotation-body').inputValue(),'v5 输入法草稿与轮询核对');
    await page.locator('#composer-close').click();await page.locator('#continue-draft').click();
    assert.equal(await page.locator('#annotation-body').inputValue(),'v5 输入法草稿与轮询核对');
    const saved=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/comments/'));
    await page.locator('#annotation-save').click();assert.equal((await saved).status(),201);
    await page.waitForFunction(()=>!GAReaderComposer.visible);await locate(mixedId);
    await card().locator(`[data-action="edit-${mixedId}"]`).click();
    await page.locator('#annotation-body').fill('v5 regression real mixed source (edited)');
    await page.locator('#annotation-save').click();await page.waitForFunction(()=>!GAReaderComposer.visible);
    assert.equal(await page.locator('#annotation-overview').isVisible(),false);
    await page.evaluate(()=>GAReaderAnnotations.setInline(false));
    await locate(mixedId,0);
    assert.equal(await page.evaluate(()=>GAReader.settings.inline),false);
    assert.ok(await page.evaluate(()=>CSS.highlights.get('annotation-focus')?.size>0));
    await page.locator('#focus-clear').click();await settle();
    assert.equal(await page.locator('.annotation-marker').count(),0);
    assert.equal(await page.evaluate(()=>CSS.highlights.get('annotation-focus')?.size||0),0);
    await view('zh');assert.equal(await page.evaluate(()=>GAReader.settings.inline),false);
    await page.evaluate(()=>GAReaderAnnotations.setInline(true));
    return {pollStatus:poll.status(),draftPreserved:true,imeGuard:true};
  });
  await check('Legacy reader layouts keep one local card across 144 real viewport/font/theme/view combinations',async()=>{
    await read(fixture.groups.paper,'both');
    const direct=await page.evaluate(()=>[...GAReaderAnnotations.notes.values()].find(n=>n.body==='v5 mixed fixture 0')?.id);
    assert.ok(direct,'Prior real-browser mixed fixture required');
    for(const width of [366,390,768,1366,1440,1920]){
      await page.setViewportSize({width,height:900});
      for(const font of [12,19,32,40])for(const theme of ['light','dark'])for(const name of ['both','zh','en']){
        await page.locator('#font-size').fill(String(font));await page.locator('#font-size').dispatchEvent('change');
        await page.locator('#theme').selectOption(theme);await view(name);await locate(direct);
        const m=await page.evaluate(id=>{
          const cards=[...document.querySelectorAll('.annotation-card')].filter(el=>el.getClientRects().length);
          const plan=GAReaderGeometry.plan(GAReaderAnnotations.notes.get(id)),range=GAReaderGeometry.rangeFor(plan[0].projection);
          const selection=range?[...range.getClientRects()].find(r=>r.bottom>document.querySelector('.readerbar').getBoundingClientRect().bottom&&r.top<innerHeight):null;
          const overlap=selection&&cards.some(c=>{const r=c.getBoundingClientRect();return r.left<selection.right&&r.right>selection.left&&r.top<selection.bottom&&r.bottom>selection.top;});
          return {width:innerWidth,scrollWidth:document.documentElement.scrollWidth,cards:cards.length,overlap:!!overlap,
            plans:plan.map(t=>t.precision),reducedMotion:matchMedia('(prefers-reduced-motion: reduce)').matches};
        },direct);
        assert.ok(m.scrollWidth<=width+2,JSON.stringify({width,font,theme,name,m}));assert.equal(m.cards,1);assert.equal(m.overlap,false,JSON.stringify({width,font,theme,name,m}));
        assert.deepEqual(m.plans,[name==='en'?'block':'exact']);
        report.layout.push({width,font,theme,view:name,...m});
        if([390,1366].includes(width)&&font===19&&theme==='dark'&&name==='zh')await page.screenshot({path:path.join(out,`active-${width}.png`)});
      }
      console.log('Completed legacy layout width '+width);
    }
    return {combinations:report.layout.length};
  });
  await check('Deleting own root preserves its visible reply and one thread count',async()=>{
    await page.setViewportSize({width:1366,height:900});await read(fixture.mixed.paper,'en');await locate(mixedId);
    const count=await page.locator('#annotation-count').textContent();
    const card=page.locator(`.annotation-card[data-thread="${mixedId}"]:visible`);
    await card.locator(`[data-action="remove-${mixedId}"]`).click();
    await card.locator(`[data-action="delete-${mixedId}"]`).click();
    await page.waitForFunction(id=>GAReaderAnnotations.notes.get(id)?.body===null,mixedId);await settle();
    assert.equal(await page.locator('#annotation-count').textContent(),count);
    assert.ok(await page.evaluate(id=>GAReaderAnnotations.notes.get(id).replies.some(r=>r.body!==null),mixedId));
    assert.equal(await page.locator('#annotation-overview').isVisible(),false);
    return {count};
  });
  assert.deepEqual(report.errors,[]);
}
main().catch(e=>{console.error(e.stack);process.exitCode=1;}).finally(async()=>{
  fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));await browser?.close();
});
