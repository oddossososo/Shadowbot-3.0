// One isolated UCI session per move. This runs the actual Shadowbot C++ engine.
const params=new URLSearchParams(self.location.search);
const fen=params.get("fen");
const depth=Math.max(1,Math.min(20,Number(params.get("depth")||4)));
if(!fen||fen.length>256){postMessage({type:"error",message:"Missing or invalid position."});close();}
else{
 const input=["uci","isready","setoption name OwnBook value false","setoption name Threads value 1","setoption name Hash value 32","position fen "+fen,"go depth "+depth,"quit"].join("\n")+"\n";
 let cursor=0,finished=false;
 self.Module={
  noInitialRun:false,
  stdin:()=>cursor<input.length?input.charCodeAt(cursor++):null,
  print:line=>{const match=/^bestmove\s+(\S+)/.exec(String(line).trim());if(match&&!finished){finished=true;postMessage({type:"bestmove",move:match[1]});setTimeout(()=>close(),0);}},
  printErr:line=>{if(!finished)postMessage({type:"log",message:String(line).slice(0,500)});},
  onAbort:reason=>{if(!finished)postMessage({type:"error",message:String(reason)});}
 };
 try{importScripts("./shadowbot.js");}catch(error){postMessage({type:"error",message:error.message||String(error)});}
}