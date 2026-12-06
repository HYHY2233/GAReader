const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const root=path.resolve(__dirname,'..'),data=path.resolve(process.argv[2]||path.join(root,'test-runs/v5/workflow-01'));
assert.ok(data.startsWith(path.join(root,'test-runs')+path.sep),'Isolated test directory required');
const credentials=JSON.parse(fs.readFileSync(path.join(data,'browser-credentials.json'),'utf8'));
const uploadOnly=process.argv.includes('--upload-only');
const base='http://127.0.0.1:8075',out=path.join(root,uploadOnly?'evidence/v5/upload-simple':'evidence/v5/browser');
fs.mkdirSync(out,{recursive:true});
const report={time:new Date().toISOString(),checks:[],layout:[],errors:[],downloads:[],pdfHeaders:[]};
let browser,page,context;
const settle=()=>page.evaluate(async()=>{await document.fonts.ready;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));});
async function check(name,fn){
  try{const details=await fn();report.checks.push({name,status:'PASS',details});console.log('PASS '+name);}
  catch(error){report.checks.push({name,status:'FAIL',error:error.message});await page.screenshot({path:path.join(out,'failure.png')});throw error;}
}
async function reader(id,view='both'){
  await page.goto(`${base}/papers/${id}/?view=${view}`);
  await page.evaluate(()=>GAReader.ready);
  await page.evaluate(()=>GAReaderAnnotations.refresh({full:true}));
  await settle();
}
async function changeView(view){
  await page.locator(`button[data-view="${view}"]`).click();
  await page.evaluate(()=>GAReaderAnnotations.refresh({full:true}));
  await settle();
}
async function main(){
  browser=await chromium.launch({channel:'msedge',headless:true});
  report.browser=browser.version();
  context=await browser.newContext({viewport:{width:1366,height:900},acceptDownloads:true});
  page=await context.newPage();
  const health=(await(await page.request.get(base+'/healthz/')).json());
  assert.equal(health.instance,credentials.instance,'Refuse unrelated server');report.build=health.build;
  await context.grantPermissions(['clipboard-read','clipboard-write'],{origin:base});
  await context.route('**/*',route=>route.request().url().startsWith(base)||/^(blob:|data:)/.test(route.request().url())?route.continue():route.abort());
  page.on('pageerror',error=>report.errors.push(error.message));
  page.on('download',d=>report.downloads.push({filename:d.suggestedFilename(),path:new URL(d.url()).pathname}));
  page.on('response',response=>{
    if(response.headers()['content-type']?.startsWith('application/pdf'))report.pdfHeaders.push({
      path:new URL(response.url()).pathname,status:response.status(),disposition:response.headers()['content-disposition']});
  });
  await page.goto(base+'/account/login/');
  await page.locator('[name=username]').fill(credentials.username);
  await page.locator('[name=password]').fill(credentials.password);
  await Promise.all([page.waitForURL(base+'/'),page.getByRole('button',{name:'登录',exact:true}).click()]);
  const extraPath=path.join(root,'evidence/v5/extra-flows.json');
  const extraIds=fs.existsSync(extraPath)?Object.values(JSON.parse(fs.readFileSync(extraPath,'utf8')).papers).map(p=>p.paper):[];
  const excluded=new Set([credentials.paper,...extraIds]);
  const oldPapers=[...new Set(await page.locator('a.paper-title').evaluateAll(links=>links.map(a=>a.getAttribute('href'))))]
    .map(href=>href.match(/papers\/([^/]+)/)?.[1]).filter(id=>id&&!excluded.has(id));
  assert.equal(oldPapers.length,2);
  await check('Unified upload, visible copyable prompt and automatic complete task ZIP download',async()=>{
    await page.goto(base+'/upload/');
    await page.getByRole('heading',{name:'准备原论文'}).waitFor();
    await page.getByRole('heading',{name:'上传处理后的论文'}).waitFor();
    assert.equal(await page.locator('input[type=file]').count(),2);
    assert.equal(await page.locator('input[name=html], input[type=text]:visible').count(),0);
    assert.equal(await page.locator('#task-start').isVisible(),true);
    assert.equal(await page.locator('#task-start').getAttribute('readonly'),'');
    const prompt=await page.locator('#task-start').inputValue();
    assert.ok(prompt.includes('返回可上传 GAReader 的成品 ZIP'));
    await page.getByRole('button',{name:'复制提示词',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('[data-copy-status]').textContent.length>0);
    assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),prompt);
    assert.equal(await page.getByText('下载中文标准示例',{exact:true}).count(),0);
    await page.screenshot({path:path.join(out,'upload-1366.png'),fullPage:true});
    await page.setViewportSize({width:390,height:844});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2),false);
    await page.screenshot({path:path.join(out,'upload-390.png'),fullPage:true});
    await page.setViewportSize({width:1366,height:900});
    await page.locator('[name=source]').setInputFiles(path.join(data,'papers',credentials.paper,'revisions',credentials.revision,'sources/original.pdf'));
    const count=report.downloads.length,taskDownload=page.waitForEvent('download',{timeout:150000});
    await page.getByRole('button',{name:'生成并下载任务包',exact:true}).click();
    const task=await taskDownload;
    assert.match(task.suggestedFilename(),/^GAReader-论文整理任务-.+\.zip$/);
    assert.ok(fs.statSync(await task.path()).size>100000);
    await task.saveAs(path.join(data,'simplified-task.zip'));
    await page.getByRole('heading',{name:'任务包已准备好'}).waitFor();
    assert.equal(new URL(page.url()).searchParams.has('download'),false);
    assert.equal(await page.locator('#task-start').isVisible(),true);
    assert.equal(await page.locator('#task-start').inputValue(),prompt);
    await page.screenshot({path:path.join(out,'task-ready-1366.png'),fullPage:true});
    assert.equal(await page.locator('#task-start').getAttribute('readonly'),'');
    await page.getByRole('button',{name:'复制提示词',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('[data-copy-status]').textContent.length>0);
    assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),prompt);
    await page.reload();await page.waitForLoadState('networkidle');
    assert.equal(report.downloads.length,count+1,'Reload must not download a second copy');
  });
  await check('Real result upload, preview, category tags, explicit duplicate reuse',async()=>{
    await page.goto(base+'/upload/');
    await page.locator('[name=result]').setInputFiles(path.join(root,'app/resources/v5/zh_standard.gareader.zip'));
    await page.getByRole('button',{name:'检查并预览成品 →',exact:true}).click();
    await page.waitForURL('**/results/*/',{timeout:150000});
    await page.getByRole('heading',{name:'检查论文成品'}).waitFor();
    assert.equal(await page.locator('#preview-body .standard-unit').count(),25);
    assert.equal(await page.locator('#preview-body table').count(),2);
    assert.equal(await page.locator('#preview-body math').count(),2);
    await page.locator('[name=categories]').first().check();
    await page.locator('.tag-results button').first().click();
    await page.locator('[name=revision_target]').selectOption(credentials.paper);
    await page.locator('[name=confirm]').check();
    await page.getByRole('button',{name:'确认并发布论文',exact:true}).click();
    await page.waitForURL(base+'/papers/'+credentials.paper+'/');
  });
  if(uploadOnly){assert.deepEqual(report.errors,[]);return;}
  await check('Native Chinese typography in 48 real viewport/font/theme combinations',async()=>{
    await reader(credentials.paper,'zh');
    assert.equal(await page.locator('button[data-view=en]').count(),0);
    for(const width of [366,390,768,1366,1440,1920]){
      await page.setViewportSize({width,height:900});
      for(const font of [12,19,32,40])for(const theme of ['light','dark']){
        await page.locator('#font-size').fill(String(font));await page.locator('#font-size').dispatchEvent('change');
        await page.locator('#theme').selectOption(theme);await settle();
        const m=await page.evaluate(()=>{
          const article=document.getElementById('article');
          return {overflow:document.documentElement.scrollWidth>innerWidth+2,
            images:[...article.querySelectorAll('img')].every(img=>img.complete&&img.naturalWidth>0),
            language:[...article.querySelectorAll('[data-representation]')].every(el=>el.lang==='zh-CN'),
            units:article.querySelectorAll('.standard-unit').length,
            math:article.querySelectorAll('math').length,
            tables:article.querySelectorAll('table').length};
        });
        assert.equal(m.overflow,false,JSON.stringify({width,font,theme,m}));
        assert.equal(m.images,true);assert.equal(m.language,true);assert.equal(m.units,25);
        assert.equal(m.math,2);assert.equal(m.tables,2);
        report.layout.push({width,height:900,font,theme,view:'zh',...m});
        if([390,1366,1920].includes(width)&&font===19)await page.screenshot({path:path.join(out,`chinese-${width}-${theme}.png`)});
      }
    }
  });
  await check('Chinese selection saves a real language-aware annotation without overview',async()=>{
    await page.setViewportSize({width:1366,height:900});await reader(credentials.paper,'zh');
    await page.locator('#font-size').fill('19');await page.locator('#font-size').dispatchEvent('change');
    await page.evaluate(()=>{
      const rep=Object.values(GAReader.manifest.representations).find(rep=>GAReader.manifest.units[rep.unit_id].kind==='paragraph'&&rep.text.length>30&&!rep.contains_math);
      const el=document.querySelector(`[data-representation="${rep.id}"]`),map=GAReaderText.logical(el);
      const range=GAReaderText.restore(map,0,16);
      scrollTo(0,scrollY+range.getBoundingClientRect().top-document.querySelector('.readerbar').offsetHeight-100);
      getSelection().removeAllRanges();getSelection().addRange(range);
    });
    await page.evaluate(()=>document.dispatchEvent(new Event('selectionchange')));
    await page.locator('#selection-annotate').click();
    await page.locator('#annotation-body').fill('v5 中文原文选区的真实浏览器批注');
    const saved=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/annotations/'));
    await page.locator('#annotation-save').click();
    const response=await saved;assert.equal(response.status(),201);
    const id=(await response.json()).id;
    await page.waitForFunction(id=>GAReaderAnnotations.notes.has(id)&&!GAReaderComposer.visible,id);
    assert.equal(await page.evaluate(id=>GAReaderAnnotations.notes.get(id).source.source_language,id),'zh-CN');
    assert.equal(await page.locator('#annotation-overview').isVisible(),false);
    return {id};
  });
  await check('One paragraph combines 2 direct and 3 cross-language discussions',async()=>{
    await reader(oldPapers[0],'zh');
    const ids=await page.evaluate(async()=>{
      const manifest=GAReader.manifest;
      const unit=Object.values(manifest.units).find(u=>u.kind==='paragraph'&&['en','zh'].every(lang=>u.representations.some(r=>manifest.representations[r].language===lang&&manifest.representations[r].text.length>50&&!manifest.representations[r].contains_math)));
      if(!unit)throw Error('No bilingual paragraph found');
      const ids=[];
      for(const [index,language] of ['zh','zh','en','en','en'].entries()){
        const body=`v5 mixed fixture ${index}`,existing=[...GAReaderAnnotations.notes.values()].find(n=>n.body===body);
        if(existing){ids.push(existing.id);continue;}
        const rep=unit.representations.map(r=>manifest.representations[r]).find(r=>r.language===language),quote=[...rep.text].slice(0,18).join('');
        const result=await GAReader.api('annotations/','POST',{body,request_key:crypto.randomUUID(),source:{
          revision_id:manifest.revision_id,created_view:language,source_language:language,kind:'text',segments:[{
            unit_id:unit.id,representation_id:rep.id,start:0,end:18,quote,text_hash:rep.text_hash,normalization_version:manifest.normalization_version
          }]}});
        ids.push(result.id);
      }
      await GAReaderAnnotations.refresh({full:true});
      document.getElementById(unit.id).scrollIntoView({block:'center'});
      return ids;
    });
    await settle();
    const marker=page.locator('.annotation-marker').filter({hasText:/^5$/});
    await marker.waitFor({state:'visible'});
    assert.equal(await marker.count(),1);
    assert.match(await marker.getAttribute('aria-label'),/原选区 2 \/ 跨版本 3/);
    assert.equal(await page.locator('.annotation-card:visible').count(),0);
    await marker.click();
    await page.getByRole('heading',{name:'原选区 · 2',exact:true}).waitFor();
    await page.getByRole('heading',{name:'其它版本 · 3',exact:true}).waitFor();
    await page.locator('#annotation-picker').getByRole('button',{name:/v5 mixed fixture 2/}).click();
    await settle();
    assert.equal(await page.locator('.annotation-card:visible').count(),1);
    assert.equal(await page.locator('#annotation-connectors path.mapped').count(),0);
    assert.equal(await page.locator('#annotation-overview').isVisible(),false);
    const blocks=await page.locator('.annotation-geometry.block').count();
    assert.equal(blocks,1,'Cross-language paragraph side marks are shared');
    await page.screenshot({path:path.join(out,'mixed-1366-zh.png')});
    await changeView('both');
    const plans=await page.evaluate(ids=>ids.map(id=>GAReaderGeometry.plan(GAReaderAnnotations.notes.get(id)).map(p=>p.precision)),ids);
    assert.ok(plans.every(p=>p.length===1&&p[0]==='exact'));
    await page.screenshot({path:path.join(out,'mixed-1366-both.png')});
    return {ids,plans};
  });
  await check('PDF readers for Chinese and both preserved papers do not download',async()=>{
    await page.setViewportSize({width:1440,height:900});
    for(const id of [credentials.paper,...oldPapers]){
      await reader(id,'zh');
      const count=report.downloads.length;
      await changeView('pdf');await page.evaluate(()=>GAReaderPDF.load());
      await page.waitForFunction(()=>[...GAReaderPDF.pages.values()].some(p=>p.textLayer?.childElementCount),null,{timeout:60000});
      assert.equal(report.downloads.length,count);
      await page.locator('[data-panel=more]').click();
      await page.getByText('已有附件',{exact:true}).click();
      const waiting=page.waitForEvent('download');
      if(id===credentials.paper)await page.locator('a[href*="sources/original.pdf?download=1"]').click();
      else await page.getByRole('link',{name:'下载原文 PDF',exact:true}).click();
      const file=await waiting;
      assert.equal(crypto.createHash('sha256').update(fs.readFileSync(await file.path())).digest('hex'),
        await page.evaluate(()=>GAReader.manifest.pdf_sha256));
      assert.equal(report.downloads.length,count+1);
    }
  });
  assert.deepEqual(report.errors,[]);
}
main().catch(error=>{console.error(error.stack);process.exitCode=1;}).finally(async()=>{
  fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));
  await browser?.close();
});
