const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.join(root,'test-runs/v5/workflow-01');
const credentials=JSON.parse(fs.readFileSync(path.join(data,'browser-credentials.json'),'utf8'));
const fixture=JSON.parse(fs.readFileSync(path.join(data,'regression-fixtures.json'),'utf8'));
const base='http://127.0.0.1:8075',report={time:new Date().toISOString(),checks:[]};
let browser;
async function main(){
  browser=await chromium.launch({channel:'msedge',headless:true});report.browser=browser.version();
  const context=await browser.newContext({viewport:{width:390,height:900},reducedMotion:'reduce'});
  const page=await context.newPage(),health=await(await page.request.get(base+'/healthz/')).json();
  assert.equal(health.instance,credentials.instance);report.build=health.build;
  await context.route('**/*',r=>r.request().url().startsWith(base)||/^(blob:|data:)/.test(r.request().url())?r.continue():r.abort());
  await page.goto(base+'/login/');
  await page.locator('[name=username]').fill(credentials.username);
  await page.locator('[name=password]').fill(credentials.password);
  await Promise.all([page.waitForURL(base+'/'),page.getByRole('button',{name:'登录',exact:true}).click()]);
  await page.goto(`${base}/papers/${fixture.groups.paper}/?view=zh`);
  await page.evaluate(()=>GAReader.ready);await page.evaluate(()=>GAReaderAnnotations.refresh({full:true}));
  await page.evaluate(()=>{
    const note=[...GAReaderAnnotations.notes.values()].find(n=>n.body==='v5 mixed fixture 0');
    document.getElementById(note.source.segments[0].unit_id).scrollIntoView({block:'center'});
  });
  const marker=page.locator('.annotation-marker').filter({hasText:/^5$/});
  await marker.waitFor();await marker.focus();await page.keyboard.press('Enter');
  const picker=page.locator('#annotation-picker');
  await picker.waitFor({state:'visible'});
  assert.equal(await page.evaluate(()=>document.activeElement.closest('#annotation-picker')!==null),true);
  await page.keyboard.press('Escape');await picker.waitFor({state:'hidden'});
  assert.equal(await page.evaluate(()=>document.activeElement.classList.contains('annotation-marker')),true);
  report.checks.push({name:'Keyboard opens grouped picker and Escape restores marker focus',status:'PASS'});
  await page.keyboard.press('Enter');await picker.waitFor({state:'visible'});
  await page.keyboard.press('Enter');
  await page.waitForFunction(()=>document.activeElement.classList.contains('annotation-card'));
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('.annotation-card:visible').count(),0);
  assert.equal(await page.evaluate(()=>document.activeElement.classList.contains('annotation-marker')),true);
  assert.equal(await page.locator('#annotation-overview').isVisible(),false);
  report.checks.push({name:'Keyboard selects one card and Escape returns focus without overview',status:'PASS'});
  report.status='PASS';console.log('PASS 2 real narrow-screen keyboard focus checks');
}
main().catch(error=>{report.status='FAIL';report.failure=error.message;console.error(error);process.exitCode=1;})
.finally(async()=>{fs.writeFileSync(path.join(root,'evidence/v5/keyboard.json'),JSON.stringify(report,null,2));if(browser)await browser.close();});
