/* PolicyKit boundary for Kevin's original interface (cca07ca).
 * The original layout, renderers, and interaction code stay in index.html/flow.js.
 * This adapter owns authentication, persistence, and user-initiated backend calls.
 */
(() => {
  const nativeFetch = window.fetch.bind(window);
  const PK = { initialized: false, readOnly: true, context: {}, csrf: '', requests: 0,
    allowProjection: false, lastRunId: null, lastArtifact: null, kind: "platform", configuration: {}, generating: false, initialState: null };
  const status = document.getElementById('pk-status');
  const parentMessage = (type, data = {}) => window.parent.postMessage({ source: 'policykit-authoring', type, ...data }, location.origin);
  function setStatus(text, error = false) { status.textContent = text; status.classList.toggle('error', error); }
  function controls() {
    document.getElementById('pk-save').disabled = PK.readOnly || PK.requests > 0;
    document.getElementById('pk-details').disabled = PK.requests > 0;
    document.getElementById('pk-example').disabled = PK.readOnly || PK.requests > 0;
    $sendBtn.disabled = !PK.initialized || PK.readOnly || !PK.context.live_authoring || PK.requests > 0 || PK.generating;
    if (PK.readOnly || !PK.context.live_generation || PK.generating) $summaryGenBtn.disabled = true;
  }
  async function request(path, payload) {
    PK.requests++;
    controls();
    try {
      const res = await nativeFetch('/api/app/' + path, { method: payload === undefined ? 'GET' : 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': PK.csrf }, body: payload === undefined ? undefined : JSON.stringify(payload) });
      const data = await res.json();
      if (!res.ok) throw new Error(typeof data === 'string' ? data : Array.isArray(data) ? data.join(' ') : data.detail || 'The request could not be completed.');
      return data;
    } finally { PK.requests--; controls(); }
  }
  function snapshot() {
    const messages = S.messages.map(m => {
      const text = m.content?.[0]?.text || '';
      if (m.role === 'user') return { role: 'user', text };
      let reply; try { reply = JSON.parse(text); } catch { reply = { reply: text }; }
      return { role: 'assistant', text: reply.reply || text, options: reply.options, matrix: reply.matrix,
        visualization: reply.visualization, show_form: reply.show_form, show_matrix: reply.show_matrix, generate_ready: reply.generate_ready };
    });
    const form = S.form || { policy_type: '', blocks: [], fields: [] };
    const flow = FS.current?.flow || FS.flow;
    return { version: 1, form, messages, approvals: Object.fromEntries(FS.approved),
      ...(flow && S.form ? { flow, flow_hash: JSON.stringify(form) } : {}),
      ...(PK.initialState?.script_form_hash ? { script_form_hash: PK.initialState.script_form_hash } : {}),
      original: { messageEdits: FS.messageEdits, acceptedDrafts: [...FS.acceptedDrafts], userTouchedFields: [...S.userTouchedFields],
        fieldBaselineValues: S.fieldBaselineValues, pendingFieldChanges: S.pendingFieldChanges,
        expandedBlocks: [...S.expandedBlocks], expandDecided: [...S.expandDecided], branchIndex: S.branchIndex,
        level: FS.level, stepId: FS.stepId, policyView: currentPolicyView(), lastRunId: PK.lastRunId,
        community_context: { description: S.community?.description || '', member_count: Number(S.community?.member_count || 0), channels: S.community?.channels || [] },
        annotations: { category: document.getElementById('tl-category').value, specificity: document.getElementById('tl-specificity').value, notes: document.getElementById('tl-notes').value } } };
  }
  function tellParent(type) { parentMessage(type, { state: snapshot(), suggestedName: S.lastPolicyName || defaultPolicyName() }); }
  function restore(state) {
    PK.allowProjection = false;
    PK.initialState = state;
    const original = state?.original || {};
    S.messages = (state?.messages || []).map(m => ({ role: m.role, content: [{text: m.role === 'user' ? m.text : JSON.stringify({reply: m.text, options: m.options, matrix: m.matrix, visualization: m.visualization, show_matrix: m.show_matrix ?? !!m.matrix, show_form: m.show_form})}] }));
    $messages.innerHTML = '';
    if (!S.messages.length) addAsstBubble("Hi! I'm your PolicyKit assistant. What are you trying to set up or solve for your community?");
    else S.messages.forEach(m => {
      if (m.role === 'user') addUserBubble(m.content[0].text);
      else { const reply = JSON.parse(m.content[0].text); addAsstBubble(reply.reply, reply.options, reply.show_matrix ? reply.matrix : null); }
    });
    if (state?.form?.blocks?.length || state?.form?.fields?.length) {
      S.form = state.form;
      FS.policyType = S.form.policy_type;
      FS.formRef = S.form;
      FS.hash = treeHash(S.form);
      FS.flow = state.flow && state.flow_hash === JSON.stringify(S.form) ? state.flow : fallbackProjection(S.form);
      FS.cache = new Map([[FS.hash, FS.flow]]);
      FS.status = 'agent';
      showDefinitionTree(S.form);
    }
    FS.approved = new Map(state?.original ? Object.entries(state.approvals || {}) : []);
    FS.messageEdits = original.messageEdits || {};
    FS.acceptedDrafts = new Set(original.acceptedDrafts || []);
    S.userTouchedFields = new Set(original.userTouchedFields || []);
    S.fieldBaselineValues = original.fieldBaselineValues || S.fieldBaselineValues;
    S.pendingFieldChanges = original.pendingFieldChanges || {};
    S.expandedBlocks = new Set(original.expandedBlocks || [...S.expandedBlocks]);
    S.expandDecided = new Set(original.expandDecided || [...S.expandDecided]);
    S.branchIndex = original.branchIndex || {};
    FS.level = original.level || 1;
    FS.stepId = original.stepId || null;
    PK.lastRunId = original.lastRunId || null;
    Object.entries(original.annotations || {}).forEach(([key, value]) => { const el = document.getElementById('tl-' + key); if (el) el.value = value; });
    setPolicyView(original.policyView || 'flow');
    updateConfirmBtn();
    if (S.form) renderTree(S.form);
    controls();
  }
  function setCommunity(context, saved) {
    const base = context.community || {};
    S.community = { ...base, description: saved?.description || base.description || '', channels: (base.channels || []).map(c => typeof c === 'string' ? c : c.name), platform: base.platform ? base.platform[0].toUpperCase() + base.platform.slice(1) : '', channel_map: Object.fromEntries((base.channels || []).filter(c => typeof c === 'object').map(c => [c.name, c.id])), role_map: {} };
    document.getElementById('cf-platform').value = S.community.platform;
    document.getElementById('cf-name').value = S.community.name || '';
    document.getElementById('cf-members').value = S.community.member_count || '';
    document.getElementById('cf-desc').value = S.community.description || '';
    document.getElementById('cf-roles').value = (S.community.roles || []).join(', ');
    document.getElementById('cf-channels').value = (S.community.channels || []).join(', ');
    // Identity and permissions come from the signed-in community; descriptive context remains editable.
    ['cf-platform', 'cf-name', 'cf-roles', 'cf-channels'].forEach(id => { document.getElementById(id).disabled = true; });
    updateContextLabels(S.community.platform);
    $communityLabel.textContent = [S.community.platform, S.community.name].filter(Boolean).join(' · ');
    $communityToggle.classList.add('set');
  }
  function initialize(data) {
    if (PK.initialized) return;
    PK.initialized = true;
    PK.readOnly = data.readOnly;
    PK.kind = data.kind || "platform";
    PK.configuration = data.configuration || {};
    PK.context = {...data.context, live_generation: data.context.live_generation && PK.kind === "platform"};
    PK.csrf = data.csrf;
    document.body.classList.toggle('pk-readonly', PK.readOnly);
    document.getElementById('pk-policy-name').textContent = data.name || 'New policy';
    setCommunity(data.context, data.state?.original?.community_context);
    restore(data.state);
    setStatus(PK.readOnly ? 'Read only' : data.context.live_authoring ? 'Live assistant ready' : 'Configure a backend API key to enable chat');
    if (PK.kind !== 'platform' && !PK.readOnly) setStatus('Code generation currently supports Slack platform policies. You can still edit this policy’s code.');
    if (data.context.community?.context_error) setStatus(data.context.community.context_error, true);
    if (!data.state?.form?.blocks?.length && data.hasCode) addAsstBubble('This policy has saved code but no authoring conversation yet. Open Policy details & code to review it.');
    controls();
    parentMessage('initialized');
  }
  window.addEventListener('message', e => {
    if (e.origin !== location.origin || e.source !== window.parent || e.data?.source !== 'policykit-shell') return;
    if (e.data.type === 'initialize') initialize(e.data);
    if (e.data.type === 'saved') { document.getElementById('pk-policy-name').textContent = e.data.name; setStatus('Draft saved'); }
    if (e.data.type === 'error') setStatus(e.data.message, true);
    if (e.data.type === 'example' && !PK.readOnly) { restore(e.data.state); S.lastPolicyName = e.data.name; setStatus('Example loaded — no model calls'); }
  });
  document.getElementById('pk-save').addEventListener('click', () => tellParent('save'));
  document.getElementById('pk-details').addEventListener('click', () => tellParent('details'));
  document.getElementById('pk-example').addEventListener('click', () => parentMessage('example'));
  document.addEventListener('click', e => {
    if (e.target.closest('#tl-new-btn')) { e.preventDefault(); e.stopImmediatePropagation(); parentMessage('new'); }
    if (e.target.closest('#cf-clear-btn')) { e.preventDefault(); e.stopImmediatePropagation(); setCommunity(PK.context, {}); }
  }, true);
  // Original rendering may re-enable buttons; enforce backend capabilities after it finishes.
  const originalGate = setGenerateGate;
  setGenerateGate = ready => { originalGate(ready && !PK.readOnly && PK.context.live_generation && !PK.generating); };
  const originalSend = sendMessage;
  sendMessage = async (...args) => {
    if (PK.readOnly || !PK.context.live_authoring || PK.generating) return;
    try { await originalSend(...args); } finally { controls(); }
  };
  const originalOpenCode = openCodeModal;
  openCodeModal = (script, error) => {
    originalOpenCode(script, error);
    $codeDeployBtn.hidden = PK.readOnly;
    $codeDeployBtn.disabled = !!error || PK.lastArtifact?.status !== "completed";
    let note = document.getElementById('pk-result-note');
    if (!note) { note = document.createElement('p'); note.id = 'pk-result-note'; document.getElementById('code-modal-body').before(note); }
    note.textContent = error ? 'Testing did not pass. Review the report in Scenario tests before installing.' : 'Passed PolicyKit runtime scenarios. Not installed until you choose Install.';
    if (!error && PK.lastArtifact?.result?.capabilities) note.textContent += ' Permissions: ' + PK.lastArtifact.result.capabilities.join(', ') + '.';
  };
  // Fields become read-only for installed policies without changing the original viewing controls.
  if (typeof MutationObserver !== 'undefined') new MutationObserver(() => {
    if (!PK.readOnly) return;
    document.querySelectorAll('#summary-section input, #summary-section textarea, #summary-section select, #community-form input, #community-form select').forEach(el => { el.disabled = true; });
  }).observe(document.getElementById('main'), {childList: true, subtree: true});

  async function pipeline(policyText) {
    if (PK.generating || PK.readOnly || !PK.context.live_generation) throw new Error('Generation is not available.');
    PK.generating = true;
    controls();
    try {
      PK.lastArtifact = null;
      let run = await request('agent/runs', {mode: 'generate', policy_text: policyText, policy_name: S.lastPolicyName || defaultPolicyName(), policy_kind: PK.kind, configuration: PK.configuration, authoring: snapshot()});
      PK.lastRunId = run.id;
      const deadline = Date.now() + 700000;
      while (['queued', 'running'].includes(run.status)) {
        if (Date.now() > deadline) throw new Error('The run is still pending. Check Scenario tests for its saved report.');
        await new Promise(resolve => setTimeout(resolve, 1500));
        run = await request('agent/runs/' + PK.lastRunId);
      }
      const stages = run.result?.stages || {};
      const output = stages.script?.output;
      const revised = stages.revise?.output;
      const script = typeof revised === 'string' ? revised : revised?.final_script || revised?.script || (typeof output === 'string' ? output : output?.script || output?.code || output?.raw_output);
      PK.lastArtifact = run;
      if (script) parentMessage('generated', {script, state: snapshot(), name: S.lastPolicyName, description: policyText});
      const target = run.community_name || PK.context.community?.name || 'this community';
      $codeDeployBtn.textContent = PK.context.community?.demo ? 'Install in playground' : `Install in ${target}`;
      document.getElementById('pk-install-note').textContent = `This exact script has been tested in a simulated community. Installing enables it and its scheduled work in ${target}.`;
      return {script: script || '', success: run.status === 'completed', error: run.result?.error || (run.status === 'failed' ? 'The generated script did not pass its tests. Its saved report is available in Scenario tests.' : null)};
    } finally { PK.generating = false; controls(); }
  }

  // Adapt the original request vocabulary to the authenticated Django API.
  window.fetch = async (input, init = {}) => {
    if (typeof input !== 'string' || !['/chat', '/flow', '/resolve_field', '/generate', '/run_pipeline', '/log/annotate', '/deploy_to_policykit'].includes(input)) return nativeFetch(input, init);
    const body = JSON.parse(init.body || '{}');
    if (input === '/deploy_to_policykit') {
      const run = PK.lastArtifact;
      if (PK.readOnly || !run || run.status !== 'completed' || run.result?.runtime !== 'policykit-script-v2' || run.result?.script !== body.script)
        throw new Error('Generate and pass the PolicyKit scenarios before installing this script.');
      const installed = await request(`agent/runs/${run.id}/install`, {confirm: true});
      parentMessage('installed', {policy_id: installed.policy_id});
      return new Response(JSON.stringify(installed), {headers: {'Content-Type': 'application/json'}});
    }
    if (PK.readOnly && input !== '/flow') throw new Error('This policy is read only.');
    let result;
    if (input === '/chat') {
      const state = snapshot();
      const message = state.messages.pop()?.text;
      try {
        result = await request('agent/authoring/chat', {state, message});
        PK.allowProjection = true;
        setStatus('Draft updated');
      } catch (error) {
        S.messages.pop();
        $input.value = message || '';
        setStatus(error.message, true);
        throw error;
      }
    } else if (input === '/flow') {
      // Opening a saved policy or a sample never spends model tokens.
      if (!PK.allowProjection || PK.readOnly || !PK.context.live_authoring) result = {flow: fallbackProjection(body.form)};
      else {
        PK.allowProjection = false;
        result = await request('agent/authoring/flow', {state: snapshot()});
      }
    } else if (input === '/resolve_field') {
      result = await request('agent/authoring/resolve-field', {state: snapshot(), block_id: body.block.id, field_name: body.field.name, input_text: body.input_text});
    } else if (input === '/generate') {
      if (!PK.context.live_generation || PK.generating) throw new Error('Configure the backend API key before generating.');
      result = await request('agent/authoring/generate', {state: snapshot(), policy_name: body.form.policy_name});
    } else if (input === '/run_pipeline') result = await pipeline(body.policy_text);
    else if (input === '/log/annotate') {
      document.getElementById('tl-saved-msg').textContent = '✓ Added to draft — use Save draft to keep it';
      result = {saved_to_draft: true};
    }
    return new Response(JSON.stringify(result), {headers: {'Content-Type': 'application/json'}});
  };
  // Do not submit anything during boot. The React shell supplies session context.
  $sendBtn.disabled = true;
  $summaryGenBtn.disabled = true;
  parentMessage('ready');
})();
