// 侧栏点板块名: node sidebar-click.mjs <window_id> <板块名>
import { spawn } from 'node:child_process';
const exe='/mnt/c/Users/lumin/AppData/Local/Programs/Cua/cua-driver/bin/cua-driver.exe';
const W=parseInt(process.argv[2],10), BOARD=process.argv[3];
const c=spawn(exe,['mcp'],{stdio:['pipe','pipe','pipe']});
let buf='';const P=new Map();let mid=0;
function send(m,pa,t){const id=++mid;P.set(id,t);c.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method:m,params:pa})+'\n');}
function h(l){try{const m=JSON.parse(l);if(m.id&&P.has(m.id)){const t=P.get(m.id);P.delete(m.id);hd[t]?.(m.result??m.error,m);}}catch{}}
c.stdout.on('data',d=>{buf+=d.toString();let i;while((i=buf.indexOf('\n'))>=0){const l=buf.slice(0,i);buf=buf.slice(i+1);if(l.trim())h(l);}});
c.stderr.on('data',()=>{});
const hd={};
hd.init=(r)=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:400,timeout_ms:30000}},'ws');
hd.ws=(r)=>{
  const els=r.structuredContent?.elements??[];
  let b=null;
  for(const e of els){ if((e.label||'')===BOARD&&e.role==='Hyperlink'){b=e;break;} }
  if(!b){console.log('NOT FOUND',BOARD);c.kill();process.exit(1);return;}
  const sf=b.screenshot_frame||{};
  const cx=sf.x+(sf.w||0)/2, cy=sf.y+(sf.h||0)/2;
  console.log('board:',BOARD,'sf:',sf,'center:',Math.round(cx),Math.round(cy));
  send('tools/call',{name:'click',arguments:{pid:15076,window_id:W,x:Math.round(cx),y:Math.round(cy),delivery_mode:'foreground'}},'c');
};
hd.c=(r,m)=>{console.log('click:',JSON.stringify((r?.content?.[0]?.text)||'').slice(0,120));
  setTimeout(()=>send('tools/call',{name:'get_window_state',arguments:{pid:15076,window_id:W,max_elements:60,timeout_ms:20000}},'chk'),4000);
};
hd.chk=(r)=>{
  const els=r.structuredContent?.elements??[];
  const addr=els.filter(e=>e.role==='Edit').map(e=>e.value)[0]??'?';
  let doc='?';for(const e of els){if(e.role==='Document')doc=e.label||'';}
  console.log('AFTER addr:',addr);console.log('AFTER doc:',doc.slice(0,50));
  c.kill();setTimeout(()=>process.exit(0),200);
};
send('initialize',{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'lib',version:'1'}},'init');
setTimeout(()=>{c.kill();process.exit(2);},40000);
