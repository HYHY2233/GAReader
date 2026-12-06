// Uses a disposable browser profile. Does not change the user's Edge settings.
const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'test-runs/v5/workflow-01'),base='http://127.0.0.1:8075';
const f=JSON.parse(fs.readFileSync(path.join(data,'browser-credentials.json'),'utf8'));
const s=JSON.parse(fs.readFileSync(path.join(data,'regression-fixtures.json'),'utf8'));
const out=path.join(root,'evidence/v5/zoom');fs.mkdirSync(out,{recursive:true});
const report={time:new Date().toISOString(),checks:[],errors:[]};let context,page;
async function screenshot(name){
  const cdp=await context.newCDPSession(page),m=await cdp.send('Page.getLayoutMetrics');
  const shot=await cdp.send('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false,
    clip:{x:m.layoutViewport.pageX,y:m.layoutViewport.pageY,width:m.layoutViewport.clientWidth,height:m.layoutViewport.clientHeight,scale:1}});
  fs.writeFileSync(path.join(out,name),Buffer.from(shot.data,'base64'));await cdp.detach();
}
(async()=>{
  context=await chromium.launchPersistentContext(path.join(root,'test-runs/v5','zoom-'+Date.now()),{
    channel:'msedge',headless:true,viewport:null,reducedMotion:'reduce',args:['--window-size=1366,900']});
  page=await context.newPage();page.on('pageerror',e=>report.errors.push(e.message));
  await page.goto('edge://settings/appearance');await page.evaluate(()=>chrome.settingsPrivate.setDefaultZoom(2));
  report.nativeZoom=await page.evaluate(()=>new Promise(r=>chrome.settingsPrivate.getDefaultZoom(r)));assert.equal(report.nativeZoom,2);
  const h=await(await page.request.get(base+'/healthz/')).json();assert.equal(h.instance,f.instance);report.build=h.build;
  await context.route('**/*',route=>route.request().url().startsWith(base)||/^(data:|blob:|edge:)/.test(route.request().url())?route.continue():route.abort());
  await page.goto(base+'/account/login/');await page.locator('[name=username]').fill(f.username);await page.locator('[name=password]').fill(f.password);
  await Promise.all([page.waitForURL(base+'/'),page.getByRole('button',{name:'登录',exact:true}).click()]);
  await page.goto(`${base}/papers/${s.groups.paper}/?view=both`);await page.evaluate(()=>GAReader.ready);
  await page.evaluate(()=>GAReaderAnnotations.refresh({full:true}));await page.locator('#theme').selectOption('dark');
  const id=await page.evaluate(()=>[...GAReaderAnnotations.notes.values()].find(n=>n.body==='v5 mixed fixture 0')?.id);assert.ok(id);
  for(const font of [12,19,32,40])for(const view of ['both','zh','en'])for(const inline of [true,false]){
    await page.locator('#font-size').fill(String(font));await page.locator('#font-size').dispatchEvent('change');
    await page.locator(`button[data-view="${view}"]`).click();await page.evaluate(()=>GAReaderAnnotations.refresh({full:true}));
    await page.evaluate(async({id,inline})=>{GAReaderAnnotations.setInline(inline);await GAReaderAnnotations.locate(GAReaderAnnotations.notes.get(id));
      await document.fonts.ready;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));},{id,inline});
    const m=await page.evaluate(id=>{
      const plan=GAReaderGeometry.plan(GAReaderAnnotations.notes.get(id)),bar=document.querySelector('.readerbar').getBoundingClientRect().bottom;
      const range=GAReaderGeometry.rangeFor(plan[0].projection),selected=range?[...range.getClientRects()].find(r=>r.bottom>bar&&r.top<innerHeight):null;
      const cards=[...document.querySelectorAll('.annotation-card')].filter(e=>e.getClientRects().length);
      return {width:innerWidth,height:innerHeight,dpr:devicePixelRatio,overflow:document.documentElement.scrollWidth,
        bar,inline:GAReader.settings.inline,plans:plan.map(t=>t.precision),cards:cards.length,
        overlap:!!selected&&cards.some(e=>{const r=e.getBoundingClientRect();return r.top<selected.bottom&&r.bottom>selected.top&&r.left<selected.right&&r.right>selected.left;}),
        selected:selected?{top:selected.top,bottom:selected.bottom}:null};
    },id);
    assert.equal(m.dpr,2);assert.ok(m.width<700);assert.ok(m.overflow<=m.width+2,JSON.stringify(m));
    assert.ok(m.bar<m.height-40,JSON.stringify(m));assert.equal(m.inline,inline);assert.equal(m.cards,1);
    assert.equal(m.overlap,false,JSON.stringify({font,view,inline,m}));
    assert.deepEqual(m.plans,[view==='en'?'block':'exact']);report.checks.push({font,view,inline,status:'PASS',metrics:m});
    if([19,40].includes(font)&&view==='both'&&inline)await screenshot(`native-200-${font}.png`);
  }
  assert.deepEqual(report.errors,[]);console.log('PASS native 200% zoom: '+report.checks.length+' combinations');
})().catch(e=>{report.checks.push({status:'FAIL',error:e.stack});console.error(e.stack);process.exitCode=1;}).finally(async()=>{
  if(report.checks.at(-1)?.status==='FAIL')await screenshot('failure.png');
  fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));await context?.close();
});
