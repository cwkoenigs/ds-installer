// Read-only: the browser never supplies a filesystem path to the knowledge reader.
export function startGuide(form, token) {
  const output = document.querySelector('#advice');
  const receipt = form.querySelector('#receipt');
  const {scaffold, purpose} = form.elements;
  const add = (tag, text, href) => {
    const node = document.createElement(tag);
    node.textContent = text;
    if (href) node.href = href;
    output.append(node);
  };
  async function show(load, label) {
    output.textContent = 'Checking the published branch…';
    for (const input of form.elements) input.disabled = true;
    try {
      const data = await load();
      if (!data?.scaffold || (label && !data.standards)) throw Error('Choose the standards.json created with your project.');
      const {project, scaffold: kind, purpose: task, standards} = data;
      const res = await fetch('/guide', {method:'POST', headers:{'Content-Type':'application/json','X-Knowledge':token},
        body:JSON.stringify({project, scaffold:kind, purpose:task, standards})});
      const info = await res.json();
      if (!res.ok) throw Error(info.error || 'Could not read guidance.');
      scaffold.value = kind; purpose.value = task || '';
      output.replaceChildren();
      add('h2', label || 'Current guidance');
      add('small', (project ? project+' · ' : '')+kind+' · published '+info.revision.slice(0,8));
      if (info.changes) {
        if (!info.changes.length) add('p','No version or scope changes since creation.');
        for (const c of info.changes) {
          const versions = [c.before,c.after].filter(Boolean).map(v=>'v'+v).join(' → ');
          add('p', c.change+': '+c.title+' · '+versions);
        }
      }
      add('h3','Approved for this project type');
      if (!info.accepted.length) add('p','None yet.');
      for (const r of info.accepted) add('a',r.title+' · v'+r.version,'../standards/'+r.id+'/');
      const proposed = info.skipped.filter(r=>r.reason==='Proposed');
      if (proposed.length) add('h3','Awaiting review');
      for (const r of proposed) add('a',r.title+' · proposed, not applied','../standards/'+r.id+'/');
      if (info.references?.length) {
        add('h3','Reference library · not policy');
        for (const r of info.references) add('a',r.title+' · '+[r.status,...r.warnings].join(' · '),'../library/'+r.id+'/');
      }
      if (info.sources?.length) {
        add('h3','Project evidence · not policy');
        for (const source of info.sources) {
          add('a',source.repo+' · '+source.revision.slice(0,8),'../sources/'+source.page+'/');
          if (source.passages.length) add('p',source.passages[0]);
        }
      }
      add('h3','Related reading');
      if (!info.topics.length) add('p','No matching keywords. Relevant work may use different terms.');
      for (const t of info.topics) add('a',t.title+(t.warnings?.length?' · '+t.warnings.join(' · '):''),'../wiki/'+t.id+'/');
      add('a','Browse the full topic index →','../wiki/');
    } catch (error) { output.textContent = error.message; }
    finally { for (const input of form.elements) input.disabled = false; }
  }
  form.oninput = () => output.replaceChildren();
  form.onsubmit = event => {
    event.preventDefault();
    show(()=>({scaffold:scaffold.value,purpose:purpose.value}));
  };
  form.querySelector('#try-guide').onclick = () => show(()=>({
    scaffold:'ml-pipeline', project:'stock-forecast', purpose:'Forecast warehouse demand', standards:{}
  }), 'Example · a project that started with no standards');
  receipt.onchange = () => {
    const file = receipt.files[0];
    if (file) show(async()=>JSON.parse(await file.text()), 'Since this project started');
    receipt.value = '';
  };
  const name = new URLSearchParams(location.search).get('project');
  if (name) show(async()=>{
    const res = await fetch('/projects', {method:'POST',headers:{'X-Knowledge':token,'Content-Type':'application/json'},
      body:JSON.stringify({action:'inspect',name})});
    const result = await res.json();
    if (!res.ok) throw Error(result.error);
    return result.meta;
  }, 'Since this project started');
}
