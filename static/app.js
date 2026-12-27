const tg = window.Telegram?.WebApp;
if (tg) { tg.ready(); tg.expand(); }

const headers = {"Content-Type":"application/json"};
if (tg?.initData) headers["X-Telegram-Init-Data"] = tg.initData;

const $ = (id) => document.getElementById(id);
function toast(message) {
  const el = $("toast"); el.textContent = message; el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2800);
}
async function api(path, options={}) {
  const res = await fetch(path, { ...options, headers: {...headers, ...(options.headers||{})} });
  const data = await res.json().catch(()=>({error:"Server javob bermadi"}));
  if (!res.ok) throw new Error(data.error || "Xatolik yuz berdi");
  return data;
}
function money(n){ return Number(n||0).toLocaleString("uz-UZ"); }

async function loadMe(){
  try{
    const me = await api("/api/me");
    $("balance").textContent = money(me.balance);
    $("referrals").textContent = me.referrals;
    $("inviteCount").textContent = `${me.referrals}/${me.referral_required}`;
    $("inviteBar").style.width = `${Math.min(100,me.referrals/me.referral_required*100)}%`;
    $("avatar").textContent = (me.name||"O").charAt(0).toUpperCase();
  }catch(e){ toast(e.message); }
}
async function loadTasks(){
  try{
    const tasks = await api("/api/tasks");
    $("tasks").innerHTML = tasks.length ? tasks.map(t=>`
      <div class="task">
        <div class="task-icon">📣</div>
        <div class="task-info"><b>${escapeHtml(t.title)}</b><small>${escapeHtml(t.description||"Topshiriqni bajaring")}</small></div>
        <span class="reward">+${money(t.reward)} so‘m</span>
        <button class="secondary-btn" onclick="claim(${t.id})">Bajarish</button>
      </div>`).join("") : '<div class="empty">Hozircha yangi vazifalar yo‘q. Tez orada qo‘shiladi ✨</div>';
  }catch(e){ $("tasks").innerHTML='<div class="empty">Vazifalarni yuklab bo‘lmadi.</div>'; }
}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
async function claim(id){
  try{const d=await api(`/api/tasks/${id}/claim`,{method:"POST",body:"{}"});toast(d.message);}
  catch(e){toast(e.message);}
}
$("spinBtn").addEventListener("click",async()=>{
  const btn=$("spinBtn");btn.disabled=true;
  $("wheel").style.transform=`rotate(${1080+Math.floor(Math.random()*360)}deg)`;
  try{const d=await api("/api/spin",{method:"POST",body:"{}"});setTimeout(()=>toast(d.message),700);await loadMe();}
  catch(e){setTimeout(()=>toast(e.message),700);}
  finally{setTimeout(()=>btn.disabled=false,2100);}
});
$("shareBtn").addEventListener("click",async()=>{
  try{
    const d=await api("/api/referral");
    if(tg?.openTelegramLink) tg.openTelegramLink(`https://t.me/share/url?url=${encodeURIComponent(d.link)}&text=${encodeURIComponent("Oson pul top ilovasiga qo‘shiling!")}`);
    else if(navigator.clipboard){await navigator.clipboard.writeText(d.link);toast("Taklif havolasi nusxalandi");}
  }catch(e){toast(e.message);}
});
$("withdrawBtn").addEventListener("click",async()=>{
  try{
    const d=await api("/api/withdraw",{method:"POST",body:JSON.stringify({amount:$("amount").value,card:$("card").value})});
    toast(d.message);$("amount").value="";$("card").value="";await loadMe();
  }catch(e){toast(e.message);}
});
loadMe();loadTasks();
