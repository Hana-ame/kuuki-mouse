import { spawn } from 'node:child_process';
const exe = '/mnt/c/Users/lumin/AppData/Local/Programs/Cua/cua-driver/bin/cua-driver.exe';
const W = 132602;
const REPLY = process.argv[2];
const c = spawn(exe, ['mcp'], { stdio: ['pipe','pipe','pipe'] });
let buf=''; const pending=new Map(); let mid=0;
function send(method, params, tag){ const id=++mid; pending.set(id,tag); c.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method,params})+'\n'); }
function handle(line){ try{ const m=JSON.parse(line); if(m.id&&pending.has(m.id)){ const t=pending.get(m.id); pending.delete(m.id); handlers[t]?.(m.result??m.error,m); } }catch{} }
c.stdout.on('data',d=>{ buf+=d.toString(); let i; while((i=buf.indexOf('\n'))>=0){ const l=buf.slice(0,i); buf=buf.slice(i+1); if(l.trim())handle(l);} });
c.stderr.on('data',d=>{});
const find=(els,pred)=>{ for(const e of els){ if(pred(e)) return e; } return null; };
let snapTries=0, openTries=0;
const handlers={};
handlers.init=(res)=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:200,timeout_ms:30000}},'ws1');
handlers.ws1=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  if(!els.length && ++snapTries<4){ console.log('empty snap retry', snapTries); setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:200,timeout_ms:30000}},'ws1'),1500); return; }
  ensureForm(els);
};
function ensureForm(els){
  const edit = find(els, e=> e.role==='Edit' && (e.label||'').includes('内容'));
  if(edit){ console.log('edit:', edit?.element_token); send('tools/call',{name:'type_text',arguments:{pid:15076,window_id:W,element_token:edit.element_token,text:REPLY,delivery_mode:'foreground'}},'typed'); return; }
  const btn = find(els, e=> (e.label||'').includes('Post new content'));
  console.log('open try', ++openTries);
  if(btn?.element_token && openTries<6){ send('tools/call',{name:'click',arguments:{pid:15076,window_id:W,element_token:btn.element_token,delivery_mode:'foreground'}},'open'); }
  else { console.log('CANNOT OPEN'); finish(1); }
}
handlers.open=(res)=>{ console.log('open:', JSON.stringify(res?.content?.[0]?.text||res).slice(0,100));
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:200,timeout_ms:30000}},'ws2'),2500);
};
handlers.ws2=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  if(!els.length){ setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:200,timeout_ms:30000}},'ws2'),1500); return; }
  ensureForm(els);
};
handlers.typed=(res)=>{ console.log('typed:', JSON.stringify(res?.content?.[0]?.text||res).slice(0,110));
  setTimeout(()=>send('tools/call',{name:'hotkey',arguments:{pid:15076,window_id:W,keys:['ctrl','enter'],delivery_mode:'foreground'}},'hk'),1000);
};
handlers.hk=(res)=>{ console.log('submit:', JSON.stringify(res?.content?.[0]?.text||res).slice(0,100));
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:400,timeout_ms:30000}},'verify'),7000);
};
handlers.verify=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  const addr = els.filter(e=>e.role==='Edit').map(e=>e.value)[0] ?? '?';
  console.log('AFTER addr:', addr);
  let hits=0; for(const e of els){ const lab=e.label||''; const v=e.value||''; const probe=REPLY.slice(0,8); if(lab.includes(probe)||v.includes(probe)){ hits++; console.log('  HIT', e.element_index, e.role, JSON.stringify((v||lab).slice(0,55))); } }
  for(const e of els){ const f=e.frame||{}; const lab=(e.label||''); if(lab.startsWith('No.20')&&f.y>=100&&f.y<950){ console.log('  floor:', lab, '->', (e.value||'').slice(0,55)); } }
  console.log(hits?`REPLY_FOUND x${hits}`:'NO_TEXT');
  finish(0);
};
function finish(code){ c.kill(); setTimeout(()=>process.exit(code),300); }
setTimeout(()=>{console.log('TIMEOUT');c.kill();process.exit(2);},120000);
send('initialize',{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'d',version:'1'}},'init');
