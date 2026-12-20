// Only loaded in the loopback draft preview. Opening a page never starts a model.
(async function () {
  const panel = document.getElementById('draft-action');
  if (!panel) return;
  const create = (tag, text) => {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  };
  try {
    const res = await fetch('/session', { cache: 'no-store' });
    if (!res.ok) throw Error();
    const { token, agents } = await res.json();
    panel.replaceChildren();
    if (!agents.length) {
      panel.textContent = 'No drafting CLI found. Install and sign in to Cortex Code, Codex or Claude Code, then restart tk preview. For another approved agent, run tk preview --prompt.';
      return;
    }
    const controls = create('div', '');
    const select = create('select', '');
    select.setAttribute('aria-label', 'Drafting agent');
    for (const agent of agents) select.add(new Option(agent.label, agent.name));
    const button = create('button', '');
    button.type = 'button';
    const detail = create('p', '');
    const message = create('p', '');
    message.setAttribute('role', 'status');
    const count = Number(panel.dataset.count);
    function describe() {
      const provider = { cortex: 'Cortex', codex: 'Codex', claude: 'Claude Code' }[select.value] || select.value;
      button.textContent = 'Draft with ' + provider;
      detail.textContent = 'Send readable text from ' + count + (count === 1 ? ' new source' : ' new sources') +
        ' to ' + provider + ' for a cited draft. Use only an approved account. Existing pages won’t change.';
    }
    select.onchange = () => { describe(); message.textContent = ''; };
    describe();
    controls.append(select, button);
    panel.append(controls, detail, message);
    button.onclick = async () => {
      const agent = select.value;
      select.disabled = button.disabled = true;
      const start = Date.now();
      const progress = () => {
        message.textContent = 'Drafting and checking citations… ' + Math.floor((Date.now() - start) / 1000) + 's';
      };
      progress();
      const timer = setInterval(progress, 1000);
      try {
        const response = await fetch('/draft', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Knowledge': token },
          body: JSON.stringify({ agent, stamp: panel.dataset.stamp }),
        });
        const data = await response.json();
        if (!response.ok) {
          const other = agents.find(a => a.name !== 'cortex');
          if (agent === 'cortex' && data.unavailable && other) {
            select.value = other.name;
            describe();
          }
          message.textContent = data.error || 'Refresh the preview and try again.';
          select.disabled = button.disabled = false;
          return;
        }
        message.textContent = 'Draft saved. Opening your review…';
        if (data.notices.length) {
          message.textContent = 'Draft saved. ' + data.notices.slice(0, 2).join(' ') + ' ';
          const link = create('a', 'Review drafts');
          link.href = '/';
          message.append(link);
        } else {
          if (window.location.pathname === '/') window.location.reload();
          else window.location.replace('/');
        }
      } catch {
        message.textContent = 'Lost contact with the preview. Refresh and check for new drafts before retrying.';
      } finally {
        clearInterval(timer);
      }
    };
  } catch {
    panel.textContent = 'Restart tk preview to connect to your local drafting tools.';
  }
})();
