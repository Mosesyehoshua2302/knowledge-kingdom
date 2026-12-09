const fs=require('fs');
try{
const inp=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const nodes=inp.fileNodes, imp=inp.importEdges||[], all=inp.allEdges||[];
const ids=new Set(nodes.map(n=>n.id)), byId={};nodes.forEach(n=>byId[n.id]=n);
// common prefix
const segs=nodes.map(n=>n.filePath.split('/'));let pre=0;
while(segs.every(s=>s.length>pre+1&&s[pre]===segs[0][pre]))pre++;
const grp=id=>{const s=byId[id].filePath.split('/').slice(pre);if(s.length===1)return 'root';
 if((s[0]==='agents'||s[0]==='services'||s[0]==='.kiro'||s[0]==='frontend'||s[0]==='infra')&&s.length>2)return s[0]+'/'+s[1];return s[0];};
const dg={},ntg={};nodes.forEach(n=>{(dg[grp(n.id)]??=[]).push(n.id);(ntg[n.type]??=[]).push(n.id)});
const fin={},fout={};const ig={};const dens={};
for(const g in dg)dens[g]={internalEdges:0,totalEdges:0};
for(const e of imp){if(!ids.has(e.source)||!ids.has(e.target))continue;
 fout[e.source]=(fout[e.source]||0)+1;fin[e.target]=(fin[e.target]||0)+1;
 const a=grp(e.source),b=grp(e.target);
 if(a===b){dens[a].internalEdges++;dens[a].totalEdges++}else{dens[a].totalEdges++;dens[b].totalEdges++;const k=a+'\u0000'+b;ig[k]=(ig[k]||0)+1}}
for(const g in dens)dens[g].density=dens[g].totalEdges?+(dens[g].internalEdges/dens[g].totalEdges).toFixed(2):0;
const cc={};for(const e of all){if(!byId[e.source]||!byId[e.target])continue;const k=[byId[e.source].type,byId[e.target].type,e.type].join('|');cc[k]=(cc[k]||0)+1}
const pat={routes:'api',api:'api',controllers:'api',handlers:'api',services:'service',core:'service',lib:'service',shared:'utility',components:'ui',pages:'ui',views:'ui',state:'state',store:'state',test:'test',tests:'test',types:'types',schemas:'types',config:'config',docs:'documentation','.github':'ci-cd',infra:'infrastructure',stacks:'infrastructure',mocks:'test',hooks:'hooks',assets:'assets'};
const pm={};for(const g in dg){const last=g.split('/').pop();const first=g.split('/')[0];pm[g]=pat[last]||pat[first]||null}
const fp=nodes.map(n=>n.filePath);
const infraFiles=fp.filter(p=>/Dockerfile|docker-compose|\.tf$|^infra\/|\.github\/workflows|Makefile/.test(p));
const out={scriptCompleted:true,directoryGroups:dg,nodeTypeGroups:ntg,
 crossCategoryEdges:Object.entries(cc).map(([k,c])=>{const[f,t,e]=k.split('|');return{fromType:f,toType:t,edgeType:e,count:c}}),
 interGroupImports:Object.entries(ig).map(([k,c])=>{const[f,t]=k.split('\u0000');return{from:f,to:t,count:c}}).sort((a,b)=>b.count-a.count),
 intraGroupDensity:dens,patternMatches:pm,
 deploymentTopology:{hasDockerfile:fp.some(p=>/Dockerfile/.test(p)),hasCompose:fp.some(p=>/docker-compose/.test(p)),hasK8s:false,hasTerraform:fp.some(p=>/\.tf$/.test(p)),hasCDK:fp.some(p=>/cdk\.json/.test(p)),hasCI:fp.some(p=>/\.github\/workflows/.test(p)),infraFiles},
 dataPipeline:{schemaFiles:fp.filter(p=>/\.(sql|graphql|proto)$|schemas?\./.test(p)),migrationFiles:fp.filter(p=>/migrations\//.test(p)),dataModelFiles:fp.filter(p=>/models?\.py$|types\.ts$/.test(p)),apiHandlerFiles:fp.filter(p=>/handler\.py$|api\//.test(p))},
 docCoverage:(()=>{const gs=Object.keys(dg);const w=gs.filter(g=>dg[g].some(i=>byId[i].type==='document'));return{groupsWithDocs:w.length,totalGroups:gs.length,coverageRatio:+(w.length/gs.length).toFixed(2),undocumentedGroups:gs.filter(g=>!w.includes(g))}})(),
 dependencyDirection:(()=>{const r=[];const seen=new Set();for(const k in ig){const[a,b]=k.split('\u0000');const p=[a,b].sort().join('|');if(seen.has(p))continue;seen.add(p);const ab=ig[k]||0,ba=ig[b+'\u0000'+a]||0;r.push(ab>=ba?{dependent:a,dependsOn:b}:{dependent:b,dependsOn:a})}return r})(),
 fileStats:{totalFileNodes:nodes.length,filesPerGroup:Object.fromEntries(Object.entries(dg).map(([k,v])=>[k,v.length])),nodeTypeCounts:Object.fromEntries(Object.entries(ntg).map(([k,v])=>[k,v.length]))},
 fileFanIn:fin,fileFanOut:fout};
fs.writeFileSync(process.argv[3],JSON.stringify(out,null,1));process.exit(0);
}catch(e){console.error(e.stack);process.exit(1)}
