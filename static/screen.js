const $ = (s) => document.querySelector(s);
const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
let toastTimer = null;
function toast(msg, err = false) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.toggle('err', !!err);
  el.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), 3000);
}
async function api(path, opts = {}) {
  const headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
  const res = await fetch('/api/' + path, { ...opts, headers });
  let data;
  try { data = await res.json(); } catch (e) { throw new Error('服务器返回异常，请刷新重试'); }
  if (!res.ok || data.ok === false) {
    const err = new Error(data.error || ('请求失败（' + res.status + '）'));
    err.status = res.status;
    throw err;
  }
  return data;
}
function layoutScroll(track, pxPerSec = 26) {
  if (!track) return;
  track.style.animation = 'none';
  track.style.transform = 'translateY(0)';
  const first = track.firstElementChild;
  const viewport = track.parentElement;
  if (!first || !viewport) return;
  const contentH = first.getBoundingClientRect().height;
  const viewH = viewport.clientHeight;
  if (contentH > viewH + 2) {
    while (track.children.length < 2) track.appendChild(first.cloneNode(true));
    while (track.children.length > 2) track.removeChild(track.lastElementChild);
    const dur = Math.max(10, Math.round(contentH / pxPerSec));
    track.style.animation = `signScroll ${dur}s linear infinite`;
  } else {
    while (track.children.length > 1) track.removeChild(track.lastElementChild);
  }
}
function setTrackRows(trackId, html, pxPerSec) {
  const track = $('#' + trackId);
  if (track.dataset.sig === html) return;
  track.dataset.sig = html;
  track.innerHTML = html;
  layoutScroll(track, pxPerSec);
}
function renderSignOrders(data) {
  const list = data.sign_orders || [];
  $('#sign-title').textContent = data.sign_title || '2026年网络签单';
  const total = list.reduce((s, x) => s + (parseFloat(String(x.amount || '').replace(/[^\d.]/g, '')) || 0), 0);
  $('#sign-count').textContent = '共 ' + list.length + ' 单';
  $('#sign-total').innerHTML = '签单合计 <b>' + Number(total.toFixed(1)) + 'w</b>';
  if (!list.length) {
    setTrackRows('sign-track', '<div class="sign-row sign-empty">暂无签单数据，可在后台「网络签单」添加</div>');
    return;
  }
  const rows = list.map((x, i) => `<div class="sign-grid sign-row">
    <span class="sign-no">${String(i + 1).padStart(2, '0')}</span>
    <span class="sign-customer">${esc(x.customer)}</span>
    <span class="sign-amount">${esc(x.amount)}</span>
    <span>${esc(x.source)}</span>
    <span class="sign-owner">${esc(x.owner)}</span>
  </div>`).join('');
  setTrackRows('sign-track', '<div>' + rows + '</div>', 26);
}
function renderVisitRecords(data) {
  const list = data.visits || [];
  $('#visit-title').textContent = data.visit_title || '今日到访记录';
  $('#visit-count').textContent = '共 ' + list.length + ' 批';
  $('#visit-total').textContent = '';
  if (!list.length) {
    setTrackRows('visit-track', '<div class="sign-row sign-empty">暂无到访数据，可在后台「到访记录」添加</div>');
    return;
  }
  const rows = list.map((x, i) => `<div class="sign-grid sign-row">
    <span class="sign-no">${String(i + 1).padStart(2, '0')}</span>
    <span class="sign-customer">${esc(x.customer)}</span>
    <span class="visit-time">${esc(x.visit_time)}</span>
    <span>${esc(x.source)}</span>
    <span class="sign-owner">${esc(x.receiver)}</span>
  </div>`).join('');
  setTrackRows('visit-track', '<div>' + rows + '</div>', 26);
}
let resizeTimer = null;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    layoutScroll($('#sign-track'), 26);
    layoutScroll($('#visit-track'), 26);
  }, 150);
});
let lastScores = {};
let editingGroup = null;
function render(data) {
  $('#board').style.display = '';
  $('#today').textContent = data.date + ' · ' + '日一二三四五六'[new Date().getDay()].replace(/^/, '星期');
  $('#sum-target').textContent = data.total_target;
  $('#sum-done').textContent = data.total_completed;
  $('#sum-rate').innerHTML = data.rate + '<small>%</small>';
  const bumps = [];
  const nextScores = {};
  $('#groups').innerHTML = (data.groups || []).map(g => {
    const pct = g.target > 0 ? Math.min(100, g.completed / g.target * 100) : 0;
    return `<div class="group">
      <div class="g-head">
        <div class="g-name">${esc(g.name)}</div>
        <div class="g-leader">组长：${esc(g.leader_name || '未设置')}</div>
      </div>
      <div class="g-metrics">
        <div class="metric target">今日目标<b>${g.target_set ? g.target : '未设置'}</b></div>
        <div class="metric done">本组完成<b>${g.completed}</b></div>
        <div class="metric rate">达成率<b>${g.target > 0 ? pct.toFixed(0) + '%' : '—'}</b></div>
        ${g.can_edit_target ? `<button type="button" class="edit-btn" data-set="${g.dept_id}">设置目标</button>` : ''}
      </div>
      <div class="bar"><div class="bar-fill" style="width:${pct.toFixed(1)}%"></div></div>
      <div class="members">${g.members.map(m => {
        const prev = lastScores[m.employee_id];
        const bumped = prev != null && m.completed > prev;
        if (bumped) bumps.push(m.employee_id);
        nextScores[m.employee_id] = m.completed;
        return `<div class="member ${m.role_in_dept === '组长' ? 'leader-row' : ''}">
          <div class="m-left"><span class="m-name">${esc(m.name)}</span><span class="role ${m.role_in_dept === '组长' ? 'lead' : ''}">${esc(m.role_in_dept)}</span></div>
          <div class="m-score ${bumped ? 'bump' : ''}" data-score="${m.employee_id}">${m.completed}</div>
        </div>`;
      }).join('')}</div>
    </div>`;
  }).join('');
  lastScores = nextScores;
  $$('#groups [data-set]').forEach(b => b.onclick = () => {
    const g = data.groups.find(x => String(x.dept_id) === b.dataset.set);
    if (g) openTarget(g);
  });
  if (bumps.length) setTimeout(() => {
    bumps.forEach(id => { const el = $('[data-score="' + id + '"]'); if (el) el.classList.remove('bump'); });
  }, 1000);
  renderSignOrders(data);
  renderVisitRecords(data);
  $('#updated').textContent = '最近更新 ' + new Date().toLocaleTimeString('zh-CN', { hour12: false });
}
function $$(s) { return Array.from(document.querySelectorAll(s)); }
async function load() {
  try {
    const data = await api('screen/public');
    render(data);
  } catch (e) {
    if (!$('#board').style.display) toast(e.message, true);
  }
}
function openTarget(g) {
  editingGroup = g;
  $('#dlg-title').textContent = g.name + ' · 设置今日目标';
  $('#dlg-desc').textContent = '设置人：' + (g.can_edit_target ? '本组组长 / 超级管理员' : '仅组长可设置') + '，目标仅对今天生效，每日自动归零。';
  $('#dlg-input').value = g.target_set ? g.target : '';
  $('#mask').classList.remove('hidden');
  setTimeout(() => $('#dlg-input').focus(), 30);
}
function closeTarget() { $('#mask').classList.add('hidden'); editingGroup = null; }
$('#dlg-cancel').onclick = closeTarget;
$('#mask').addEventListener('click', (e) => { if (e.target === $('#mask')) closeTarget(); });
$('#dlg-save').onclick = async () => {
  if (!editingGroup) return;
  const v = Number($('#dlg-input').value);
  if (!Number.isInteger(v) || v < 0 || v > 1000000) return toast('请输入 0 ~ 1000000 的整数', true);
  const btn = $('#dlg-save');
  btn.disabled = true;
  try {
    await api('screen/target', { method: 'POST', body: JSON.stringify({ dept_id: editingGroup.dept_id, target_count: v }) });
    closeTarget();
    toast('今日目标已保存', false);
    load();
  } catch (e) { toast(e.message, true); }
  finally { btn.disabled = false; }
};
$('#dlg-input').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#dlg-save').click(); });
$('#refresh').onclick = async () => {
  const btn = $('#refresh');
  if (btn.disabled) return;
  btn.disabled = true;
  btn.textContent = '刷新中…';
  await load();
  btn.disabled = false;
  btn.textContent = '↻ 刷新';
};
$('#fullscreen').onclick = () => {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  else document.documentElement.requestFullscreen().catch(() => toast('当前浏览器不支持全屏', true));
};
function tickClock() {
  $('#clock').textContent = new Date().toLocaleTimeString('zh-CN', { hour12: false });
}
tickClock();
setInterval(tickClock, 1000);
load();
setInterval(load, 10000);
