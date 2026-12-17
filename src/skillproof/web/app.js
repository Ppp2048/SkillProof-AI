'use strict';
const $ = id => document.getElementById(id);
let examples;
function show(value) {
  const box = $('output'); box.replaceChildren();
  if (value.error) { const p = document.createElement('p'); p.className = 'error'; p.textContent = value.error; box.append(p); return; }
  if (value.sections) {
    for (const [section, records] of Object.entries(value.sections)) {
      const group = document.createElement('div'); group.className = 'group';
      const title = document.createElement('h4'); title.textContent = section; group.append(title);
      for (const record of records) { const row = document.createElement('div'); row.className = 'record';
        const strong = document.createElement('strong'); strong.textContent = record.value;
        const quote = document.createElement('p'); quote.textContent = '“' + record.evidence.quote + '”';
        const ref = document.createElement('small'); ref.textContent = record.evidence.source_path + ' · offsets ' + record.evidence.start + '–' + record.evidence.end;
        row.append(strong, quote, ref); group.append(row); } box.append(group);
    }
    const foot = document.createElement('p'); foot.className = 'hint'; foot.textContent = value.missing_information; box.append(foot);
  } else {
    const badge = document.createElement('div'); badge.className = 'badge'; badge.textContent = value.evidence_category.replaceAll('_',' ');
    const p = document.createElement('p'); p.textContent = value.rationale;
    const block = document.createElement('blockquote'); block.textContent = '“' + value.evidence.quote + '”';
    const ref = document.createElement('small'); ref.textContent = value.evidence.source_path + ' · offsets ' + value.evidence.start + '–' + value.evidence.end;
    box.append(badge, p, block, ref);
  }
}
async function post(path, payload, button) { button.disabled = true; try { const response = await fetch(path, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}); show(await response.json()); } catch { show({error:'Could not reach the local demo server.'}); } finally { button.disabled = false; } }
function choose() { const x = examples.assessments[$('example').value]; $('skill').value=x.skill; $('evidence').value=x.evidence; }
document.querySelectorAll('.tab').forEach(tab => tab.addEventListener('click', () => { document.querySelectorAll('.tab').forEach(x => { x.classList.toggle('active',x===tab); x.setAttribute('aria-selected',x===tab); }); $('extract-input').hidden=tab.dataset.tab!=='extract'; $('assess-input').hidden=tab.dataset.tab!=='assess'; $('output').replaceChildren(); }));
$('extract-btn').addEventListener('click', e => post('/api/extract',{text:$('profile').value},e.currentTarget));
$('assess-btn').addEventListener('click', e => post('/api/assess',{example:$('example').value,skill:$('skill').value,evidence:$('evidence').value},e.currentTarget));
$('example').addEventListener('change',choose);
fetch('/api/examples').then(r => { if(!r.ok) throw Error(); return r.json(); }).then(data => { examples=data; $('profile').value=data.profile; for(const k of Object.keys(data.assessments)){ const o=document.createElement('option'); o.value=k; o.textContent=k.replaceAll('_',' '); $('example').append(o); } choose(); }).catch(()=>show({error:'Unable to load fictional examples.'}));
