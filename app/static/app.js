/** Return the page element with the given ID. */
const $ = (id) => document.getElementById(id);
let cases = [];
let current = null;
/** Escape HTML-sensitive characters, displaying missing values as Unknown. */
const esc = (value) => String(value ?? 'Unknown').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
/** Convert an underscore-separated value into a readable title. */
const title = (s) => s.replaceAll('_',' ').replace(/\b\w/g, c => c.toUpperCase());
/** Build authorization headers from the bearer token saved for this session. */
const headers = () => {
  const token = sessionStorage.getItem('sentinel-token');
  return token ? {Authorization: `Bearer ${token}`} : {};
};
/** Fetch JSON, retry once with an entered token after HTTP 401, and surface API errors. */
async function request(path, options={}) {
  let r = await fetch(path, {...options, headers:{...headers(),...options.headers}});
  if (r.status === 401) {
    const token = window.prompt('Enter the local API bearer token:');
    if (token) {sessionStorage.setItem('sentinel-token',token); r=await fetch(path,{...options,headers:{...headers(),...options.headers}});}
  }
  const body = await r.json();
  if (!r.ok) throw new Error(typeof body.detail === 'string' ? `${body.detail}${body.service ? ` (${body.service})` : ''}` : 'Check the transaction reference and retry.');
  return body;
}
/** Display an explanation, evidence, and provenance with its live or saved status. */
function render(data, live=false) {
  if (!data.risk_summary) throw new Error('This saved run did not produce an explanation. Use Explain live to retry.');
  current=data;
  $('result').hidden=false;
  $('case-id').textContent=data.transaction_id;
  $('transaction').value=data.transaction_id;
  const selected=cases.find(c => c.transaction_id === data.transaction_id);
  $('case-kind').textContent=selected ? `Validation · ${selected.fraud_label ? 'fraud-labelled' : 'genuine-labelled'}` : 'Live transaction';
  $('response-mode').textContent=live ? 'Live response · evidence validated' : 'Saved live evaluation · replay';
  $('summary').textContent=data.risk_summary;
  $('action').textContent=title(data.recommended_action);
  $('rationale').textContent=data.action_rationale;
  $('reason-count').textContent=String(data.reason_codes.length).padStart(2,'0');
  $('reasons').innerHTML=data.reasons.length ? data.reasons.map(r => `<div class="reason"><span class="reason-icon">!</span><div><code>${esc(r.code)}</code><h3>${esc(r.description)}</h3><p>${Object.entries(r.observed).map(([k,v]) => `${esc(k)}: ${esc(v)}`).join(' · ')}</p></div></div>`).join('') : '<p class="context-note">No saved reason codes fired. Missing information still requires review.</p>';
  const tx=data.context.transaction;
  const graph=data.context.neighbourhood;
  const amount=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'}).format(tx.amount_paise/100);
  const when=new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'}).format(new Date(tx.transaction_time));
  const facts=[['Amount',amount],['Payment channel',tx.payment_channel],['Merchant category',title(tx.merchant_category)],['Authorisation · IST',when],['Feature version',tx.features.feature_version]];
  $('facts').innerHTML=facts.map(([k,v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('');
  $('prior').textContent=graph.prior_customer_payments;
  $('devices').textContent=graph.prior_customer_devices;
  $('peers').textContent=graph.device_peer_count;
  $('graph-note').textContent=`${graph.snapshot_payments.toLocaleString()} payments in the task 2 sample. Snapshot age: ${graph.snapshot_age_days ?? 'unknown'} days at authorisation.`;
  $('source-count').textContent=String(data.cited_sources.length).padStart(2,'0');
  $('sources').innerHTML=data.cited_sources.map((s,i) => `<article class="source"><span class="source-number">${String(i+1).padStart(2,'0')}</span><div><div class="source-head"><h3>${esc(s.title)}</h3><span class="verified">✓ Source + quote verified</span></div><p class="source-meta">${esc(s.document_id)} · CHUNK ${s.chunk_number} · ${esc(s.chunk_id)}</p><blockquote>“${esc(s.quote)}”</blockquote><details><summary>Inspect full retrieved chunk · ${s.is_synthetic ? 'synthetic teaching material' : 'source material'}</summary><p>${esc(s.text)}</p><p>Cosine similarity: ${s.retrieval_score}. This is a retrieval score, not a fraud probability.</p></details></div></article>`).join('');
  $('limitations').textContent=data.limitations.join(' ');
  $('provenance').textContent=`${data.provenance.llm_model} via EURI · ${(data.provenance.elapsed_ms/1000).toFixed(1)}s · labels excluded from LLM`;
}
/** Fetch and render a saved explanation, displaying any failure in the error panel. */
async function loadCase(id) {
  $('error').hidden=true;
  try {render(await request(`/examples/${encodeURIComponent(id)}`));} catch(e) {showError(e);}
}
/** Show an error message in the investigation interface. */
function showError(error) {$('error').hidden=false; $('error').textContent=error.message;}
/** Load the saved explanation selected in the case picker. */
$('sample').addEventListener('change',e => {if(e.target.value) loadCase(e.target.value);});
/** Validate the transaction ID, request a live explanation, and restore button state. */
$('explain').addEventListener('click',async () => {
  const id=$('transaction').value.trim();
  if(!/^TX_\d{10}$/.test(id)) return showError(new Error('Use a transaction reference such as TX_0000082609.'));
  $('error').hidden=true;
  $('explain').disabled=true;
  $('explain').textContent='Gathering evidence…';
  $('response-mode').textContent='Reading Supabase, Neo4j and Qdrant…';
  try {render(await request('/explain',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({transaction_id:id})}),true);}
  catch(e) {showError(e); $('response-mode').textContent=current ? 'Previous response retained · live request failed' : 'Live request failed';}
  finally {$('explain').disabled=false; $('explain').innerHTML='Explain live <span>↗</span>';}
});
/** Populate saved cases, load a successful example, and display retrieval performance. */
async function init() {
  try {
    const report=await request('/examples');
    cases=report.cases || [];
    $('total').textContent=String(report.successful || 0).padStart(2,'0');
    $('sample').innerHTML='<option value="">Select a case</option>'+cases.map(c => `<option value="${esc(c.transaction_id)}">${esc(c.transaction_id)} · ${c.fraud_label ? 'Fraud' : 'Genuine'}</option>`).join('');
    const defaultCase=cases.find(c=>c.http_status===200 && c.fraud_label===1) || cases.find(c=>c.http_status===200);
    if(defaultCase) {$('sample').value=defaultCase.transaction_id; await loadCase(defaultCase.transaction_id);}
    else {$('case-id').textContent='Ready to investigate';}
    const r=await request('/retrieval-report');
    $('hit').textContent=r.questions ? `${Math.round(100*r.hit_at_5)}%` : '—';
  } catch(e) {showError(e);}
}
init();
