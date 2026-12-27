"use strict";
const $ = id => document.getElementById(id);
let token = "", epoch = "", cursor = 0, state = {}, timer, syncing = false, pairing = false;
let online = false, acting = false, selectedRating = 0, previousRating = null;
let generation = 0, memoryGuard = null, guardTimer;
let settingsOpen=false, settingsRevision="", settingsInitial=null;
const tags = new Set(["user","ai","thinking","think_header","sep","tool","sys"]);
const credentialKey = "cloudCatDeviceToken.v1";
const stored = () => { try {
  localStorage.removeItem("cloudCatPair"); // Forget codes from the old version.
  return localStorage.getItem(credentialKey) || "";
} catch (_) { return ""; } };
function remember(value) { try {
  if(value) localStorage.setItem(credentialKey,value);
  else localStorage.removeItem(credentialKey);
  return true;
} catch (_) { return false; } }
async function request(path, options={}) {
  const controller = new AbortController();
  const timeout = setTimeout(()=>controller.abort(),15000);
  try {
    const response = await fetch(path,{...options,cache:"no-store",signal:controller.signal,headers:{Authorization:"Bearer "+token,...options.headers}});
    const data = await response.json();
    if(!response.ok) { const err = new Error(data.message || "Connection failed."); err.status=response.status; throw err; }
    return data;
  } finally {clearTimeout(timeout);}
}
function showPair(message="") {
  generation++; clearTimeout(timer); clearMemoryGuard(); online=false; token=""; remember("");
  settingsOpen=false;settingsInitial=null;settingsRevision="";
  $("settings-page").hidden=true;$("settings-open").hidden=true;
  $("pair").hidden=false; $("app").hidden=true; $("unpair").hidden=true;
  $("connection").textContent="Connect to your PC"; $("connection").classList.remove("online");
  $("pair-error").textContent=message; $("code").value="";
}
function showConnected() {
  $("pair").hidden=true; $("app").hidden=settingsOpen; $("unpair").hidden=false;
  $("settings-page").hidden=!settingsOpen;$("settings-open").hidden=false;
  $("settings-open").textContent=settingsOpen?"Chat":"Settings";
  $("connection").textContent="Connected · private session"; $("connection").classList.add("online");
}
function setOnline(value) {
  online=value;
  if(value) showConnected();
  else { clearMemoryGuard(); $("connection").textContent="Disconnected · reconnecting…"; $("connection").classList.remove("online"); }
  controls();
}
function controls() {
  const ready=online && !acting, text=$("message").value.trim().length>0;
  $("send").disabled=!(ready && state.can_send && text);
  $("stop").disabled=!(ready && state.can_stop);
  $("interrupt").disabled=!(ready && state.can_interrupt && text);
  $("loop").disabled=!(ready && state.can_send);
  $("rate").disabled=!(ready && state.can_rate && selectedRating);
  $("skip").disabled=!(ready && state.can_rate);
  memoryControls(ready);
  settingsControls();
  $("message-label").textContent=state.running ? "Live intervention ♡" : "Your message ♡";
  $("message").placeholder=state.running ? "Add a correction, then Interrupt & resume…" : "Message Cloud Cat…";
}
const settingsKeys = ["model","ollama_host","num_ctx","temperature","top_p","repeat_penalty","num_predict",
  "system_prompt","show_thinking","sim_enabled","sim_retrospective_tokens","sim_max_injected_lessons",
  "sim_max_injected_chars","night_mode","continuous_loop_mode"];
