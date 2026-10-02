import { spawn } from 'node:child_process';
const exe = '/mnt/c/Users/lumin/AppData/Local/Programs/Cua/cua-driver/bin/cua-driver.exe';
const W = 132602;
const c = spawn(exe, ['mcp'], { stdio: ['pipe','pipe','pipe'] });
let buf=''; const pending=new Map(); let mid=0;
function send(method, params, tag){ const id=++mid; pending.set(id,tag); c.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method,params})+'\n'); }
function handle(line){ try{ const m=JSON.parse(line); if(m.id&&pending.has(m.id)){ const t=pending.get(m.id); pending.delete(m.id); handlers[t]?.(m.result??m.error,m); } }catch{} }
c.stdout.on('data',d=>{ buf+=d.toString(); let i; while((i=buf.indexOf('\n'))>=0){ const l=buf.slice(0,i); buf=buf.slice(i+1); if(l.trim())handle(l);} });
c.stderr.on('data',d=>{});
const handlers={};
handlers.init=(res)=>send('tools/call',{name:'press_key',arguments:{pid:15076,window_id:W,key:'f5',delivery_mode:'foreground'}},'f5');
handlers.f5=(res)=>{
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:300,timeout_ms:15000}},'chk'),5000);
};
handlers.chk=(res)=>{
  const els = res.structuredContent?.elements ?? [];
  const addr = els.filter(e=>e.role==='Edit').map(e=>e.value)[0] ?? '?';
  let doc='?'; for(const e of els){ if(e.role==='Document') doc=e.label||''; }
  console.log('addr:', addr);
  console.log('doc:', doc.slice(0,60));
  // board items
  for(const e of els){ const f=e.frame||{}; const lab=(e.label||''); if(f.y>=100&&f.y<950&&f.x>250&&(lab.startsWith('No.2')||e.role==='Text')){ console.log(`  ${lab.slice(0,50)} y=${f.y}`); } }
  finish(0);
};
function finish(code){ c.kill(); setTimeout(()=>process.exit(code),300); }
setTimeout(()=>{console.log('TIMEOUT');c.kill();process.exit(2);},30000);
send('initialize',{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'d',version:'1'}},'init');
