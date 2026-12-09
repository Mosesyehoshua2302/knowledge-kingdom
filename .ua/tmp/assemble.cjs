const fs=require("fs");const s=require("./ua-scan-files.json");const im=require("./ua-import-map-output.json");
const out={name:"Interview_coach",description:"A multi-tenant AI Interview Coach that builds a tailored, voice-enabled practice program from a user's resume and a job description, using specialist agents on Amazon Bedrock AgentCore to analyze fit, generate flashcards, run mock interviews and grade readiness. It has a React + Vite TypeScript frontend, Python agents and Lambda services, and AWS CDK infrastructure. Note: this project has over 100 source files; consider scoping analysis to a subdirectory for faster results.",
languages:["css","html","javascript","json","markdown","python","typescript","yaml"],
frameworks:["AWS CDK","GitHub Actions","MSW","Playwright","React","Vite","Vitest","Zustand","pytest"],
files:s.files,totalFiles:s.totalFiles,filteredByIgnore:s.filteredByIgnore,estimatedComplexity:s.estimatedComplexity,importMap:im.importMap};
if(out.files.length!==out.totalFiles)throw new Error("mismatch");
fs.writeFileSync(process.argv[2],JSON.stringify(out,null,2));console.log("ok",Object.keys(im.importMap).length);
