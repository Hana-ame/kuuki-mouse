// 按端口制 + 标准 MCP 配置（~/.mcp.json 的 mcpServers，Claude/DSH 兼容）
import http from 'node:http';
import { readFileSync, existsSync } from 'node:fs';
const CONF=process.env.CUA_MCP_CONFIG || '/home/lumin/.mcp.json';
export function loadConfig(){
  try { return existsSync(CONF)? JSON.parse(readFileSync(CONF,'utf8')) : {}; }
  catch { return {}; }
}
export function servers(){ const c=loadConfig(); return c.mcpServers||{}; }
export function serverByPort(port){
  const s=servers();
  const found=Object.entries(s).find(([n,sc])=>{
    const u=String(sc.url||'');
    return u.includes(':'+port+'/mcp')||u.includes(':'+port);
  });
  if(!found) throw new Error(`端口 ${port} 未配置（mcpServers 有: ${Object.keys(s).join(', ')}）`);
  const [name,sc]=found;
  const m=String(sc.url||'').match(/127\.0\.0\.1:(\d+)/);
  return {
    name, port: m? Number(m[1]) : port,
    token: String(sc.headers?.Authorization||'').replace(/^Bearer\s+/i,''),
    url: sc.url||'', browser_pid:Number(sc.browser_pid||0),
    target_url: sc.target_url||'moonchan.xyz', notes: sc.notes||'',
  };
}
export function makeClient(cfg){
  const agent = new http.Agent({ keepAlive:true, maxSockets:1, keepAliveMsecs:120000 });
  let idc=0, sess=null;
  function rpc(method, params){
    return new Promise((res,rej)=>{
      const id=++idc;
      const body=JSON.stringify({jsonrpc:'2.0',id,method,params});
      const headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream','Authorization':'Bearer '+cfg.token,'Content-Length':Buffer.byteLength(body)};
      if(sess) headers['Mcp-Session-Id']=sess;
      const req=http.request({host:'127.0.0.1',port:cfg.port,path:'/mcp',method:'POST',headers,agent}, r=>{
        const sid=r.headers['mcp-session-id']; if(sid) sess=sid;
        let data=''; r.setEncoding('utf8'); r.on('data',ch=>data+=ch);
        r.on('end',()=>{ try{ const j=JSON.parse(data); if(j.error) rej(new Error(JSON.stringify(j.error))); else res(j.result);}catch(e){rej(e);} });
      });
      req.on('error',rej); req.write(body); req.end();
    });
  }
  const tool=async(n,a)=>{ const r=await rpc('tools/call',{name:n,arguments:a}); return r; };
  const text=(r)=>{ const c=r?.content||[]; for(const x of c) if(x.type==='text') return x.text; return JSON.stringify(r?.structuredContent||r); };
  return { rpc, tool, text, agent };
}
