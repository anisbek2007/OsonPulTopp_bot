const tg = window.Telegram?.WebApp;
if (tg) { tg.ready(); tg.expand(); }

const headers = {"Content-Type":"application/json"};
if (tg?.initData) headers["X-Telegram-Init-Data"] = tg.initData;
const $ = (id) => document.getElementById(id);
let currentUser = null;
let toastTimer = null;

function toast(message) {
  const el = $("toast");
  if (!el) return;
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
}
async function api(path, options={}) {
  const res = await fetch(path, {...options, headers:{...headers, ...(options.headers||{})}});
  const data = await res.json().catch(()=>({error:"Server javob bermadi"}));
  if (!res.ok) throw new Error(data.error || "Xatolik yuz berdi");
  return data;
}
function money(n) { return Number(n||0).toLocaleString("uz-UZ"); }
function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}
function showPage(page) {
  document.querySelectorAll(".page").forEach(el => el.classList.toggle("active", el.dataset.page === page));
  document.querySelectorAll("[data-page-link]").forEach(el => el.classList.toggle("active", el.dataset.pageLink === page));
  window.scrollTo({top:0, behavior:"smooth"});
  if (page === "leaderboard") loadLeaderboard();
  if (page === "history") loadTransactions();
}
document.querySelectorAll("[data-page-link]").forEach(btn => btn.addEventListener("click", () => showPage(btn.dataset.pageLink)));
document.querySelectorAll("[data-go]").forEach(btn => btn.addEventListener("click", () => showPage(btn.dataset.go)));

async function loadMe() {
  try {
    const me = await api("/api/me");
    currentUser = me;
    $("balance").textContent = money(me.balance);
    $("walletBalance").textContent = money(me.balance);
    $("referrals").textContent = me.referrals;
    $("inviteCountDisplay").textContent = me.referrals;
    $("inviteBar").style.width = `${Math.min(100, me.referrals / me.referral_required * 100)}%`;
    $("myRank").textContent = `#${me.rank}`;
    $("rankValue").textContent = `#${me.rank}`;
    $("rankCaption").textContent = `Balans bo‘yicha shaxsiy o‘rningiz`;
    $("avatar").textContent = (me.name || "O").charAt(0).toUpperCase();
    $("profileAvatar").textContent = (me.name || "O").charAt(0).toUpperCase();
    $("profileName").textContent = me.name || "Foydalanuvchi";
    $("profileId").textContent = `Telegram ID: ${me.id}`;
    $("profileBalance").textContent = `${money(me.balance)} so‘m`;
    $("profileRefs").textContent = me.referrals;
    $("profileRank").textContent = `#${me.rank}`;
    $("dailyBonusBtn").disabled = me.daily_claimed;
    $("dailyBonusBtn").textContent = me.daily_claimed ? "Bugungi bonus olindi ✓" : "Bonusni olish →";
    $("spinBtn").disabled = !me.spin_available;
    $("spinBtn").innerHTML = me.spin_available ? (me.spin_extra ? "Yana aylantirish →" : "Aylantirish →") : "7 kundan keyin";
    $("spinStatus").textContent = me.spin_extra ? "Qo‘shimcha aylantirish imkoniyati bor!" :
      (me.spin_available ? "Haftalik imkoniyat tayyor" : "Haftalik imkoniyat ishlatildi");
  } catch (e) { toast(e.message); }
}

async function loadTasks() {
  try {
    const tasks = await api("/api/tasks");
    $("tasks").innerHTML = tasks.length ? tasks.map(t => `
      <article class="task">
        <div class="task-icon">📣</div>
        <div class="task-info"><b>${escapeHtml(t.title)}</b><small>${escapeHtml(t.description || "Topshiriqni bajaring")}</small>
        ${t.url ? `<a class="task-link" href="${escapeHtml(t.url)}" target="_blank" rel="noopener">Topshiriqni ochish ↗</a>` : ""}</div>
        <span class="reward">+${money(t.reward)} so‘m</span>
        <button class="secondary-btn task-claim" data-claim="${Number(t.id)}">Bajarildi</button>
      </article>`).join("") : '<div class="empty">Hozircha yangi vazifalar yo‘q. Tez orada qo‘shiladi ✨</div>';
  } catch (e) { $("tasks").innerHTML = `<div class="empty">${escapeHtml(e.message)}</div>`; }
}
$("tasks").addEventListener("click", async (event) => {
  const btn = event.target.closest("[data-claim]");
  if (!btn) return;
  btn.disabled = true;
  try {
    const d = await api(`/api/tasks/${btn.dataset.claim}/claim`, {method:"POST", body:"{}"});
    toast(d.message);
  } catch (e) { toast(e.message); btn.disabled = false; }
});

