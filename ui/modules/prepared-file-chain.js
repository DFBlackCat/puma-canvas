import { phoneDisplayName } from "/modules/text.js";

// Preparation only. No calls to devices, Appium, saving scenarios or starting runs.
export function bindPreparedFileChain({ $, state, api, isScenarioDirty, closePopovers }) {
  const opener = $("#prepare-test-image");
  if (!opener || !state.config || state.config.preview) return;
  opener.hidden = false;
  opener.onclick = () => {
    closePopovers();
    const dlg = $("#aux-dialog"), body = $("#aux-dialog-body");
    $("#aux-dialog-title").textContent = "Prepare a test image";
    body.innerHTML = `<section data-file-preparation>
      <p>Generate a reference PNG on this computer for one saved step. Download it with a receipt after Canvas checks its bytes. Nothing goes to the phone.</p>
      <label class="ic-check-file">Saved step and intended phone
        <select data-file-step><option value="">Choose a step…</option></select></label>
      <label class="ic-check-file">Image seed
        <input type="number" min="0" max="2147483647" step="1" data-file-seed></label>
      <button type="button" class="ic-pill" data-make-test-file disabled>Create picture</button>
      <label class="ic-check-file">Prepared picture
        <select data-file-receipt disabled><option value="">Choose a picture…</option></select></label>
      <button type="button" class="ic-pill" data-pack-test-file disabled>Check and download</button>
      <p data-file-result aria-live="polite"></p></section>`;
    const section=$("[data-file-preparation]",body), step=$("[data-file-step]",section), seed=$("[data-file-seed]",section);
    const make=$("[data-make-test-file]",section), choose=$("[data-file-receipt]",section), pack=$("[data-pack-test-file]",section);
    const status=$("[data-file-result]",section);
    const scenario=state.scenario;
    const savedData=JSON.stringify(scenario);
    const usable = Boolean(scenario.id && Number.isInteger(scenario.revision) && scenario.revision>0 && !isScenarioDirty());
    const byId = id => state.devices.filter(d=>d.id===id);
    const scopes = new Map();
    for (const [idx,node] of (usable ? scenario.nodes : []).entries()) {
      const phones=byId(node.device_id);
      if (node.kind !== "action" || phones.length!==1 || !phones[0].active_epoch_id) continue;
      const phone=phones[0];
      scopes.set(node.id,{scenario_id:scenario.id,revision:scenario.revision,node_id:node.id,
        actor_id:phone.id,epoch_id:phone.active_epoch_id});
      step.add(new Option(`Step ${idx+1} · ${node.label || node.action_id} · ${phoneDisplayName(phone,state.devices)}`,node.id));
    }
    seed.value=String(Number.isInteger(scenario.seed)&&scenario.seed>=0&&scenario.seed<=2147483647?scenario.seed:1);
    if (!scopes.size) status.textContent = "Save the plan with an action assigned to a registered phone first.";
    let receipts=new Map(), seq=0, key="";
    const current = (nr, scope) => {
      if (!dlg.open || !section.isConnected || nr!==seq || scopes.get(step.value)!==scope) return false;
      const p=byId(scope.actor_id);
      if (JSON.stringify(state.scenario)!==savedData || isScenarioDirty()
          || p.length!==1 || p[0].active_epoch_id!==scope.epoch_id) {
        make.disabled=choose.disabled=pack.disabled=true;
        status.textContent="The plan or phone registration changed. Close this window and reopen the saved step."; return false;
      }
      return true;
    };
    const blankReceipts=()=>{ receipts=new Map(); choose.replaceChildren(new Option("Choose a picture…","")); choose.disabled=pack.disabled=true; };
    const addItem=r=>{
      // Never render user strings as markup, and never select by filename/position.
      if (receipts.has(r.preparation_id)) return;
      receipts.set(r.preparation_id,r);
      choose.add(new Option(`Seed ${r.seed} · ${r.preparation_id}`,r.preparation_id)); choose.disabled=false;
    };
    step.onchange=async()=>{
      const nr=++seq, scope=scopes.get(step.value);
      blankReceipts(); key=""; make.disabled=!scope; status.textContent="";
      if (!scope) return;
      try {
        const data=await api("prepared-files/list",{scope});
        if (current(nr,scope)) {
          for (const r of data.items) addItem(r);
          status.textContent=receipts.size ? "Choose a saved picture, or create another." : "No picture prepared for this saved step.";
        }
      } catch(e) { if(current(nr,scope)) status.textContent=e.message; }
    };
    choose.onchange=()=>{ ++seq; make.disabled=!scopes.has(step.value); pack.disabled=!receipts.has(choose.value); status.textContent=""; };
    seed.oninput=()=>{ key=""; };
    make.onclick=async()=>{
      const nr=++seq, scope=scopes.get(step.value);
      const n=seed.valueAsNumber;
      if (!scope || !current(nr,scope)) return;
      if (!Number.isInteger(n)||n<0||n>2147483647) { status.textContent="Use a whole-number seed from 0 to 2147483647."; return; }
      if (!key) key=crypto.randomUUID().replaceAll("-","");
      make.disabled=true; pack.disabled=true;
      try {
        const r=await api("prepared-files/create",{scope,seed:n,request_id:key});
        if (!current(nr,scope)) return;
        if (n!==seed.valueAsNumber) { addItem(r); status.textContent="The earlier seed was prepared. Create the new one when ready."; return; }
        addItem(r); choose.value=r.preparation_id; key=""; pack.disabled=false;
        status.textContent="Picture prepared on this computer. SHA-256: "+r.sha256;
      } catch(e) { if(current(nr,scope)) status.textContent=e.message; }
      finally { if(current(nr,scope)) {make.disabled=false; pack.disabled=!receipts.has(choose.value);} }
    };
    pack.onclick=async()=>{
      const nr=++seq, scope=scopes.get(step.value), ref=receipts.get(choose.value);
      if (!scope||!ref||!current(nr,scope)) return;
      pack.disabled=true;
      try {
        const res=await fetch("/api/prepared-files/pack",{method:"POST",headers:{
          "Content-Type":"application/json","X-PUMA-Token":state.config.token},body:JSON.stringify({scope,receipt:ref})});
        if (!res.ok) {
          const errBody = await res.json().catch(() => null);
          throw new Error(errBody?.error || "The image could not be checked.");
        }
        const blob=await res.blob();
        if (!current(nr,scope)||choose.value!==ref.preparation_id) return;
        const url=URL.createObjectURL(blob), a=document.createElement("a");
        a.href=url; a.download="prepared-image-"+ref.preparation_id+".zip";
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(()=>URL.revokeObjectURL(url),1500);
        status.textContent="The saved bytes matched; your reference ZIP download was requested. No phone activity was recorded.";
      } catch(e) { if(current(nr,scope)) status.textContent=e.message; }
      finally { if(current(nr,scope)) pack.disabled=!receipts.has(choose.value); }
    };
    dlg.addEventListener("close",()=>{ ++seq; if (section.isConnected) $("#more-btn")?.focus(); },{once:true});
    dlg.showModal();
    (scopes.size?step:$("#aux-dialog-close")).focus();
  };
}