function settingsValue(key) {
  const field=$("settings-form").elements.namedItem(key);
  if(field.type==="checkbox") return field.checked;
  if(field.type==="number") return field.value===""?null:Number(field.value);
  return field.value;
}
function settingsChanges() {
  const updates={};
  if(!settingsInitial) return updates;
  for(const key of settingsKeys) {
    const value=settingsValue(key);
    if(value!==settingsInitial[key]) updates[key]=value;
  }
  return updates;
}
function settingsControls() {
  $("settings-open").disabled=!online||acting;
  if(!settingsOpen) return;
  const editable=online && !acting && !!settingsInitial && !!state.can_settings;
  $("settings-fields").disabled=!editable;
  $("settings-reload").disabled=!online||acting;
  $("settings-save").disabled=!editable||Object.keys(settingsChanges()).length===0;
  $("settings-blocked").textContent=!online?"Disconnected. Reconnecting…":state.settings_block_reason||"";
  $("settings-blocked").hidden=editable||!$("settings-blocked").textContent;
  $("host-warning").hidden=!settingsInitial||settingsValue("ollama_host")===settingsInitial.ollama_host;
  $("context-warning").hidden=!settingsInitial||!(settingsValue("num_ctx")<state.context_used && settingsValue("num_ctx")!==settingsInitial.num_ctx);
}
function closeSettings() {
  settingsOpen=false;settingsInitial=null;settingsRevision="";
  $("settings-page").hidden=true;$("app").hidden=false;
  $("settings-open").textContent="Settings";controls();
  // Reveal any output that arrived while the settings page was covering chat.
  $("chat").scrollTop=$("chat").scrollHeight;
}
async function loadSettings() {
  if(!online||acting||!settingsOpen) return;
  $("settings-error").textContent="Loading from PC…";
  const data=await action("get_settings");
  if(!settingsOpen || !data?.settings || !data.settings_revision) return;
  settingsInitial=data.settings;settingsRevision=data.settings_revision;
  for(const key of settingsKeys) {
    const field=$("settings-form").elements.namedItem(key), value=data.settings[key];
    if(field.type==="checkbox") field.checked=!!value;
    else field.value=value??"";
  }
  $("effective-host").textContent=data.host_override?"Environment variable overrides this setting: "+data.effective_host:"Current endpoint: "+data.effective_host;
  $("paired-info").textContent=(data.mobile_enabled?"Enabled":"Disabled")+" · "+data.paired_devices+" paired device(s)";
  $("settings-error").textContent="";controls();
}
async function openSettings() {
  if(acting||!online) return;
  if(settingsOpen) {closeSettings();return;}
  clearMemoryGuard();settingsOpen=true;settingsInitial=null;settingsRevision="";
  $("app").hidden=true;$("settings-page").hidden=false;$("settings-open").textContent="Chat";
  $("settings-scroll").scrollTop=0;controls();
  await loadSettings();
}
async function saveSettings() {
  if(!settingsOpen||!online||acting||!state.can_settings||!settingsInitial) return;
  const updates=settingsChanges();
  for(const key of Object.keys(updates)) {
    const field=$("settings-form").elements.namedItem(key);
    if(!field.checkValidity() || (field.type==="number" && !Number.isFinite(updates[key]))) {
      $("settings-error").textContent="Check "+key.replaceAll("_"," ")+": "+(field.validationMessage||"Enter a valid number.");
      field.focus();return;
    }
  }
  if(Object.keys(updates).length===0) {closeSettings();return;}
  const response=await action("save_settings",{values:updates,settings_revision:settingsRevision});
  if(response?.saved) {
    closeSettings();$("notice").textContent=response.message; 
  }
}
function clearMemoryGuard() {
  clearTimeout(guardTimer);memoryGuard=null;
}
function memoryScope(name) {
  return [epoch,state.turn_id,state.memory_revision,name].join(":");
}
function canMemory(name) {
  return name==="revert"?state.can_revert:state.can_new_session;
}
function memoryControls(ready) {
  if(memoryGuard && (!online || !canMemory(memoryGuard.name) ||
      memoryGuard.scope!==memoryScope(memoryGuard.name) || Date.now()>=memoryGuard.expires)) clearMemoryGuard();
  const active=!!state.bookmark_active, restoring=!!state.bookmark_reverting;
  $("bookmark").hidden=active;
  $("revert").hidden=!active;
  $("release-bookmark").hidden=!active;
  $("bookmark").disabled=!(ready && state.can_bookmark);
  $("release-bookmark").disabled=!(ready && state.can_release);
  $("revert").disabled=!(ready && state.can_revert);
  $("new-session").disabled=!(ready && state.can_new_session);
  const revertArmed=memoryGuard?.name==="revert", resetArmed=memoryGuard?.name==="new_session";
  $("revert").textContent=restoring?"Reverting…":revertArmed?"Confirm revert":state.running?"Stop & revert":"Revert bookmark";
  $("new-session").textContent=state.new_session_pending?"Resetting…":resetArmed?"Confirm reset":"New session";
  $("revert").classList.toggle("armed",revertArmed);
  $("new-session").classList.toggle("armed",resetArmed);
  const hint=memoryGuard?.name==="revert"
    ?"Tap again: restore bookmarked chat context; project files stay."
    :memoryGuard?.name==="new_session"
    ?"Tap again: archive chat, unload model and start empty. Project and SIM stay."
    :restoring?"Restoring bookmark…"
    :state.new_session_pending?"Archiving and clearing context…"
    :active?"Bookmark active · release it before starting a new session.":"";
  $("memory-hint").textContent=hint;$("memory-hint").hidden=!hint;
}
async function guardedMemory(name) {
  if(!online || acting || !canMemory(name)) return;
  const scope=memoryScope(name);
  if(memoryGuard?.name===name && memoryGuard.scope===scope && Date.now()<memoryGuard.expires) {
    const confirmation=memoryGuard.confirmation;
    clearMemoryGuard();
    await action(name,{confirmation});
    return;
  }
  clearMemoryGuard();
  const reply=await action("arm_memory",{target:name});
  if(reply && typeof reply.confirmation==="string" && online && canMemory(name) && memoryScope(name)===scope) {
    memoryGuard={name,scope,confirmation:reply.confirmation,expires:Date.now()+Math.min(15,reply.expires_in||15)*1000};
    guardTimer=setTimeout(()=>{clearMemoryGuard();controls();},15000);
    controls();
  }
}
function followBottom() {
  const c=$("chat");
  return c.scrollHeight-c.scrollTop-c.clientHeight<65;
}
function appendEvent(tag,text) {
  tag=tags.has(tag)?tag:"sys";
  const chat=$("chat"), last=chat.lastElementChild;
  // Text nodes, not HTML: model/tool output cannot inject markup or scripts.
  if(last && last.dataset.tag===tag) last.append(document.createTextNode(text));
  else {const p=document.createElement("p");p.className="part "+tag;p.dataset.tag=tag;p.textContent=text;chat.append(p);}
}
function render(data) {
  const follow=followBottom() || data.replace || cursor===0;
  if(data.replace) {
    $("chat").replaceChildren();
    if(data.truncated) appendEvent("sys","[Earlier visible chat omitted from mobile mirror]\n\n");
  }
  for(const [,tag,text] of data.events) appendEvent(tag,text);
  epoch=data.epoch;cursor=data.cursor;state=data.state || {};
  document.documentElement.dataset.theme=state.night?"night":"day";
  $("state").textContent=state.status || "Ready";
  $("model").textContent=state.model || "";
  $("project").textContent=state.project ? "Project: "+state.project : "No active project";
  $("speed").textContent=Number.isFinite(state.speed)?state.speed.toFixed(1)+" tok/s":"";
  $("speed").title="Last completed generation round";
  const used=state.context_used, limit=state.context_limit;
  const pct=Number.isFinite(used)&&limit>0?Math.min(100,Math.max(0,100*used/limit)):0;
  $("context").textContent=limit>0?"Context: "+(used||0).toLocaleString()+" / "+limit.toLocaleString():"Context unavailable";
  $("percent").textContent=limit>0?Math.round(pct)+"%":"";
  $("fill").style.width=pct+"%";
  $("fill").className=pct>=90?"hot":pct>=75?"warn":"";
  $("loop").checked=!!state.loop;
  $("sim").textContent=state.sim?"SIM enabled":"SIM off";
  if(previousRating!==state.rating_id) {
    previousRating=state.rating_id;selectedRating=0;$("note").value="";
    for(const b of $("rating-buttons").children) b.classList.remove("selected");
  }
  $("rating").hidden=!state.can_rate;
  if(follow) $("chat").scrollTop=$("chat").scrollHeight;
  $("latest").hidden=followBottom();controls();
}
function schedule(ms) {clearTimeout(timer);if(token) timer=setTimeout(poll,ms);}
async function poll() {
  if(!token) return;
  if(syncing) {schedule(100);return;}
  const current=generation;syncing=true;
  try {
    const data=await request("/api/sync?epoch="+encodeURIComponent(epoch)+"&cursor="+cursor);
    if(current!==generation) return;
    setOnline(true);render(data);schedule(data.more?10:state.running?350:1200);
  } catch(err) {
    if(current!==generation) return;
    if(err.status===401) {showPair("Your pairing was revoked. Use the new-device code in desktop Settings.");return;}
    if(err.status===429) {setOnline(false);schedule(60000);return;}
    setOnline(false);
    if($("app").hidden) $("pair-error").textContent="Can't reach the PC. Check Tailscale and Mobile Access.";
    schedule(2000);
  } finally {syncing=false;}
}
function resume(value) {
  generation++;clearMemoryGuard();settingsOpen=false;settingsInitial=null;settingsRevision="";token=value;epoch="";cursor=0;state={};
  const saved=remember(token);
  $("pair").hidden=true;$("app").hidden=false;$("settings-page").hidden=true;$("unpair").hidden=false;
  $("notice").textContent=saved?"":"Browser storage unavailable. You may need to pair again after closing.";
  setOnline(false);schedule(0);
}
async function pair(value) {
  if(pairing) return;
  const pairCode=value.replace(/[-\s]/g,"").toUpperCase();
  if(!/^[A-HJ-NP-Z2-9]{16}$/.test(pairCode)) {
    $("pair-error").textContent="Enter the 16-character new-device code from the PC.";
    return;
  }
  pairing=true;const button=$("pair-form").querySelector("button");
  button.disabled=true;$("pair-error").textContent="Pairing…";
  try {
    const result=await request("/api/pair",{method:"POST",headers:{Authorization:"Pair "+pairCode}});
    if(typeof result.token!=="string" || !/^[A-Za-z0-9_-]{43}$/.test(result.token)) throw new Error("Invalid pairing response.");
    $("code").value="";resume(result.token);
  } catch(err) {
    $("pair-error").textContent=err.status?err.message:"Couldn't complete pairing. Check your PC and get the current new-device code before retrying.";
  } finally {pairing=false;button.disabled=false;}
}
async function unpair() {
  if(!token || acting) return;
  acting=true;$("unpair").disabled=true;controls();
  try {
    await request("/api/unpair",{method:"POST"});
    showPair("Device unpaired.");
  } catch(err) {
    if(err.status===401) showPair("Device unpaired.");
    else $("notice").textContent="Couldn't revoke pairing. Reconnect and retry, or use Reset pairings on the PC.";
  } finally {acting=false;$("unpair").disabled=false;controls();}
}
async function action(name, extra={}) {
  if(!online||acting) return;
  if(name!=="arm_memory") clearMemoryGuard();
  const feedback=name==="get_settings"||name==="save_settings"?$("settings-error"):$("notice");
  acting=true;controls();feedback.textContent="";
  const current=generation;
  try {
    const response=await request("/api/action",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action:name,epoch,turn_id:state.turn_id,rating_id:state.rating_id,memory_revision:state.memory_revision,...extra})});
    if(current!==generation) return;
    // Never automatically retry a mutation; the desktop may have accepted it.
    feedback.textContent=response.message || "";
    if((name==="send"||name==="interrupt") && response.message==="Accepted.") $("message").value="";
    return response;
  } catch(err) {
    if(current!==generation) return;
    if(err.status===401) {showPair("Pairing expired.");return;}
    feedback.textContent=err.status?err.message:"Connection interrupted. Check the PC before retrying.";
  } finally {
    acting=false;controls();schedule(0);
  }
}
$("pair-form").addEventListener("submit",e=>{e.preventDefault();pair($("code").value);});
$("unpair").addEventListener("click",unpair);
$("settings-open").addEventListener("click",openSettings);
$("settings-reload").addEventListener("click",loadSettings);
$("settings-back").addEventListener("click",()=>{if(!acting)closeSettings();});
$("settings-save").addEventListener("click",saveSettings);
$("settings-form").addEventListener("input",settingsControls);
$("settings-form").addEventListener("submit",e=>{e.preventDefault();saveSettings();});
$("message").addEventListener("input",controls);
$("send").addEventListener("click",()=>action("send",{text:$("message").value}));
$("interrupt").addEventListener("click",()=>action("interrupt",{text:$("message").value}));
$("stop").addEventListener("click",()=>action("stop"));
$("loop").addEventListener("change",()=>action("loop",{enabled:$("loop").checked}));
$("bookmark").addEventListener("click",()=>action("bookmark"));
$("release-bookmark").addEventListener("click",()=>action("release_bookmark"));
$("revert").addEventListener("click",()=>guardedMemory("revert"));
$("new-session").addEventListener("click",()=>guardedMemory("new_session"));
for (const b of $("rating-buttons").children) b.addEventListener("click",()=>{
  selectedRating=Number(b.dataset.rating);for(const x of $("rating-buttons").children)x.classList.toggle("selected",x===b);controls();
});
$("rate").addEventListener("click",()=>action("rate",{rating:selectedRating,note:$("note").value}));
$("skip").addEventListener("click",()=>action("skip"));
$("chat").addEventListener("scroll",()=>{$("latest").hidden=followBottom();});
$("latest").addEventListener("click",()=>{$("chat").scrollTop=$("chat").scrollHeight;$("latest").hidden=true;});
document.addEventListener("visibilitychange",()=>{if(!document.hidden)schedule(0);});
window.addEventListener("online",()=>schedule(0));
const savedToken=stored();
if(/^[A-Za-z0-9_-]{43}$/.test(savedToken)) resume(savedToken);
