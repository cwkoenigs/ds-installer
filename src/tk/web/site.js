(async function(){
  const root=document.querySelector('#creator'), scan=document.querySelector('#scan');
  const guide=document.querySelector('#guidance');
  if(!root&&!scan&&!guide)return;
  try{
    const state=await (await fetch('/session')).json();
    if(guide){
      const {startGuide}=await import('./guide.js');
      startGuide(guide,state.token);
    }else if(root){
      const {startCreator}=await import('./create.js');
      await startCreator(root,state,'/');
    }else{
      const btn=document.createElement('button'),output=document.createElement('pre');
      btn.textContent='Scan default branches';btn.className='md-button';
      scan.append(btn,output);
      btn.onclick=async()=>{
        btn.disabled=true;output.textContent='Checking source revisions…';
        try{
          const result=await (await fetch('/scan',{method:'POST',headers:{'X-Knowledge':state.token}})).json();
          output.textContent=result.error||[result.summary,...result.files].join('\n');
        }catch(e){output.textContent=e.message}finally{btn.disabled=false}
      }
    }
  }catch(e){(root||scan||guide).textContent=e.message}
})()
