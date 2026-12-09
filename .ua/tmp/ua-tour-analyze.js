const fs=require('fs');
try{
const [inp,out]=process.argv.slice(2);
const d=JSON.parse(fs.readFileSync(inp,'utf8'));
const nodes=d.nodes||[],edges=d.edges||[],layers=d.layers||[];
const byId={};nodes.forEach(n=>byId[n.id]=n);
const fin={},fout={};nodes.forEach(n=>{fin[n.id]=new Set();fout[n.id]=new Set();});
edges.forEach(e=>{if(e.source===e.target)return;if(fin[e.target])fin[e.target].add(e.source);if(fout[e.source])fout[e.source].add(e.target);});
const fi=nodes.map(n=>({id:n.id,fanIn:fin[n.id].size,name:n.name})).sort((a,b)=>b.fanIn-a.fanIn);
const fo=nodes.map(n=>({id:n.id,fanOut:fout[n.id].size,name:n.name})).sort((a,b)=>b.fanOut-a.fanOut);
const foSorted=fo.map(x=>x.fanOut),fiSorted=fi.map(x=>x.fanIn).slice().sort((a,b)=>a-b);
const foThr=foSorted[Math.max(0,Math.floor(nodes.length*0.1)-1)]||0;
const fiThr=fiSorted[Math.floor(nodes.length*0.25)]||0;
const ep=['index.ts','index.js','main.ts','main.js','app.ts','app.js','server.ts','server.js','mod.rs','main.go','main.py','main.rs','manage.py','app.py','wsgi.py','asgi.py','run.py','__main__.py','Application.java','Main.java','Program.cs','config.ru','index.php','App.swift','Application.kt','main.cpp','main.c','App.tsx','main.tsx'];
const cands=nodes.map(n=>{let s=0;const fp=n.filePath||'';const depth=fp.split('/').length-1;
if(n.type==='document'){if(/^readme\.md$/i.test(fp))s+=5;else if(depth===0&&fp.endsWith('.md'))s+=2;}
else if(n.type==='file'){if(ep.includes(n.name))s+=3;if(depth<=1)s+=1;if(fout[n.id].size>=foThr&&foThr>0)s+=1;if(fin[n.id].size<=fiThr)s+=1;}
return {id:n.id,score:s,name:n.name,type:n.type,summary:n.summary};}).filter(c=>c.score>0).sort((a,b)=>b.score-a.score);
const start=(cands.find(c=>c.type==='file')||{}).id;
const depthMap={},order=[];
if(start){const q=[start];depthMap[start]=0;while(q.length){const c=q.shift();order.push(c);edges.filter(e=>e.source===c&&(e.type==='imports'||e.type==='calls')).forEach(e=>{if(byId[e.target]&&!(e.target in depthMap)){depthMap[e.target]=depthMap[c]+1;q.push(e.target);}});}}
const byDepth={};order.forEach(id=>{(byDepth[depthMap[id]]=byDepth[depthMap[id]]||[]).push(id);});
const pick=t=>nodes.filter(n=>t.includes(n.type)).map(n=>({id:n.id,name:n.name,type:n.type,summary:n.summary}));
const rel={};edges.forEach(e=>{if(e.type==='imports'||e.type==='calls'){rel[e.source+'|'+e.target]=true;}});
const adj={};edges.forEach(e=>{(adj[e.source]=adj[e.source]||new Set()).add(e.target);(adj[e.target]=adj[e.target]||new Set()).add(e.source);});
const clusters=[];const seen=new Set();
Object.keys(rel).forEach(k=>{const [a,b]=k.split('|');if(rel[b+'|'+a]&&a<b){const key=a+b;if(seen.has(key))return;seen.add(key);const c=new Set([a,b]);
for(const n of nodes){if(c.size>=5)break;if(c.has(n.id))continue;let cnt=0;c.forEach(m=>{if(adj[n.id]&&adj[n.id].has(m))cnt++;});if(cnt>=2)c.add(n.id);}
const arr=[...c];let ec=edges.filter(e=>c.has(e.source)&&c.has(e.target)).length;clusters.push({nodes:arr,edgeCount:ec});}});
clusters.sort((a,b)=>b.edgeCount-a.edgeCount);
const idx={};nodes.forEach(n=>idx[n.id]={name:n.name,type:n.type,summary:n.summary,filePath:n.filePath});
fs.writeFileSync(out,JSON.stringify({scriptCompleted:true,entryPointCandidates:cands.slice(0,5),fanInRanking:fi.slice(0,20),fanOutRanking:fo.slice(0,20),
bfsTraversal:{startNode:start,order,depthMap,byDepth},nonCodeFiles:{documentation:pick(['document']),infrastructure:pick(['service','pipeline','resource']),data:pick(['table','schema','endpoint']),config:pick(['config'])},
clusters:clusters.slice(0,10),layers:{count:layers.length,list:layers},nodeSummaryIndex:idx,totalNodes:nodes.length,totalEdges:edges.length},null,1));
}catch(e){console.error(e.stack);process.exit(1);}
