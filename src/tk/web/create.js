export async function startCreator(root,state,home){
  const $=s=>root.querySelector(s);
  const el=(tag,content,cls='')=>{
    const e=document.createElement(tag);e.className=cls;e.textContent=content;return e;
  };
  const api=async(action,params={})=>{
    const r=await fetch('/projects',{method:'POST',headers:{'Content-Type':'application/json','X-Knowledge':state.token},
        body:JSON.stringify({...params,action})});
    const data=await r.json();
    if(!r.ok)throw Error(data.error||'The creator could not complete this request.');
    return data;
  };
  root.innerHTML=`<div class="create-route"><span>1. Describe</span><span>2. Preview</span><span>3. Open</span></div>
    <div id="creator-msg" role="status" hidden></div>
    <form id="project-form">
      <p class="creator-lead">Choose a starter, then use <strong>Fill in an example</strong> or enter your own details. Nothing is written until you confirm.</p>
      <fieldset><legend>What are you building?</legend><div id="types"></div></fieldset>
      <div class="two-fields"><label>Project name<input name="name" id="pname" placeholder="weekly-orders" autocomplete="off" maxlength="41" required></label>
      <label>Owner<input name="owner" id="owner" placeholder="Team or maintainer" maxlength="80" required></label></div>
      <label>Purpose<input name="purpose" id="purpose" maxlength="280" required placeholder="What should this do, and for whom?"></label>
      <div class="host-fields">
       <label>Git provider<select name="provider" id="provider"><option value="github">GitHub</option><option value="gitlab">GitLab</option></select></label>
       <label><span id="ns-title">Organization or account</span><input id="namespace" name="namespace" placeholder="Optional for local Git"></label>
       <label>Visibility<select name="visibility" id="visibility"><option value="private">Private</option></select></label>
      </div>
      <label class="publish-opt"><input id="team" type="checkbox" disabled> Team project · private repository and read-only collection request</label>
      <label class="publish-opt"><input id="remote" type="checkbox"> Also create the hosted repository and push the first commit</label>
      <p class="micro" id="host-info"></p>
      <div class="create-actions"><button type="submit">Preview project →</button><button type="button" id="example">Fill in an example</button></div>
      <p class="micro" id="dest"></p>
    </form>
    <div id="review-project" hidden></div>
    <div id="created-list"></div>`;
  let catalog,preview,request,working=false;
  const form=$('form'),panel=$('#review-project'),msg=$('#creator-msg');
  const alert=(text='')=>{msg.textContent=text;msg.hidden=!text;};
  function button(label,fn){
    const b=el('button',label);b.type='button';b.onclick=fn;return b;
  }
  async function task(fn){
    if(working)return;
    working=true;alert();root.setAttribute('aria-busy','true');
    root.querySelectorAll('button').forEach(b=>b.disabled=true);
    try{await fn()}catch(e){alert(e.message);msg.scrollIntoView({block:'nearest'})}
    finally{working=false;root.setAttribute('aria-busy','false');root.querySelectorAll('button').forEach(b=>b.disabled=false)}
  }
  function stage(i){
    root.querySelectorAll('.create-route span').forEach((n,j)=>n.classList.toggle('active',i===j));
    form.hidden=i!==0;panel.hidden=i===0;panel.replaceChildren();alert();
    root.closest('article').querySelector('h1').textContent=['Create a project','Review your project','Project created'][i];
    window.scrollTo(0,0);
  }
  const slug=()=>$('#pname').value.trim().toLowerCase().replace(/[\s_-]+/g,'-');
  function destination(){
    $('#dest').textContent=catalog.folder+'/'+(slug()||'your-project');
  }
  function list(){
    const box=$('#created-list');box.replaceChildren();
    if(!catalog.projects.length)return;
    box.append(el('h2','Created on this computer'));
    for(const name of catalog.projects)box.append(button(name+' ↗',()=>task(()=>inspect(name))));
  }
  function describe(){
    stage(0);
    if(location.search)history.replaceState(null,'',home+'create/');
    $('#pname').focus({preventScroll:true});
  }
  function fileBrowser(files){
    const details=el('details','', 'creator-files');
    details.append(el('summary','Inspect all '+Object.keys(files).length+' files'));
    const combo=el('select','');combo.setAttribute('aria-label','Project file');
    const body=el('pre','');
    Object.keys(files).sort().forEach(f=>combo.add(new Option(f,f)));
    combo.value='README.md';combo.onchange=()=>body.textContent=files[combo.value];combo.onchange();
    details.append(combo,body);return details;
  }
  function summary(data){
    const m=data.meta;
    const h=el('div','','creator-summary');
    h.append(el('strong',m.project),el('span',m.scaffold+' · '+(m.provider==='github'?'GitHub Actions':'GitLab CI')+' · '+Object.keys(data.files).length+' files'),el('p',m.purpose),el('small','Owner: '+m.owner+' · Python package: '+m.project.replaceAll('-','_')));
    h.append(el('small','Runtime: '+(data.dependencies.length?data.dependencies.join(', '):'Python standard library only')));
    panel.append(h);
  }
  async function inspect(name){
    const data=await api('inspect',{name});
    stage(2);history.replaceState(null,'',home+'create/?project='+encodeURIComponent(name));
    root.closest('article').querySelector('h1').textContent=name;
    const m=data.meta;
    panel.append(el('p','Local Git repository · first commit '+data.commit.slice(0,8)+(data.result.url?' · hosted':' · local workspace'),'creator-lead'));
    panel.append(el('code',data.folder,'folder-path'));
    const acts=el('div','','create-actions');
    acts.append(button('Open in Finder',()=>task(()=>api('reveal',{name}))),
      button('Copy path',()=>task(async()=>{await navigator.clipboard.writeText(data.folder);alert('Folder path copied.')})),
      button('Another project',describe));panel.append(acts);
    if(data.result.warning)alert(data.result.warning);
    if(m.team && data.result.url && !data.result.registration && catalog.team){
      panel.append(button('Resume registration only →',()=>task(async()=>{
        await api('resume',{name}); await inspect(name);
      })));
    }
    if(data.result.registration?.startsWith("https://")){
      const pr=el('a','View registration review ↗');pr.href=data.result.registration;panel.append(pr);
    }
    if(data.result.url && m.team){
      const status=el('p','Checking publication…','micro');panel.append(status);
      try {
        const check=await api('status',{name});
        status.textContent=check.state+(check.documents?' · '+check.documents.length+' documents · '+check.topics.length+' topics':'');
      }catch(e){status.textContent='Cannot verify publication: '+e.message}
    }
    if(data.result.url?.startsWith('https://')){const a=el('a','Open hosted repository ↗');a.href=data.result.url;a.rel='noopener';panel.append(a)}
    summary(data);
    const rules=Object.entries(m.standards).map(([id,v])=>id+' v'+v);
    panel.append(el('h2','What you inherited'),el('p',rules.join(' · ')||'No applicable standards.'));
    if(data.meta.knowledge_revision){
      const wiki=el('a','Compare with current guidance →');wiki.href=home+'guide/?project='+encodeURIComponent(name);panel.append(wiki);
    }
    panel.append(el('h2','Start working'),el('p','Open the folder, then run these commands in a terminal. This is a starter, not an implementation of your purpose.'));
    const cmds=['uv sync','uv run pytest -q','uv run ruff check .'];
    if(data.run)cmds.push(data.run);
    panel.append(el('pre',cmds.join('\n')),el('p','Files as committed at creation. Your edits stay in the project folder.','micro'),fileBrowser(data.files));
    list();
  }
  function review(data){
    stage(1);
    panel.append(el('p','Check the destination, standards and files. No repository has been created yet.','creator-lead'));
    summary(data);
    panel.append(el('h2','Standards included'));
    const ul=el('ul','');
    for(const r of data.accepted)ul.append(el('li',r.title+' · v'+r.version));
    if(!data.accepted.length)ul.append(el('li','No matching, approved standards.'));
    panel.append(ul);
    if(data.skipped.length)panel.append(el('p','Left out: '+data.skipped.map(x=>x.title+' — '+x.reason.toLowerCase()).join('; ')+'.','micro'));
    if(data.related.length)panel.append(el('h2','Related knowledge'),el('p',data.related.join(' · ')));
    const source=el('p',catalog.branch+' · '+data.revision.slice(0,8)+'. ','micro');
    const link=el('a','Browse team knowledge ↗');link.href=home+'wiki/';link.target='_blank';link.rel='noopener';source.append(link);
    panel.append(source,fileBrowser(data.files),el('code',data.folder,'folder-path'));
    const actions=el('div','','create-actions');
    const target=data.destination;
    const publish=Boolean(target);
    if(publish){
      const label=el('label','Create '+data.meta.visibility+' on '+data.meta.provider+'. Type '+target+' to confirm:');
      const confirm=el('input','');confirm.id='confirm';label.append(confirm);panel.append(label);
    }
    actions.append(button(publish?'Create and push →':'Create local repository →',()=>task(async()=>{
      const result=await api('create',{...request,digest:preview.digest,confirm:$('#confirm')?.value||''});
      catalog.projects.push(result.name);list();await inspect(result.name)
    })),button('Back to edit',describe));
    panel.append(actions,el('p',data.meta.team?'Creates a private project and requests registration. Collection starts only after that PR merges.':publish?'The new remote receives the previewed files.':'Local only. No remote, push or registration. Visibility applies only when creating a hosted repository.','micro'));
  }
  await task(async()=>{
    catalog=await api('catalog');
    if(!catalog.choices.length)throw Error('No project templates are available on the published branch.');
    for(const [i,item] of catalog.choices.entries()){
      const l=el('label','','type-card'),radio=document.createElement('input');
      radio.type='radio';radio.name='type';radio.value=item.id;radio.checked=i===0;
      const words=el('span','');words.append(el('strong',item.title),el('small',item.description));l.append(radio,words);$('#types').append(l)
    }
    const hostChanged=()=>{
      const provider=$('#provider').value;
      $('#ns-title').textContent=provider==='github'?'Organization or account':'Group or subgroup';
      $('#namespace').value=catalog.owners[provider]||'';
      $('#team').disabled=!catalog.team||catalog.remote!==provider;
      $('#team').checked=false;
      $('#visibility').disabled=false;
      $('#namespace').readOnly=false;
      $('#remote').checked=false;
      $('#remote').disabled=catalog.remote!==provider;
      $('#host-info').textContent=!$('#team').disabled?'Local by default. Select Team project to publish privately and request review.':$('#remote').disabled?'Local only. The selected provider sets the CI files. Hosted creation is not configured for this destination.':'Hosted creation is optional. You will review the destination before publishing.';
    };
    $('#provider').value=catalog.default_provider;$('#provider').onchange=hostChanged;hostChanged();
    $('#team').onchange=()=>{
      if(!$('#team').checked){hostChanged();return}
      $('#remote').checked=false;$('#remote').disabled=true;
      $('#namespace').value=catalog.owners[$('#provider').value];$('#namespace').readOnly=true;
      $('#visibility').value='private';$('#visibility').disabled=true;
      $('#host-info').textContent='The team reader needs separate read access. Review the exact destination before publishing.';
    };
    $('#pname').oninput=destination;destination();
    form.elements.type.forEach(input=>input.addEventListener('change',()=>{
      if(form.dataset.example==='true')$('#example').click();
    }));
    form.addEventListener('input',e=>{if(e.target.type!=='radio')form.dataset.example='false'});
    $('#example').onclick=()=>{
      form.dataset.example='true';
      if(!$('#owner').value)$('#owner').value='Data team';
      const samples={'analysis':['weekly-orders','Report order volumes by warehouse for operations.'],'ml-pipeline':['stock-forecast','Forecast tomorrow’s units to help planners schedule staff.'],'python-cli':['check-delivery','Validate a daily order export for the on-call analyst.'],'python-package':['order-metrics','Share consistent order metrics between reporting jobs.'],'streamlit-app':['warehouse-explorer','Show daily warehouse activity for operations leads.']};
      const [name,purpose]=samples[form.elements.type.value];
      $('#pname').value=name;$('#purpose').value=purpose;destination();
      form.querySelector('[type=submit]').focus({preventScroll:true});
    };
    form.onsubmit=e=>{
      e.preventDefault();
      if(working)return;
      request={...Object.fromEntries(new FormData(form)),name:slug(),team:$('#team').checked,remote:$('#remote').checked};
      task(async()=>{preview=await api('preview',request);review(preview)});
    };
    stage(0);list();
    const project=new URLSearchParams(location.search).get('project');
    if(project)await inspect(project);
  });
  if(!catalog || !catalog.choices.length)form.hidden=true;
}
