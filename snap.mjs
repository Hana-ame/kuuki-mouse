// 快照 + 过滤: node snap.mjs <window_id> [query] [max_elements]
import { spawn } from 'node:child_process';
const exe='/mnt/c/Users/lumin/AppData/Local/Programs/Cua/cua-driver/bin/cua-driver.exe';
const W=parseInt(process.argv[2],10), Q=process.argv[3]||'', MAX=parseInt(process.argv[4]||'200',10);
const c=spawn(exe,['mcp'],{stdio:['pipe','pipe','pipe']});
let buf='';const P=new Map();let mid=0;
function send(m,pa,t){const id=++mid;P.set(id,t);c.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method:m,params:pa})+'\n');}
function h(l){try{const m=JSON.parse(l);if(m.id&&P.has(m.id)){const t=P.get(m.id);P.delete(m.id);hd[t]?.(m.result??m.error,m);}}catch{}}
c.stdout.on('data',d=>{buf+=d.toString();let i;while((i=buf.indexOf('\n'))>=0){const l=buf.slice(0,i);buf=buf.slice(i+1);if(l.trim())h(l);}});
c.stderr.on('data',()=>{});
const hd={};
hd.init=(r)=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:MAX,timeout_ms:30000,query:Q||undefined}},'ws');
hd.ws=(r,m)=>{
  const els=r.structuredContent?.elements??[];
  console.log('elements:',els.length,'| addr:',els.filter(e=>e.role==='Edit').map(e=>e.value)[0]??'?');
  for(const e of els){const f=e.frame||{};const lab=e.label||'';if(f.y>=70&&f.y<950&&(lab||e.role))console.log(`[${e.element_index}] ${e.role} ${lab.slice(0,40)} y=${f.y} tok=${e.element_token}`);}
  c.kill();setTimeout(()=>process.exit(0),200);
};
send('initialize',{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'lib',version:'1'}},'init');
setTimeout(()=>{c.kill();process.exit(2);},40000);
