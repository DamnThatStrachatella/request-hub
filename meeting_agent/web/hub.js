"use strict";
const token = document.querySelector('meta[name="demo-token"]').content;
const $ = selector => document.querySelector(selector);
const descriptions = {client:"Fixed voice/chat request fixture. No microphone or external meeting connection.",hub:"Python coordinator: two read-only specialists, required evidence, exact consent and durable execution.",memory:"Actual scoped SQLite memory. Tenant, meeting series and actor are checked by the workflow.",delivery:"Deterministic delivery specialist running in a two-worker thread pool. Not a live language model.",review:"Deterministic policy specialist. Missing evidence blocks the proposal; it cannot grant consent.",human:"Only your explicit approval queues this exact proposal. Decline creates no write.",queue:"Actual SQLite transactional outbox. Acceptance and execution are distinct states.",tool:"Independent SQLite task adapter with version checks and an idempotency journal. External services are simulated.",journal:"Actual adapter receipt lookup. A lost response is reconciled, not blindly executed again."};
let state = null, cursor = 0, paused = false, busy = false, timer = null, selected = null;
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
if (reduced) $('#speed').value = '0';
async function api(action) {
  const options = action ? {method:'POST',headers:{'Content-Type':'application/json','X-Demo-Token':token},body:JSON.stringify({action,scenario:$('#scenario').value})} : {headers:{'X-Demo-Token':token}};
  const response = await fetch(action ? '/api/hub/action' : '/api/hub/state', options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Local request failed');
  return data;
}
function inspect(event) {
  $('#inspect-title').textContent = event.title.toUpperCase();
  $('#inspect-detail').textContent = event.detail + ' · Trace offset since reset: ' + event.elapsed_ms + ' ms. Playback timing is illustrative.';
}
function inspectNode(name) {
  selected = name;
  $('#inspect-title').textContent = name.toUpperCase();
  const events = state.events.slice(0,cursor).filter(e=>e.source===name||e.target===name);
  $('#inspect-detail').textContent = descriptions[name] + (events.length ? ' Latest event: ' + events.at(-1).title + '.' : ' No event at this playback position.');
}
function highlight(event) {
  document.querySelectorAll('.node,.edges path').forEach(el=>el.classList.remove('active','error'));
  if (!event) return;
  for (const name of [event.source,event.target]) {
    const node = document.querySelector('[data-node="'+name+'"]');
    if (node) {node.classList.add('active');if(event.kind==='error')node.classList.add('error');}
  }
  const edge = document.querySelector('[data-edge="'+event.source+'-'+event.target+'"]') || document.querySelector('[data-edge="'+event.target+'-'+event.source+'"]');
  if(edge){edge.classList.add('active');edge.classList.toggle('reverse', edge.dataset.edge !== event.source+'-'+event.target);if(event.kind==='error')edge.classList.add('error');}
}
function render() {
  const replaying = cursor < state.events.length;
  $('#status').textContent = replaying ? 'REPLAYING EVENTS' : state.state.toUpperCase().replaceAll('_',' ');
  $('#backend-state').textContent = state.state;
  $('#writes').textContent = state.writes;
  $('#version').textContent = state.task.version;
  $('#task').textContent = state.task.body;
  $('#progress').textContent = cursor + ' / ' + state.events.length + ' events';
  $('#pause').textContent = paused ? 'Resume replay' : 'Pause replay';
  $('#pause').disabled = !replaying;
  $('#step').disabled = !replaying || busy;
  $('#scenario').disabled = busy || replaying;
  document.querySelectorAll('[data-action]').forEach(button=>{
    const action = button.dataset.action;
    button.disabled = busy || (action !== 'reset' && (replaying || !state.controls[action]));
    button.hidden = action !== 'reset' && !state.controls[action];
  });
  const list = $('#trace');list.replaceChildren();
  for(const event of state.events.slice(0,cursor)) {
    const li=document.createElement('li'),button=document.createElement('button'),small=document.createElement('small'),title=document.createElement('b');
    li.className=(event.id===cursor?'current ':'')+(event.kind==='error'?'error':'');
    small.textContent=String(event.id).padStart(2,'0')+' / '+event.source+' → '+event.target;
    title.textContent=event.title;button.append(small,title);button.onclick=()=>{selected=null;inspect(event);highlight(event);};li.append(button);list.append(li);
  }
  list.scrollTop=list.scrollHeight;
  const event=state.events[cursor-1];highlight(event);
  if(selected)inspectNode(selected);else if(event)inspect(event);
  document.body.classList.toggle('paused',paused || !replaying);
}
function schedule(){clearTimeout(timer);if(paused||!state||cursor>=state.events.length)return;const delay=Number($('#speed').value);if(delay===0){cursor=state.events.length;render();return;}timer=setTimeout(()=>{cursor++;render();schedule();},delay);}
async function act(action) {
  clearTimeout(timer);busy=true;$('#error').textContent='';
  if(state)render();
  try {const next=await api(action);if(action==='reset')cursor=0;state=next;selected=null;paused=false;}
  catch(error){$('#error').textContent=error.message;}
  finally{busy=false;if(state){render();schedule();}}
}
document.querySelectorAll('[data-action]').forEach(button=>button.onclick=()=>act(button.dataset.action));
document.querySelectorAll('[data-node]').forEach(node=>{node.onclick=()=>inspectNode(node.dataset.node);node.onkeydown=event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();inspectNode(node.dataset.node);}};});
$('#pause').onclick=()=>{paused=!paused;render();schedule();};
$('#step').onclick=()=>{clearTimeout(timer);paused=true;cursor=Math.min(cursor+1,state.events.length);render();};
$('#speed').onchange=schedule;
$('#scenario').onchange=()=>act('reset');
$('#export').onclick=()=>{if(!state)return;const blob=new Blob([JSON.stringify(state,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download='request-hub-trace.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
api().then(data=>{state=data;render();schedule();}).catch(error=>{$('#error').textContent=error.message;});
