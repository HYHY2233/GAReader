const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),data=path.resolve(process.argv[2]||path.join(root,'test-runs/v5/full-restored'));
assert.ok(data.startsWith(path.join(root,'test-runs')+path.sep));
const credentials=JSON.parse(fs.readFileSync(path.join(data,'browser-credentials.json'),'utf8'));
const base='http://127.0.0.1:8076',report={time:new Date().toISOString(),checks:[],errors:[]};
let browser;
async function main(){
  browser=await chromium.launch({channel:'msedge',headless:true});
  const context=await browser.newContext({viewport:{width:1366,height:900}});
  const page=await context.newPage();
  const health=await(await page.request.get(base+'/healthz/')).json();
  assert.equal(health.instance,credentials.instance);report.build=health.build;report.browser=browser.version();
  await context.route('**/*',r=>r.request().url().startsWith(base)||/^(blob:|data:)/.test(r.request().url())?r.continue():r.abort());
  page.on('pageerror',error=>report.errors.push(error.message));
  await page.goto(base+'/login/');
  await page.locator('[name=username]').fill(credentials.username);
  await page.locator('[name=password]').fill(credentials.password);
  await Promise.all([page.waitForURL(base+'/'),page.getByRole('button',{name:'登录',exact:true}).click()]);
  const links=[...new Set(await page.locator('a.paper-title').evaluateAll(a=>a.map(el=>el.getAttribute('href'))))];
  assert.equal(links.length,7);
  for(const link of links){
    await page.goto(base+link);
    await page.evaluate(()=>GAReader.ready);
    await page.evaluate(()=>GAReaderAnnotations.refresh({full:true}));
    const standard=await page.locator('.standard-unit').count();
    assert.ok(await page.locator('#article').innerText());
    report.checks.push({path:link,status:'PASS',standardUnits:standard});
  }
  assert.equal(report.checks.filter(check=>check.standardUnits>0).length,5);
  assert.deepEqual(report.errors,[]);
  report.status='PASS';
  console.log('PASS fresh login and all 7 restored readers, including 5 standard papers');
}
main().catch(error=>{report.status='FAIL';report.failure=error.message;console.error(error);process.exitCode=1;})
.finally(async()=>{fs.writeFileSync(path.join(root,'evidence/v5/restored-browser.json'),JSON.stringify(report,null,2));if(browser)await browser.close();});
