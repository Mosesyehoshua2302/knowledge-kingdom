const fs=require('fs');
try{
const [inp,out]=process.argv.slice(2);const d=JSON.parse(fs.readFileSync(inp,'utf8'));
const nodes=d.fileNodes,imp=d.importEdges||[],all=d.allEdges||[];
const paths=nodes.map(n=>n.filePath||'');
let pre=paths[0].split('/').slice(0,-1);
for(const p of paths){const s=p.split('/').slice(0,-1);let i=0;while(i<pre.length&&i<s.length&&pre[i]===s[i])i++;pre=pre.slice(0,i);}
const pl=pre.length;const groupOf={},dg={},ntg={};
for(const n of nodes){const s=n.filePath.split('/').slice(pl);let g=s.length>1?s[0]:'root';
 if(['agents','services','frontend','.kiro'].includes(g)&&s.length>2)g=g+'/'+s[1];
 groupOf[n.id]=g;(dg[g]=dg[g]||[]).push(n.id);(ntg[n.type]=ntg[n.type]||[]).push(n.id);}
const typeOf=Object.fromEntries(nodes.map(n=>[n.id,n.type]));
const fin={},fout={},ig={},intra={};
for(const e of imp){if(!groupOf[e.source]||!groupOf[e.target])continue;fout[e.source]=(fout[e.source]||0)+1;fin[e.target]=(fin[e.target]||0)+1;
 const a=groupOf[e.source],b=groupOf[e.target];intra[a]=intra[a]||{internalEdges:0,totalEdges:0};intra[b]=intra[b]||{internalEdges:0,totalEdges:0};
 if(a===b){intra[a].internalEdges++;intra[a].totalEdges++;}else{intra[a].totalEdges++;intra[b].totalEdges++;const k=a+'->'+b;ig[k]=(ig[k]||0)+1;}}
for(const k in intra)intra[k].density=+(intra[k].internalEdges/(intra[k].totalEdges||1)).toFixed(2);
const cc={};for(const e of all){const a=typeOf[e.source],b=typeOf[e.target];if(!a||!b)continue;const k=a+'|'+b+'|'+e.type;cc[k]=(cc[k]||0)+1;}
const P={api:['routes','api','controllers','endpoints','handlers'],service:['services','core','lib','domain','logic','agents'],data:['models','db','data','schemas'],ui:['components','views','pages','ui','layouts','screens','intro','theme'],utility:['utils','helpers','common','shared','tools','scripts'],config:['config','constants','env','settings'],test:['test','tests','mocks'],state:['store','state'],documentation:['docs','.kiro'],infrastructure:['infra','deploy','stacks'],'ci-cd':['.github']};
const pm={};for(const g in dg){const last=g.split('/').pop();for(const [l,arr] of Object.entries(P))if(arr.includes(last)||arr.includes(g.split('/')[0])&&!pm[g])pm[g]=l;}
const igl=Object.entries(ig).map(([k,c])=>{const [f,t]=k.split('->');return{from:f,to:t,count:c}}).sort((a,b)=>b.count-a.count);
const dir=[];const seen=new Set();for(const {from,to,count} of igl){const k=[from,to].sort().join('|');if(seen.has(k))continue;seen.add(k);const r=ig[to+'->'+from]||0;dir.push(count>=r?{dependent:from,dependsOn:to}:{dependent:to,dependsOn:from});}
const infra=paths.filter(p=>/Dockerfile|docker-compose|\.github\/|^infra\//.test(p));
const docG=Object.keys(dg).filter(g=>dg[g].some(id=>typeOf[id]==='document'&&/README\.md$/.test(id)));
const res={scriptCompleted:true,commonPrefix:pre.join('/'),directoryGroups:dg,nodeTypeGroups:ntg,
crossCategoryEdges:Object.entries(cc).map(([k,c])=>{const [a,b,t]=k.split('|');return{fromType:a,toType:b,edgeType:t,count:c}}),
interGroupImports:igl,intraGroupDensity:intra,patternMatches:pm,
deploymentTopology:{hasDockerfile:paths.some(p=>/Dockerfile/.test(p)),hasCompose:paths.some(p=>/docker-compose/.test(p)),hasK8s:false,hasTerraform:paths.some(p=>/\.tf$/.test(p)),hasCI:paths.some(p=>p.startsWith('.github/workflows')),hasCDK:paths.some(p=>p==='infra/cdk.json'),infraFiles:infra},
dataPipeline:{schemaFiles:paths.filter(p=>/schema/.test(p)),migrationFiles:paths.filter(p=>/migrations\//.test(p)),dataModelFiles:paths.filter(p=>/state\/|store\.py/.test(p)),apiHandlerFiles:paths.filter(p=>/handlers\.py|api\//.test(p))},
docCoverage:{groupsWithDocs:docG.length,totalGroups:Object.keys(dg).length,coverageRatio:+(docG.length/Object.keys(dg).length).toFixed(2),undocumentedGroups:Object.keys(dg).filter(g=>!docG.includes(g))},
dependencyDirection:dir,fileStats:{totalFileNodes:nodes.length,filesPerGroup:Object.fromEntries(Object.entries(dg).map(([k,v])=>[k,v.length])),nodeTypeCounts:Object.fromEntries(Object.entries(ntg).map(([k,v])=>[k,v.length]))},fileFanIn:fin,fileFanOut:fout};
fs.writeFileSync(out,JSON.stringify(res,null,1));}catch(e){console.error(e.stack);process.exit(1);}
