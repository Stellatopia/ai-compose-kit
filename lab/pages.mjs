import {getLlama,LlamaCompletion} from "node-llama-cpp";
import {createInterface} from "node:readline";
const llama=await getLlama({gpu:false,build:"never",logLevel:"error"});
const model=await llama.loadModel({modelPath:process.argv[2],gpuLayers:0,contextSize:2048});
const instructions="Choose the next read action. Return just one word START, SHRINK, NEXT, ALTERNATE or STOP. START only for a fresh request. SHRINK for too_large. NEXT for more. ALTERNATE for empty. Otherwise STOP. Never invent input values.";
console.log(JSON.stringify({ready:true}));
for await (const line of createInterface({input:process.stdin,terminal:false})){
  const {prompt}=JSON.parse(line);
  const ctx=await model.createContext({contextSize:2048,threads:3});
  try {
    const cm=new LlamaCompletion({contextSequence:ctx.getSequence()});
    const chat='<|im_start|>system\n'+instructions+'<|im_end|>\n<|im_start|>user\n'+prompt+' /no_think<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n';
    let first=null;const start=performance.now();const raw=await cm.generateCompletion(model.tokenize(chat,true),{onToken:()=>{if(first===null){first=performance.now()-start;console.log(JSON.stringify({token:true}))}},temperature:0, maxTokens:110,seed:42});
    console.log(JSON.stringify({raw,first}));
  } finally {await ctx.dispose();}
}
await model.dispose();
await llama.dispose();