$("dailyBonusBtn").addEventListener("click", async () => {
  const btn = $("dailyBonusBtn"); btn.disabled = true;
  try {
    const d = await api("/api/daily-bonus", {method:"POST", body:"{}"});
    toast(d.message); await loadMe(); await loadTransactions();
  } catch (e) { toast(e.message); btn.disabled = false; }
});

$("spinBtn").addEventListener("click", async () => {
  const btn = $("spinBtn"); btn.disabled = true;
  const wheel = $("wheel");
  wheel.classList.remove("spinning");
  void wheel.offsetWidth;
  wheel.classList.add("spinning");
  try {
    const d = await api("/api/spin", {method:"POST", body:"{}"});
    setTimeout(async () => {
      wheel.classList.remove("spinning");
      toast(d.message);
      await loadMe();
      await loadTransactions();
    }, 2200);
  } catch (e) {
    setTimeout(() => { wheel.classList.remove("spinning"); toast(e.message); loadMe(); }, 2200);
  }
});

async function loadReferral() {
  try {
    const d = await api("/api/referral");
    $("refLink").value = d.link;
  } catch (e) { toast(e.message); }
}
$("shareBtn").addEventListener("click", async () => {
  try {
    const d = await api("/api/referral");
    const shareUrl = `https://t.me/share/url?url=${encodeURIComponent(d.link)}&text=${encodeURIComponent("OsonPulTopp ilovasiga qo‘shiling!")}`;
    if (tg?.openTelegramLink) tg.openTelegramLink(shareUrl);
    else if (navigator.share) await navigator.share({title:"OsonPulTopp", text:"OsonPulTopp ilovasiga qo‘shiling!", url:d.link});
    else {
      await navigator.clipboard.writeText(d.link);
      toast("Taklif havolasi nusxalandi");
    }
  } catch (e) {
    if (e.name !== "AbortError") toast(e.message || "Havolani ulashib bo‘lmadi");
  }
});
$("copyRefBtn").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("refLink").value);
    toast("Taklif havolasi nusxalandi");
  } catch { $("refLink").select(); document.execCommand("copy"); toast("Havola nusxalandi"); }
});

$("withdrawBtn").addEventListener("click", async () => {
  const btn = $("withdrawBtn"); btn.disabled = true;
  try {
    const d = await api("/api/withdraw", {method:"POST", body:JSON.stringify({amount:$("amount").value, card:$("card").value})});
    toast(d.message); $("amount").value = ""; $("card").value = "";
    await loadMe(); await loadTransactions();
  } catch (e) { toast(e.message); }
  finally { btn.disabled = false; }
});

async function loadLeaderboard() {
  try {
    const data = await api("/api/leaderboard");
    $("rankValue").textContent = `#${data.my_rank}`;
    $("leaderboard").innerHTML = data.items.length ? data.items.map(item => `
      <div class="leader-row ${item.is_me ? "mine" : ""}">
        <span class="leader-rank">${item.rank <= 3 ? ["🥇","🥈","🥉"][item.rank-1] : item.rank}</span>
        <div class="leader-user"><b>${escapeHtml(item.name)}${item.is_me ? " (Siz)" : ""}</b><small>${item.referrals} ta taklif</small></div>
        <strong>${money(item.balance)} <small>so‘m</small></strong>
      </div>`).join("") : '<div class="empty">Reytingda hozircha foydalanuvchi yo‘q.</div>';
  } catch (e) { $("leaderboard").innerHTML = `<div class="empty">${escapeHtml(e.message)}</div>`; }
}
async function loadTransactions() {
  try {
    const data = await api("/api/transactions");
    const labels = {bonus:"Kunlik bonus", spin:"Baraban mukofoti", withdrawal:"Pul yechish", task:"Topshiriq mukofoti"};
    $("transactions").innerHTML = data.items.length ? data.items.map(item => {
      const positive = Number(item.amount) > 0;
      const date = item.created_at ? new Date(item.created_at).toLocaleString("uz-UZ") : "";
      return `<div class="history-row"><div class="history-icon">${positive ? "↙" : "↗"}</div><div class="history-info"><b>${escapeHtml(item.description || labels[item.kind] || item.kind)}</b><small>${escapeHtml(date)}</small></div><strong class="${positive ? "positive" : "negative"}">${positive ? "+" : ""}${money(item.amount)} so‘m</strong></div>`;
    }).join("") : '<div class="empty">Hozircha tranzaksiyalar mavjud emas.</div>';
  } catch (e) { $("transactions").innerHTML = `<div class="empty">${escapeHtml(e.message)}</div>`; }
}

loadMe();
loadTasks();
loadReferral();
