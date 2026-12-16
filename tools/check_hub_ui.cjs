/* Optional dev dependency: Playwright. Runtime remains Python standard library.
 * node tools/check_hub_ui.cjs NEW_OUTPUT_DIRECTORY
 * PYTHON selects Python; HUB_BROWSER_EXECUTABLE selects installed Chromium.
 */
const {chromium}=require('playwright');
const fs=require('node:fs/promises'),path=require('node:path');
const {spawn}=require('node:child_process'),assert=require('node:assert/strict');
async function main(){
 const output=path.resolve(process.argv[2]||'.runs/hub-ui');await fs.mkdir(output);
 const server=spawn(process.env.PYTHON||'python',['-B','-X','utf8','-m','meeting_agent.dashboard','--port','0'],{cwd:path.resolve(__dirname,'..'),windowsHide:true,stdio:['ignore','pipe','pipe']});
 let browser,capture,recording=false;const logs=[],errors=[],external=[];
 server.stderr.on('data',d=>logs.push(d.toString()));
 try{
  const origin=await new Promise((resolve,reject)=>{const timeout=setTimeout(()=>reject(Error('server timeout')),10000);server.once('error',e=>{clearTimeout(timeout);reject(e);});server.stdout.once('data',d=>{clearTimeout(timeout);resolve(d.toString().split(/\r?\n/)[0]);});});
  browser=await chromium.launch({headless:true,...(process.env.HUB_BROWSER_EXECUTABLE?{executablePath:process.env.HUB_BROWSER_EXECUTABLE}:{})});
  const page=await browser.newPage({viewport:{width:1440,height:1100}});
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',r=>{if(new URL(r.request().url()).origin!==origin){external.push(r.request().url());return r.abort();}return r.continue();});
  const button=name=>page.getByRole('button',{name,exact:true});
  async function settled(){await page.waitForFunction(()=>{const p=document.querySelector('#progress').textContent.match(/(\d+) \/ (\d+)/);return p&&p[1]===p[2];});}
  await page.goto(origin);await page.waitForFunction(()=>document.querySelector('#task').textContent!=='Loading…');
  await page.selectOption('#speed','400');await button('Run request →').click();await button('Pause replay').click();
  const before=await page.locator('#progress').textContent();await page.waitForTimeout(500);assert.equal(await page.locator('#progress').textContent(),before);
  await button('Next event').click();assert.notEqual(await page.locator('#progress').textContent(),before);
  await page.selectOption('#speed','0');await button('Resume replay').click();await settled();
  await button('Inspect memory').click();assert.match(await page.locator('#inspect-detail').textContent(),/scoped SQLite memory/);
  await button('Reset ↺').click();await page.waitForFunction(()=>document.querySelector('#backend-state').textContent==='idle');await page.selectOption('#speed','400');
  const map=await page.locator('main').boundingBox(),evidence=await page.locator('.evidence').boundingBox();
  const clip={x:map.x,y:map.y,width:map.width,height:evidence.y+evidence.height-map.y};let frames=0;recording=true;
  capture=(async()=>{while(recording){await page.screenshot({path:path.join(output,'frame-'+String(frames++).padStart(4,'0')+'.png'),clip});await page.waitForTimeout(180);}})();
  await settled();await button('Run request →').click();await page.waitForFunction(()=>document.querySelector('#backend-state').textContent==='pending');await settled();await page.waitForTimeout(650);
  await page.screenshot({path:path.join(output,'hub-pending.png'),fullPage:true});
  await button('Approve proposal').click();await page.waitForFunction(()=>document.querySelector('#backend-state').textContent==='queued');await settled();assert.equal(await page.locator('#writes').textContent(),'0');
  await button('Run worker').click();await page.waitForFunction(()=>document.querySelector('#backend-state').textContent==='uncertain');await settled();assert.equal(await page.locator('#writes').textContent(),'1');
  await page.waitForTimeout(650);await button('Recover receipt').click();await page.waitForFunction(()=>document.querySelector('#backend-state').textContent==='written');await settled();
  await button('Replay consent').click();await page.waitForFunction(()=>document.querySelector('#progress').textContent==='17 / 17 events');assert.equal(await page.locator('#writes').textContent(),'1');await page.waitForTimeout(650);
  recording=false;await capture;await page.screenshot({path:path.join(output,'hub-recovered.png'),fullPage:true});
  await page.selectOption('#speed','0');
  for(const [scenario,result,writes] of [['normal','written','1'],['conflict','conflict','0']]){
   await page.selectOption('#scenario',scenario);await page.waitForFunction(()=>document.querySelector('#backend-state').textContent==='idle');
   for(const name of ['Run request →','Approve proposal','Run worker'])await button(name).click();
   await page.waitForFunction(expected=>document.querySelector('#backend-state').textContent===expected,result);assert.equal(await page.locator('#writes').textContent(),writes);
  }
  await page.setViewportSize({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390);await page.screenshot({path:path.join(output,'hub-mobile.png'),fullPage:true});
  const downloading=page.waitForEvent('download');await button('Export JSON ↓').click();const download=await downloading;await download.saveAs(path.join(output,'exported-trace.json'));
  const trace=JSON.parse(await fs.readFile(path.join(output,'exported-trace.json'),'utf8'));assert.equal(trace.state,'conflict');assert.equal(trace.writes,0);
  assert.equal(errors.length,0);assert.equal(external.length,0);
  await fs.writeFile(path.join(output,'report.json'),JSON.stringify({passed:true,frames,scenarios:['lost_receipt','normal','conflict'],checks:['pause','single-step','node inspection','human approval','single write after recovery and replay','mobile overflow','JSON export'],javascript_errors:errors,external_requests:external,model_calls:0,recording:'Actual UI event replay; playback duration is not execution latency.'},null,2));
  console.log('HUB_UI_PASS frames='+frames+' external_requests=0 javascript_errors=0');
 }finally{recording=false;if(capture)await capture.catch(()=>{});if(browser)await browser.close();server.kill();await fs.writeFile(path.join(output,'server.log'),logs.join(''));}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
