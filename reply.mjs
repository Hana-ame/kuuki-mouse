import { spawn } from 'node:child_process';
const exe = '/mnt/c/Users/lumin/AppData/Local/Programs/Cua/cua-driver/bin/cua-driver.exe';
const W = parseInt(process.argv[2],10), TID = process.argv[3], REPLY = process.argv[4];
const c = spawn(exe, ['mcp'], { stdio: ['pipe','pipe','pipe'] });
let buf=''; const pending=new Map(); let mid=0;
function send(method, params, tag){ const id=++mid; pending.set(id,tag); c.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method,params})+'\n'); }
function handle(line){ try{ const m=JSON.parse(line); if(m.id&&pending.has(m.id)){ const t=pending.get(m.id); pending.delete(m.id); handlers[t]?.(m.result??m.error,m); } }catch{} }
c.stdout.on('data',d=>{ buf+=d.toString(); let i; while((i=buf.indexOf('\n'))>=0){ const l=buf.slice(0,i); buf=buf.slice(i+1); if(l.trim())handle(l);} });
c.stderr.on('data',d=>{});
const find=(els,pred)=>{ for(const e of els){ if(pred(e)) return e; } return null; };
let openTries=0;
const handlers={};
handlers.init=(res)=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:60,timeout_ms:15000}},'ws1');
handlers.ws1=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  const bar = find(els, e=> e.role==='Edit'&&(e.label||'').includes('地址'));
  if(bar?.element_token){ send('tools/call',{name:'set_value',arguments:{pid:15076,window_id:W,element_token:bar.element_token,value:`https://moonchan.xyz/?bid=23&tid=${TID}`}},'set'); }
  else { console.log('NO BAR'); finish(1); }
};
handlers.set=(res)=>{
  setTimeout(()=>send('tools/call',{name:'press_key',arguments:{pid:15076,window_id:W,key:'return',delivery_mode:'foreground'}},'ent'),800);
};
handlers.ent=(res)=>{
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:100,timeout_ms:15000}},'chk'),5000);
};
handlers.chk=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  let doc='?'; for(const e of els){ if(e.role==='Document') doc=e.label||''; }
  console.log('doc:', doc.slice(0,50));
  if(!doc.includes(TID)){ console.log('NAV FAILED -> F5'); send('tools/call',{name:'press_key',arguments:{pid:15076,window_id:W,key:'f5',delivery_mode:'foreground'}},'f5'); return; }
  ensureForm(els);
};
handlers.f5=(res)=>{
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:100,timeout_ms:15000}},'chk2'),4000);
};
handlers.chk2=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  let doc='?'; for(const e of els){ if(e.role==='Document') doc=e.label||''; }
  console.log('doc(f5):', doc.slice(0,50));
  if(!doc.includes(TID)){ console.log('NAV STILL FAILED'); finish(2); return; }
  ensureForm(els);
};
function ensureForm(els){
  const edit = find(els, e=> e.role==='Edit' && (e.label||'').includes('内容'));
  if(edit){ console.log('edit:', edit?.element_token); send('tools/call',{name:'type_text',arguments:{pid:15076,window_id:W,element_token:edit.element_token,text:REPLY,delivery_mode:'foreground'}},'typed'); return; }
  const btn = find(els, e=> (e.label||'').includes('Post new content'));
  console.log('open try', ++openTries);
  if(btn?.element_token && openTries<5){ send('tools/call',{name:'click',arguments:{pid:15076,window_id:W,element_token:btn.element_token,delivery_mode:'foreground'}},'open'); }
  else { console.log('CANNOT OPEN'); finish(1); }
}
handlers.open=(res)=>{ console.log('open:', JSON.stringify(res?.content?.[0]?.text||res).slice(0,90));
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:200,timeout_ms:15000}},'ws2'),2000);
};
handlers.ws2=(res)=>{ ensureForm(res.structuredContent?.elements ?? []); };
handlers.typed=(res)=>{ console.log('typed:', JSON.stringify(res?.content?.[0]?.text||res).slice(0,110));
  setTimeout(()=>send('tools/call',{name:'hotkey',arguments:{pid:15076,window_id:W,keys:['ctrl','enter'],delivery_mode:'foreground'}},'hk'),1000);
};
handlers.hk=(res)=>{ console.log('submit:', JSON.stringify(res?.content?.[0]?.text||res).slice(0,100));
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:400,timeout_ms:15000}},'verify'),7000);
};
handlers.verify=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  const addr = els.filter(e=>e.role==='Edit').map(e=>e.value)[0] ?? '?';
  console.log('AFTER addr:', addr);
  let hits=0; for(const e of els){ const lab=e.label||''; const v=e.value||''; const probe=REPLY.slice(0,8); if(lab.includes(probe)||v.includes(probe)){ hits++; console.log('  HIT', e.element_index, e.role, JSON.stringify((v||lab).slice(0,55))); } }
  for(const e of els){ const f=e.frame||{}; const lab=(e.label||''); if(lab.startsWith('No.2')&&f.y>=100&&f.y<950){ console.log('  floor:', lab, '->', (e.value||'').slice(0,70), 'y=', f.y); } }
  console.log(hits?`REPLY_FOUND x${hits}`:'NO_TEXT');
  finish(0);
};
function finish(code){ c.kill(); setTimeout(()=>process.exit(code),300); }
setTimeout(()=>{console.log('TIMEOUT');c.kill();process.exit(2);},90000);
send('initialize',{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'d',version:'1'}},'init');
