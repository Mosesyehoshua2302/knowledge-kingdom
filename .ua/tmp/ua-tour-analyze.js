const fs=require('fs');
try{
const d=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const nodes=d.nodes||[],edges=d.edges||[],layers=d.layers||[];
const byId={};nodes.forEach(n=>byId[n.id]=n);
const inS={},outS={};nodes.forEach(n=>{inS[n.id]=new Set();outS[n.id]=new Set();});
edges.forEach(e=>{if(e.source===e.target)return;if(inS[e.target])inS[e.target].add(e.source);if(outS[e.source])outS[e.source].add(e.target);});
const fanIn=nodes.map(n=>({id:n.id,fanIn:inS[n.id].size,name:n.name})).sort((a,b)=>b.fanIn-a.fanIn);
const fanOut=nodes.map(n=>({id:n.id,fanOut:outS[n.id].size,name:n.name})).sort((a,b)=>b.fanOut-a.fanOut);
const outVals=fanOut.map(x=>x.fanOut);const top10=outVals[Math.max(0,Math.floor(nodes.length*0.1)-1)]||0;
const inAsc=fanIn.map(x=>x.fanIn).sort((a,b)=>a-b);const bot25=inAsc[Math.floor(nodes.length*0.25)]||0;
const entryNames=new Set(['index.ts','index.js','main.ts','main.js','app.ts','app.js','server.ts','server.js','mod.rs','main.go','main.py','main.rs','manage.py','app.py','wsgi.py','asgi.py','run.py','__main__.py','Application.java','Main.java','Program.cs','config.ru','index.php','App.swift','Application.kt','main.cpp','main.c','main.tsx','App.tsx']);
const cands=nodes.map(n=>{let s=0;const fp=n.filePath||'';const depth=fp.split('/').length-1;
 if(n.type==='document'){if(/^readme\.md$/i.test(fp))s+=5;else if(depth===0&&fp.endsWith('.md'))s+=2;}
 else if(n.type==='file'){if(entryNames.has(n.name))s+=3;if(depth<=1)s+=1;if(outS[n.id].size>=top10&&top10>0)s+=1;if(inS[n.id].size<=bot25)s+=1;}
 return {id:n.id,score:s,name:n.name,type:n.type,summary:n.summary};}).filter(c=>c.score>0).sort((a,b)=>b.score-a.score);
const codeStart=cands.find(c=>c.type==='file');
const bfs={startNode:codeStart?codeStart.id:null,order:[],depthMap:{},byDepth:{}};
if(codeStart){const adj={};edges.forEach(e=>{if(e.type==='imports'||e.type==='calls'){(adj[e.source]=adj[e.source]||[]).push(e.target);}});
 const q=[codeStart.id];bfs.depthMap[codeStart.id]=0;while(q.length){const c=q.shift();bfs.order.push(c);const dd=bfs.depthMap[c];(bfs.byDepth[dd]=bfs.byDepth[dd]||[]).push(c);for(const t of adj[c]||[]){if(!(t in bfs.depthMap)&&byId[t]){bfs.depthMap[t]=dd+1;q.push(t);}}}}
const cat=t=>t==='document'?'documentation':['service','pipeline','resource'].includes(t)?'infrastructure':['table','schema','endpoint'].includes(t)?'data':t==='config'?'config':null;
const nonCode={documentation:[],infrastructure:[],data:[],config:[]};
nodes.forEach(n=>{const c=cat(n.type);if(c)nonCode[c].push({id:n.id,name:n.name,type:n.type,summary:n.summary});});
// clusters
const rel={};edges.forEach(e=>{if(e.type==='imports'||e.type==='calls'){rel[e.source+'|'+e.target]=true;}});
const und={};edges.forEach(e=>{if(e.source===e.target)return;(und[e.source]=und[e.source]||new Set()).add(e.target);(und[e.target]=und[e.target]||new Set()).add(e.source);});
const clusters=[];const seen=new Set();
Object.keys(rel).forEach(k=>{const [a,b]=k.split('|');if(rel[b+'|'+a]&&a<b){const key=a+'|'+b;if(seen.has(key))return;seen.add(key);const cl=new Set([a,b]);
 for(const n of nodes){if(cl.size>=5)break;if(cl.has(n.id))continue;let c=0;cl.forEach(m=>{if(und[n.id]&&und[n.id].has(m))c++;});if(c>=2)cl.add(n.id);}
 clusters.push([...cl]);}});
const ec=cl=>{let c=0;edges.forEach(e=>{if(cl.includes(e.source)&&cl.includes(e.target))c++;});return c;};
let cl2=clusters.map(c=>({nodes:c,edgeCount:ec(c)}));
if(cl2.length<5){ // fallback: dense triangles among high-degree nodes
 const top=fanIn.slice(0,40).map(x=>x.id);
 for(const a of top){const nb=[...(und[a]||[])].filter(x=>byId[x]);const cl=[a];for(const b of nb){if(cl.length>=5)break;let c=0;cl.forEach(m=>{if(und[b]&&und[b].has(m))c++;});if(c>=Math.min(2,cl.length))cl.push(b);}if(cl.length>=3)cl2.push({nodes:cl,edgeCount:ec(cl)});}
}
const uniq={};cl2.forEach(c=>{uniq[[...c.nodes].sort().join(',')]=c;});
cl2=Object.values(uniq).sort((a,b)=>b.edgeCount-a.edgeCount).slice(0,10);
const idx={};nodes.forEach(n=>idx[n.id]={name:n.name,type:n.type,summary:n.summary});
fs.writeFileSync(process.argv[3],JSON.stringify({scriptCompleted:true,entryPointCandidates:cands.slice(0,5),fanInRanking:fanIn.slice(0,20),fanOutRanking:fanOut.slice(0,20),bfsTraversal:bfs,nonCodeFiles:nonCode,clusters:cl2,layers:{count:layers.length,list:layers},nodeSummaryIndex:idx,totalNodes:nodes.length,totalEdges:edges.length},null,1));
}catch(e){console.error(e.stack);process.exit(1);}
