import { spawn } from 'node:child_process';
const exe = '/mnt/c/Users/lumin/AppData/Local/Programs/Cua/cua-driver/bin/cua-driver.exe';
const W = 132602;
const URL = process.argv[2];
const c = spawn(exe, ['mcp'], { stdio: ['pipe','pipe','pipe'] });
let buf=''; const pending=new Map(); let mid=0;
function send(method, params, tag){ const id=++mid; pending.set(id,tag); c.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method,params})+'\n'); }
function handle(line){ try{ const m=JSON.parse(line); if(m.id&&pending.has(m.id)){ const t=pending.get(m.id); pending.delete(m.id); handlers[t]?.(m.result??m.error,m); } }catch{} }
c.stdout.on('data',d=>{ buf+=d.toString(); let i; while((i=buf.indexOf('\n'))>=0){ const l=buf.slice(0,i); buf=buf.slice(i+1); if(l.trim())handle(l);} });
c.stderr.on('data',d=>{});
const find=(els,pred)=>{ for(const e of els){ if(pred(e)) return e; } return null; };
const handlers={};
handlers.init=(res)=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:60,timeout_ms:15000}},'ws1');
handlers.ws1=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  const bar = find(els, e=> e.role==='Edit'&&(e.label||'').includes('地址'));
  if(bar?.element_token){ send('tools/call',{name:'set_value',arguments:{pid:15076,window_id:W,element_token:bar.element_token,value:URL}},'set'); }
  else { console.log('NO BAR'); finish(1); }
};
handlers.set=(res)=>{ console.log('set ok');
  setTimeout(()=>send('tools/call',{name:'press_key',arguments:{pid:15076,window_id:W,key:'escape',delivery_mode:'foreground'}},'esc'),600);
};
handlers.esc=(res)=>{ console.log('esc ok');
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:30,timeout_ms:15000}},'readbar'),800);
};
handlers.readbar=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  const bar = find(els, e=> e.role==='Edit'&&(e.label||'').includes('地址'));
  console.log('addr AFTER set+esc (before Enter):', bar?.value);
  send('tools/call',{name:'press_key',arguments:{pid:15076,window_id:W,key:'return',delivery_mode:'foreground'}},'ent');
};
handlers.ent=(res)=>{ console.log('enter ok');
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:60,timeout_ms:15000}},'chk'),5000);
};
handlers.chk=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  const addr = els.filter(e=>e.role==='Edit').map(e=>e.value)[0] ?? '?';
  let doc='?'; for(const e of els){ if(e.role==='Document') doc=e.label||''; }
  console.log('FINAL addr:', addr);
  console.log('FINAL doc:', doc.slice(0,60));
  finish(0);
};
function finish(code){ c.kill(); setTimeout(()=>process.exit(code),300); }
setTimeout(()=>{console.log('TIMEOUT');c.kill();process.exit(2);},40000);
send('initialize',{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'d',version:'1'}},'init');
