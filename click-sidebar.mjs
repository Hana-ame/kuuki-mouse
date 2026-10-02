import { spawn } from 'node:child_process';
const exe = '/mnt/c/Users/lumin/AppData/Local/Programs/Cua/cua-driver/bin/cua-driver.exe';
const W = 132602; const BOARD = process.argv[2];
const c = spawn(exe, ['mcp'], { stdio: ['pipe','pipe','pipe'] });
let buf=''; const pending=new Map(); let mid=0;
function send(method, params, tag){ const id=++mid; pending.set(id,tag); c.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method,params})+'\n'); }
function handle(line){ try{ const m=JSON.parse(line); if(m.id&&pending.has(m.id)){ const t=pending.get(m.id); pending.delete(m.id); handlers[t]?.(m.result??m.error,m); } }catch{} }
c.stdout.on('data',d=>{ buf+=d.toString(); let i; while((i=buf.indexOf('\n'))>=0){ const l=buf.slice(0,i); buf=buf.slice(i+1); if(l.trim())handle(l);} });
c.stderr.on('data',d=>{});
const handlers={};
handlers.init=(res)=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:400,timeout_ms:15000}},'ws1');
handlers.ws1=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  let b=null; for(const e of els){ if((e.label||'')===BOARD && e.role==='Hyperlink'){ b=e; break; } }
  console.log('board link:', BOARD, b?.element_token, b?.frame);
  if(b?.element_token){ send('tools/call',{name:'click',arguments:{pid:15076,window_id:W,element_token:b.element_token,delivery_mode:'foreground'}},'c'); }
  else { console.log('NOT FOUND'); finish(1); }
};
handlers.c=(res)=>{ console.log('click:', JSON.stringify(res?.content?.[0]?.text||res).slice(0,130));
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:100,timeout_ms:15000}},'chk'),4000);
};
handlers.chk=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  const addr = els.filter(e=>e.role==='Edit').map(e=>e.value)[0] ?? '?';
  let doc='?'; for(const e of els){ if(e.role==='Document') doc=e.label||''; }
  console.log('AFTER addr:', addr);
  console.log('AFTER doc:', doc.slice(0,60));
  finish(0);
};
function finish(code){ c.kill(); setTimeout(()=>process.exit(code),300); }
setTimeout(()=>{console.log('TIMEOUT');c.kill();process.exit(2);},40000);
send('initialize',{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'d',version:'1'}},'init');
