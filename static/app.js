const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const VIEW_TITLES = {
  'screen-manage': ['目标设置', '设置各小组今日目标'],
  'screen-signs': ['网络签单', '维护目标大屏底部的网络签单滚动表'],
  'screen-visits': ['到访记录', '维护目标大屏底部的今日到访记录滚动表'],
  devices: ['设备账号', '双卡槽设备与抖音账号'],
  sims: ['手机卡', 'SIM 卡与使用状态'], wechats: ['微信号', '微信账号登记'],
  notes: ['备注日志', '设备与卡务动态'], cancelled: ['注销卡', '已注销号码'],
  reports: ['客资上报', '单据截图与凭证上传'], review: ['客资列表', '全部客资上报审核'],
  leads: ['客资信息', '现存客资台账'], lookup: ['客资查询', '按 uid 或联系方式核查客资'],
  employees: ['人员管理', '公司部门树与人员档案'],
  options: ['选项字典', '下拉选项与状态词典'], logs: ['操作日志', '管理员变更记录'],
  users: ['账号管理', '后台账号与独立菜单授权'],
  trash: ['回收站', '已删除业务台账，可恢复或彻底删除'],
  'mail-config': ['大屏邮件', '发件邮箱、收件人与每日定时发送'],
};
const PERM_NAMES = {
  devices: '设备账号', sims: '手机卡', wechats: '微信号',
  notes: '备注日志', cancelled: '注销卡', options: '选项字典',
  reports: '客资上报', review: '客资列表', leads: '客资信息', lookup: '客资查询',
  employees: '人员管理', logs: '操作日志', users: '账号管理', trash: '回收站',
  screen_signs: '网络签单', screen_visits: '到访记录',
};
const REPORT_FIELDS = [
  ['contact', '联系方式', 'text'], ['uid', 'UID', 'text'], ['source', '来源', 'text'],
  ['gender', '性别', 'text'], ['ip_region', '地区', 'text'], ['situation', '情况', 'textarea'],
];
function reportSummary(r) {
  const parts = REPORT_FIELDS.map(([k, label]) => r[k] ? `${label}：${r[k]}` : '').filter(Boolean);
  if (r.remark) parts.push(r.remark);
  return parts.join('\n');
}
const state = { user: null, options: {}, view: '', tableState: {}, revealed: new Set() };
const TOKEN_KEY = 'account_admin_token';
const NAV_GROUP_KEY = 'account_admin_nav_groups';
const getToken = () => { try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; } };
const setToken = (v) => { try { v ? localStorage.setItem(TOKEN_KEY, v) : localStorage.removeItem(TOKEN_KEY); } catch (e) {} };

let lastToast = { key: '', at: 0 };
function toast(msg, type = '') {
  const text = String(msg || '操作失败');
  const key = type + '|' + text;
  const t = Date.now();
  if (key === lastToast.key && t - lastToast.at < 900) return;
  lastToast = { key, at: t };
  const root = $('#toast-root');
  if (!root) return;
  while (root.children.length >= 4) root.firstElementChild.remove();
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = text;
  el.setAttribute('role', type === 'err' ? 'alert' : 'status');
  root.appendChild(el);
  setTimeout(() => el.remove(), type === 'err' ? 4200 : 3000);
}
async function withBusy(btn, busyText, task) {
  if (!btn || btn.disabled) return;
  const html = btn.innerHTML;
  btn.disabled = true;
  btn.textContent = busyText;
  try { return await task(); }
  finally { if (btn.isConnected) { btn.disabled = false; btn.innerHTML = html; } }
}
const STATUS_TEXT = {
  400: '请求参数有误，请检查后重试',
  401: '登录已过期，请重新登录',
  403: '没有权限执行此操作',
  404: '请求的内容不存在或已被删除',
  405: '当前操作不被支持',
  409: '数据冲突，请刷新后重试',
  413: '上传内容过大',
  429: '操作过于频繁，请稍后再试',
  500: '服务器处理失败，请稍后重试',
  502: '服务暂时不可用，请稍后重试',
  503: '服务维护中，请稍后重试',
  504: '请求超时，请稍后重试',
};
function httpErrorMessage(status, data) {
  const serverMsg = data && typeof data.error === 'string' ? data.error.trim() : '';
  if (serverMsg && !/^服务器内部错误|Internal Server Error/i.test(serverMsg)) return serverMsg;
  return STATUS_TEXT[status] || (status >= 500 ? `服务器异常（${status}），请稍后重试` : `请求失败（${status}）`);
}
async function api(path, opts = {}) {
  const { silent, timeout, ...fetchOpts } = opts;
  const headers = { 'Content-Type': 'application/json' };
  const token = getToken();
  if (token) headers.Authorization = 'Bearer ' + token;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout || (path === 'uploads' ? 120000 : 30000));
  let res, data = {};
  try {
    res = await fetch('/api/' + path, {
      credentials: 'same-origin',
      ...fetchOpts,
      signal: ctrl.signal,
      headers: { ...headers, ...(fetchOpts.headers || {}) },
    });
    const text = await res.text();
    try { data = text ? JSON.parse(text) : {}; } catch (e) { data = {}; }
  } catch (ex) {
    clearTimeout(timer);
    const msg = ex.name === 'AbortError' ? '请求超时，请稍后重试' : '网络连接失败，请检查后台服务是否正常运行';
    if (!silent) toast(msg, 'err');
    const err = new Error(msg); err.status = 0; throw err;
  }
  clearTimeout(timer);
  if (res.status === 401) {
    const msg = path === 'login' ? (data.error || '账号或密码错误') : '登录已过期，请重新登录';
    setToken(''); state.user = null; showLogin();
    if (!silent) toast(msg, 'err');
    const err = new Error(msg); err.status = 401; throw err;
  }
  if (!res.ok || data.ok === false) {
    const status = res.ok ? 400 : res.status;
    const msg = httpErrorMessage(status, data);
    if (!silent) toast(msg, 'err');
    const err = new Error(msg); err.status = status; throw err;
  }
  return data;
}
window.addEventListener('unhandledrejection', (e) => {
  const msg = e.reason?.message || '请求失败，请稍后重试';
  toast(msg, 'err');
  const root = $('#view-root');
  if (root && /加载中…/.test(root.innerHTML)) {
    root.innerHTML = `<div class="card"><div class="empty">加载失败：${esc(msg)}</div>
      <div style="text-align:center;margin-top:12px"><button class="btn btn-primary btn-sm" id="retry-load">重新加载</button></div></div>`;
    $('#retry-load').onclick = () => renderView(state.view);
  }
  e.preventDefault();
});
function statusClass(v) {
  const s = String(v || '');
  if (!s || s === '无') return 'b-muted';
  if (/正常|使用中/.test(s)) return 'b-normal';
  if (/封禁|禁言三年/.test(s)) return 'b-danger';
  if (/禁言/.test(s)) return 'b-warn';
  if (/注销/.test(s)) return 'b-purple';
  if (/闲置|无号|无卡/.test(s)) return 'b-muted';
  return 'b-info';
}
function can(key, level = 'view') {
  const p = state.user?.permissions?.[String(key).replace(/-/g, '_')];
  return !!p && p !== 'none' && (level !== 'edit' || p === 'edit');
}
function canAnyEdit() {
  return Object.values(state.user?.permissions || {}).some(v => v === 'edit');
}
function badge(v, extra = '') {
  return `<span class="badge ${statusClass(v)}"${extra ? ' ' + extra : ''}>${esc(v || '未设置')}</span>`;
}
function reviewBadge(status) {
  const map = { pending: ['b-warn', '待审核'], approved: ['b-normal', '已通过'], rejected: ['b-danger', '已驳回'] };
  const [cls, label] = map[status] || ['b-muted', '待审核'];
  return `<span class="badge badge-static ${cls}">${label}</span>`;
}
function openImageZoom(url) {
  modal(`<div class="modal-head"><h3>凭证图片</h3><button class="icon-btn" data-close>×</button></div>
    <div class="modal-body" style="text-align:center"><img src="${esc(url)}" style="max-width:100%;max-height:70vh;border-radius:8px"></div>
    <div class="modal-foot"><button class="btn btn-outline" data-close>关闭</button></div>`, 'wide');
}
function openReportDetail(row) {
  modal(`<div class="modal-head"><h3>客资上报详情</h3><button class="icon-btn" data-close>×</button></div>
    <div class="modal-body">
      <div class="form-section"><h4>基本信息</h4><div class="detail-grid">
        <div class="detail-item"><span>上报人</span><strong>${esc(row.username)}</strong></div>
        <div class="detail-item"><span>上报时间</span><strong>${esc(row.created_at)}</strong></div>
        <div class="detail-item"><span>审核状态</span><strong>${reviewBadge(row.review_status)}</strong></div>
        <div class="detail-item"><span>审核人 / 时间</span><strong>${row.reviewed_by ? esc(row.reviewed_by + ' · ' + row.reviewed_at) : '—'}</strong></div>
        <div class="detail-item"><span>分派给</span><strong>${row.assigned_to ? esc(row.assigned_to) : '—'}</strong></div>
        <div class="detail-item"><span>分派人 / 时间</span><strong>${row.assigned_by ? esc(row.assigned_by + ' · ' + row.assigned_at) : '—'}</strong></div>
      </div></div>
      <div class="form-section"><h4>上报信息</h4><div class="detail-item" style="white-space:pre-wrap;line-height:1.7">${esc(reportSummary(row) || '—')}</div></div>
      <div class="form-section"><h4>审核意见</h4><div class="detail-item" style="white-space:pre-wrap;line-height:1.7">${esc(row.review_note || '—')}</div></div>
      <div class="form-section"><h4>凭证图片（${(row.files || []).length} 张）</h4>
        <div class="report-imgs">${(row.files || []).map(f => `<img src="/api/uploads/${encodeURIComponent(f)}" data-zoom="/api/uploads/${encodeURIComponent(f)}" title="点击查看大图">`).join('') || '<span class="muted">无图片</span>'}</div>
      </div>
    </div>
    <div class="modal-foot"><button class="btn btn-outline" data-close>关闭</button></div>`, 'wide');
  $$('#modal-root [data-zoom]').forEach(img => img.onclick = () => openImageZoom(img.dataset.zoom));
}
function leadDetailModal(row) {
  const item = (label, val, long) => `<div class="detail-item" style="${long ? 'grid-column:1/-1' : ''}"><span>${label}</span><div style="white-space:pre-wrap;line-height:1.7">${esc(val || '—')}</div></div>`;
  modal(`<div class="modal-head"><h3>客资详情</h3><button class="icon-btn" data-close>×</button></div>
    <div class="modal-body"><div class="detail-grid">
      ${item('日期', row.lead_date)}${item('联系方式', row.contact)}${item('客户来源', row.source)}
      ${item('uid', row.uid)}${item('截流人', row.interceptor)}${item('性别', row.gender)}
      ${item('ip（地区）', row.ip_region)}${item('对接人', row.dock_person)}
      ${item('客户情况', row.situation, true)}${item('备注', row.remark, true)}
      ${item('录入人 / 时间', (row.created_by || '—') + ' · ' + (row.created_at || '—'), true)}
    </div></div>
    <div class="modal-foot"><button class="btn btn-outline" data-close>关闭</button></div>`, 'wide');
}
function ts(t) { return esc(t || ''); }
function optList(cat) { return state.options[cat] || []; }
function inputField(name, label, value, opts = {}) {
  const required = opts.required ? ' required' : '';
  if (opts.list) {
    const cur = String(value || '');
    const values = (opts.values || []).filter(v => v && v !== cur);
    const items = cur ? [...values, cur] : values;
    return `<label class="field"><span>${esc(label)}</span><select name="${name}"${required}>
      <option value="" ${!cur ? 'selected' : ''}>—</option>
      ${items.map(v => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(v)}</option>`).join('')}
    </select></label>`;
  }
  const placeholder = opts.placeholder ? ` placeholder="${esc(opts.placeholder)}"` : '';
  if (opts.type) return `<label class="field"><span>${esc(label)}</span><input type="${esc(opts.type)}" name="${name}" value="${esc(value || '')}"${placeholder}${required}></label>`;
  const cls = opts.textarea ? 'long-text' : 'short-text';
  const rows = opts.rows || (opts.textarea ? 3 : 1);
  return `<label class="field${opts.textarea ? ' field-wide' : ''}"><span>${esc(label)}</span><textarea name="${name}" class="${cls}" rows="${rows}"${placeholder}${required}>${esc(value || '')}</textarea></label>`;
}
function tstate(view, defaults) {
  if (!state.tableState[view]) state.tableState[view] = Object.assign({ q: '', page: 1, size: 20, filters: {}, selected: new Set() }, defaults || {});
  return state.tableState[view];
}

/* ---------------- login / bootstrap ---------------- */
$('#login-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const err = $('#login-error');
  err.classList.remove('show');
  try {
    const data = await api('login', {
      method: 'POST',
      body: JSON.stringify({ username: $('#login-user').value.trim(), password: $('#login-pass').value }),
    });
    setToken(data.token || '');
    state.user = data.user;
    $('#login-pass').value = '';
    toast('登录成功', 'ok');
    try { await enterApp(); } catch (ex) { toast(ex.message, 'err'); }
  } catch (ex) {
    err.textContent = ex.message;
    err.classList.add('show');
  }
});
function closeUserMenu() { $('#user-dropdown').classList.add('hidden'); }
function closeNotifPanel() { $('#notif-panel').classList.add('hidden'); }
function showLogin() {
  const err = $('#login-error');
  err.textContent = '';
  err.classList.remove('show');
  closeUserMenu();
  closeNotifPanel();
  $('#notif-badge').classList.add('hidden');
  $('#notif-meta').textContent = '';
  notifRows = [];
  notifHasMore = false;
  $('#notif-list').innerHTML = '';
  $('#app-view').classList.add('hidden');
  $('#boot-view').classList.add('hidden');
  $('#login-view').classList.remove('hidden');
}
let notifRows = [];
let notifHasMore = false;
function renderNotifList() {
  $('#notif-list').innerHTML = notifRows.length
    ? notifRows.map(n =>
      `<div class="notif-item ${n.is_read ? '' : 'unread'}">
        <button type="button" class="notif-open" data-notif-open="${n.id}">
          <div class="notif-item-title">${esc(n.title)}</div>
          ${n.content ? `<div class="notif-item-body">${esc(n.content)}</div>` : ''}
          <div class="notif-item-time">${esc(n.created_at)}</div>
        </button>
        <button type="button" class="notif-del" data-notif-del="${n.id}" title="删除这条消息">×</button>
      </div>`).join('')
      + (notifHasMore ? '<button type="button" class="notif-more" id="notif-more">加载更多</button>' : '')
    : '<div class="notif-empty">暂无消息通知</div>';
  $$('#notif-list [data-notif-open]').forEach(b => b.onclick = () => openNotification(+b.dataset.notifOpen));
  $$('#notif-list [data-notif-del]').forEach(b => b.onclick = () => deleteNotification(+b.dataset.notifDel));
  const more = $('#notif-more');
  if (more) more.onclick = loadMoreNotifications;
}
function applyNotifMeta(res) {
  const badge = $('#notif-badge');
  badge.textContent = res.unread > 99 ? '99+' : String(res.unread || 0);
  badge.classList.toggle('hidden', !res.unread);
  $('#notif-meta').textContent = `未读 ${res.unread || 0} · 共 ${res.total || 0}`;
}
async function loadNotifications(reset = false) {
  if (!state.user) return;
  try {
    const res = await api('notifications', { silent: true });
    applyNotifMeta(res);
    const rows = res.rows || [];
    const panelOpen = !$('#notif-panel').classList.contains('hidden');
    if (reset || !panelOpen) {
      notifRows = rows;
      notifHasMore = !!res.has_more;
    } else {
      const maxId = notifRows.length ? Math.max(...notifRows.map(x => x.id)) : 0;
      const fresh = rows.filter(x => x.id > maxId);
      if (fresh.length) notifRows = [...fresh, ...notifRows];
      if (!notifRows.length) notifHasMore = !!res.has_more;
    }
    renderNotifList();
  } catch (e) {}
}
async function loadMoreNotifications() {
  const btn = $('#notif-more');
  if (!btn || btn.disabled || !notifRows.length) return;
  const before = Math.min(...notifRows.map(x => x.id));
  await withBusy(btn, '加载中…', async () => {
    const res = await api(`notifications?limit=20&before=${before}`, { silent: true });
    applyNotifMeta(res);
    const seen = new Set(notifRows.map(x => x.id));
    notifRows = notifRows.concat((res.rows || []).filter(x => !seen.has(x.id)));
    notifHasMore = !!res.has_more;
    renderNotifList();
  });
}
async function deleteNotification(id) {
  try {
    await api(`notifications/${id}`, { method: 'DELETE' });
    notifRows = notifRows.filter(x => x.id !== id);
    toast('消息已删除', 'ok');
    await loadNotifications();
  } catch (ex) { toast(ex.message, 'err'); }
}
async function openNotification(id) {
  closeNotifPanel();
  const n = notifRows.find(x => x.id === id);
  if (!n) return;
  try {
    await api('notifications/read', { method: 'POST', body: JSON.stringify({ id }) });
    n.is_read = 1;
    loadNotifications();
    if (!n.report_id) return toast('该消息没有关联上报记录', 'err');
    const res = state.user.is_super ? await api('review') : await api('reports');
    const row = (res.rows || []).find(x => x.id === n.report_id);
    if (!row) return toast('该上报记录已不存在或已删除', 'err');
    openReportDetail(row);
  } catch (ex) { toast(ex.message, 'err'); }
}
$('#notif-btn').addEventListener('click', (e) => {
  e.stopPropagation();
  closeUserMenu();
  if ($('#notif-panel').classList.toggle('hidden')) return;
  loadNotifications(true);
});
$('#notif-read-all').addEventListener('click', async () => {
  try {
    await api('notifications/read-all', { method: 'POST' });
    toast('已全部标为已读', 'ok'); loadNotifications(true);
  } catch (ex) { toast(ex.message, 'err'); }
});
$('#notif-clear-read').addEventListener('click', async () => {
  try {
    const res = await api('notifications/clear-read', { method: 'DELETE' });
    toast(`已清空 ${res.deleted || 0} 条已读消息`, 'ok');
    loadNotifications(true);
  } catch (ex) { toast(ex.message, 'err'); }
});
$('#avatar-btn').addEventListener('click', (e) => {
  e.stopPropagation();
  closeNotifPanel();
  $('#user-dropdown').classList.toggle('hidden');
});
document.addEventListener('click', (e) => {
  if (!e.target.closest('#user-menu')) closeUserMenu();
  if (!e.target.closest('#notif-menu')) closeNotifPanel();
});
setInterval(() => { if (state.user) loadNotifications(); }, 10000);
$('#logout-btn').addEventListener('click', async () => {
  closeUserMenu();
  try { await api('logout', { method: 'POST', silent: true }); } catch (e) {}
  setToken('');
  state.user = null;
  showLogin();
  toast('已退出登录', 'ok');
});
$('#change-pw-btn').addEventListener('click', () => {
  closeUserMenu();
  openChangePasswordModal();
});
function openChangePasswordModal() {
  modal(`<div class="modal-head"><h3>修改登录密码</h3><button class="icon-btn" data-close>×</button></div>
    <form id="pw-form"><div class="modal-body">
      <label class="field"><span>原密码 *</span><input type="password" name="old_password" required autocomplete="current-password"></label>
      <div class="muted" style="font-size:12px;margin:-8px 0 14px">忘记原密码？请联系管理员在「账号管理」中为你重置，无法自行跳过。</div>
      <label class="field"><span>新密码（至少 6 位）</span><input type="password" name="new_password" required autocomplete="new-password"></label>
      <label class="field"><span>确认新密码</span><input type="password" name="confirm" required autocomplete="new-password"></label>
    </div><div class="modal-foot"><button type="button" class="btn btn-outline" data-close>取消</button><button type="submit" class="btn btn-primary">保存新密码</button></div></form>`, 'narrow');
  $('#pw-form').onsubmit = (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.target));
    if (d.new_password.length < 6) return toast('新密码至少 6 位', 'err');
    if (d.new_password === d.old_password) return toast('新密码不能与原密码相同', 'err');
    if (d.new_password !== d.confirm) return toast('两次输入的新密码不一致', 'err');
    return withBusy($('#pw-form button[type=submit]'), '保存中…', async () => {
      await api('settings/password', { method: 'POST', body: JSON.stringify({ old_password: d.old_password, new_password: d.new_password }) });
      toast('密码已修改，请妥善保管', 'ok'); closeModal();
    });
  };
}
function collapsedNavGroups() {
  try { return JSON.parse(localStorage.getItem(NAV_GROUP_KEY) || '[]'); } catch (e) { return []; }
}
function applyNavCollapse() {
  const collapsed = collapsedNavGroups();
  $$('.nav-group').forEach(g => {
    const isCollapsed = collapsed.includes(g.dataset.group);
    g.classList.toggle('collapsed', isCollapsed);
    let next = g.nextElementSibling;
    while (next && !next.classList.contains('nav-group')) {
      if (next.classList.contains('nav-item')) {
        next.classList.toggle('nav-folded', isCollapsed || next.dataset.denied === '1');
      }
      next = next.nextElementSibling;
    }
  });
}
$('#mobile-menu').addEventListener('click', () => $('.sidebar').classList.toggle('open'));
$('#nav').addEventListener('click', (e) => {
  const g = e.target.closest('.nav-group');
  if (g) {
    const name = g.dataset.group;
    const cur = collapsedNavGroups();
    const next = cur.includes(name) ? cur.filter(x => x !== name) : [...cur, name];
    try { localStorage.setItem(NAV_GROUP_KEY, JSON.stringify(next)); } catch (err) {}
    applyNavCollapse();
    return;
  }
  const a = e.target.closest('.nav-item');
  if (a) $('.sidebar').classList.remove('open');
});

async function enterApp() {
  const boot = await api('bootstrap');
  state.user = boot.user;
  state.options = boot.options;
  $('#admin-chip').textContent = boot.user.username;
  $('#avatar-char').textContent = (boot.user.username || '?').slice(0, 1).toUpperCase();
  $('#user-drop-name').textContent = boot.user.username;
  $('#role-tag').textContent = boot.user.role_name || '未分配角色';
  $('#role-tag').classList.toggle('readonly', !canAnyEdit());
  $$('.nav-item').forEach(a => {
    const v = a.dataset.view;
    const show = v === 'screen' ? true
      : v === 'screen-manage' ? !!(state.user.is_super || state.user.is_group_leader)
      : (v === 'trash' || v === 'mail-config') ? !!state.user.is_super
      : can(v) && !((v === 'review' || v === 'leads') && !state.user.is_super);
    a.dataset.denied = show ? '' : '1';
    a.classList.toggle('hidden', !show);
  });
  $$('.nav-group').forEach(g => {
    let next = g.nextElementSibling, visible = false;
    while (next && !next.classList.contains('nav-group')) {
      if (next.classList.contains('nav-item') && next.dataset.denied !== '1') visible = true;
      next = next.nextElementSibling;
    }
    g.classList.toggle('hidden', !visible);
  });
  const navEl = $('#nav');
  navEl.classList.add('no-anim');
  applyNavCollapse();
  setTimeout(() => navEl.classList.remove('no-anim'), 60);
  $('#login-view').classList.add('hidden');
  $('#boot-view').classList.add('hidden');
  $('#app-view').classList.remove('hidden');
  const cnt = await api('nav-counts', { silent: true }).catch(() => null);
  $('#nav-count-devices').textContent = cnt?.counts?.devices ?? '';
  $('#nav-count-sims').textContent = cnt?.counts?.sims ?? '';
  $('#nav-count-wechats').textContent = cnt?.counts?.wechats ?? '';
  if (state.user.is_super) {
    const tr = await api('trash', { silent: true }).catch(() => null);
    $('#nav-count-trash').textContent = tr ? (Object.values(tr.counts || {}).reduce((a, b) => a + b, 0) || '') : '';
  }
  loadNotifications();
  const hash = location.hash.replace('#', '');
  renderView(VIEW_TITLES[hash] ? hash : '');
}
async function start() {
  try {
    const me = await api('me', { silent: true });
    if (me.user) {
      state.user = me.user;
      await enterApp();
      return;
    }
  } catch (e) {}
  setToken('');
  state.user = null;
  showLogin();
}
window.addEventListener('hashchange', () => {
  if (!state.user) return;
  const v = location.hash.replace('#', '');
  if (VIEW_TITLES[v]) renderView(v);
});

/* ---------------- router ---------------- */
function renderView(name) {
  if (!VIEW_TITLES[name] || (name === 'screen-manage' ? !state.user
    : (name === 'trash' || name === 'mail-config') ? !state.user?.is_super : !can(name))) {
    const firstNav = $$('.nav-item').find(a => a.dataset.view && VIEW_TITLES[a.dataset.view]
      && !a.classList.contains('hidden')
      && ((a.dataset.view === 'trash' || a.dataset.view === 'mail-config')
        ? !!state.user?.is_super : can(a.dataset.view)));
    const first = firstNav ? firstNav.dataset.view : Object.keys(VIEW_TITLES).find(k => can(k));
    if (!first) {
      state.view = '';
      $('#page-title').textContent = '暂无权限';
      $('#page-sub').textContent = '请联系超级管理员分配菜单权限';
      $$('.nav-item').forEach(a => a.classList.remove('active'));
      $('#view-root').innerHTML = '<div class="card"><div class="empty">当前账号未分配任何菜单权限，请联系超级管理员。</div></div>';
      return;
    }
    name = first;
    location.hash = '#' + name;
  }
  state.view = name;
  $('#page-title').textContent = VIEW_TITLES[name][0];
  $('#page-sub').textContent = VIEW_TITLES[name][1];
  $$('.nav-item').forEach(a => a.classList.toggle('active', a.dataset.view === name));
  const root = $('#view-root');
  root.innerHTML = '';
  closePopover();
  const fn = {
    'screen-manage': renderScreenManage,
    'screen-signs': (root) => renderScreenList(root, 'screen-signs'),
    'screen-visits': (root) => renderScreenList(root, 'screen-visits'),
    devices: renderDevices, sims: renderSims,
    wechats: renderWechats, notes: renderNotes, cancelled: renderCancelled,
    reports: renderReports, review: renderReview, leads: renderLeads, lookup: renderLookup,
    employees: renderEmployees, options: renderOptions, logs: renderLogs, users: renderUsers,
    trash: renderTrash, 'mail-config': renderMailConfig,
  }[name];
  fn(root);
}

/* ---------------- screen target management ---------------- */
async function renderScreenManage(root) {
  root.innerHTML = '<div class="card"><div class="empty">加载中…</div></div>';
  let d;
  try { d = await api('screen'); } catch (e) { return; }
  const groups = (d.groups || []).filter(g => g.can_edit_target);
  root.innerHTML = `<div class="card"><div class="card-head"><h3>今日目标设置（${esc(d.date)}）</h3><small>仅显示你负责的小组 · 每日自动归零</small></div>
    <div class="card-body"><div class="form-grid">${groups.map(g => `
      <div class="card" style="padding:16px">
        <div style="font-weight:700;font-size:15px;margin-bottom:6px">${esc(g.name)} <span class="badge b-info">组长：${esc(g.leader_name || '未设置')}</span></div>
        <div class="muted" style="font-size:12px;margin-bottom:12px">今日已完成 ${g.completed} · ${g.target_set ? '已设目标 ' + g.target : '尚未设置目标'}</div>
        <div style="display:flex;gap:8px;align-items:center">
          <input type="number" min="0" max="1000000" step="1" data-target="${g.dept_id}" value="${g.target_set ? g.target : ''}" placeholder="今日目标数" style="max-width:180px">
          <button type="button" class="btn btn-primary" data-save-target="${g.dept_id}">保存</button>
        </div>
      </div>`).join('') || '<div class="empty">你不是任何小组的组长，无需设置目标</div>'}</div></div></div>`;
  $$('[data-save-target]', root).forEach(b => b.onclick = async () => {
    const did = +b.dataset.saveTarget;
    const inp = $(`[data-target="${did}"]`, root);
    const v = Number(inp.value);
    if (!Number.isInteger(v) || v < 0 || v > 1000000) return toast('目标数需为 0 ~ 1000000 的整数', 'err');
    await withBusy(b, '保存中…', async () => {
      await api('screen/target', { method: 'POST', body: JSON.stringify({ dept_id: did, target_count: v }) });
      toast('今日目标已保存', 'ok');
      renderScreenManage(root);
    });
  });
}

/* ---------------- screen sign orders / visits ---------------- */
const SCREEN_LIST_META = {
  'screen-signs': {
    label: '网络签单',
    fields: [['customer', '客户'], ['amount', '签单金额'], ['owner', '签单人']],
    tip: '每行一条，逗号或 Tab 分隔：客户, 签单金额, 签单人（如：戴总, 58.8w, 黄振栋）',
  },
  'screen-visits': {
    label: '到访记录',
    fields: [['customer', '客户'], ['visit_time', '到访时间'], ['source', '来源'], ['receiver', '接待人']],
    tip: '每行一条，逗号或 Tab 分隔：客户, 到访时间, 来源, 接待人（如：戴总, 09:30, 小程序, 黄振栋）',
  },
};
async function renderScreenList(root, type) {
  const meta = SCREEN_LIST_META[type];
  const editable = can(type, 'edit');
  const dis = editable ? '' : ' disabled';
  root.innerHTML = '<div class="card"><div class="empty">加载中…</div></div>';
  let d;
  try { d = await api(type); } catch (e) { root.innerHTML = `<div class="card"><div class="empty">${esc(e.message)}</div></div>`; return; }
  const rows = d.rows || [];
  root.innerHTML = `<div class="card">
      <div class="card-head"><h3>大屏栏目设置</h3><small>保存后目标大屏 10 秒内自动同步，也可点「↻ 刷新」立即生效</small></div>
      <div class="card-body">
        <div style="display:flex;gap:8px;align-items:center;max-width:640px">
          <input id="sl-title" value="${esc(d.title)}" placeholder="大屏栏目标题"${dis}>
          <button type="button" class="btn btn-primary" id="sl-title-save"${dis}>保存标题</button>
        </div>
        <div style="margin-top:16px;max-width:900px">
          <label class="field"><span>批量粘贴覆盖（每行一条，逗号或 Tab 分隔）</span>
            <textarea id="sl-bulk" class="long-text" rows="6" placeholder="${esc(meta.tip)}"${dis}></textarea></label>
          <div style="margin-top:10px">
            <button type="button" class="btn btn-outline" id="sl-bulk-save"${dis}>批量覆盖全部 ${esc(meta.label)}</button>
            <span class="muted" style="font-size:12px;margin-left:10px">将替换当前 ${rows.length} 条数据</span>
          </div>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="card-head"><h3>${esc(meta.label)}（共 ${rows.length} 条）</h3>
        ${editable ? '<button type="button" class="btn btn-primary" id="sl-add">+ 新增一条</button>' : ''}</div>
      <div class="card-body">${rows.length ? `<table><thead><tr><th style="width:70px">序号</th>
        ${meta.fields.map(f => `<th>${esc(f[1])}</th>`).join('')}
        <th style="width:90px">排序</th>${editable ? '<th style="width:140px">操作</th>' : ''}</tr></thead><tbody>
        ${rows.map((r, i) => `<tr><td class="muted">${String(i + 1).padStart(2, '0')}</td>
          ${meta.fields.map(f => `<td>${esc(r[f[0]] || '—')}</td>`).join('')}
          <td class="muted">${r.sort_order ?? i}</td>
          ${editable ? `<td><button type="button" class="link-btn" data-edit="${r.id}">编辑</button>
            <button type="button" class="link-btn danger" data-del="${r.id}">删除</button></td>` : ''}</tr>`).join('')}
        </tbody></table>` : '<div class="empty">暂无数据，可点「+ 新增一条」或在上方批量粘贴</div>'}</div>
    </div>`;

  function formFields(row) {
    return [{ title: '基本信息', fields: [
      ...meta.fields.map(([k, lb]) => {
        let v = row ? (row[k] || '') : '';
        if (k === 'visit_time' && /^\d{1,2}:\d{2}$/.test(v)) {
          v = String(Number(v.split(':')[0])).padStart(2, '0') + ':' + v.split(':')[1];
        }
        return { name: k, label: lb, value: v, required: k !== 'source',
          ...(k === 'visit_time' ? { type: 'time' } : {}) };
      }),
      { name: 'sort_order', label: '排序（小的在前）', value: row ? (row.sort_order ?? 0) : rows.length, type: 'number' },
    ] }];
  }
  function saveRow(row) {
    openForm((row ? '编辑' : '新增') + meta.label, formFields(row), async (data) => {
      await api(row ? type + '/' + row.id : type, { method: 'POST', body: JSON.stringify(data) });
      toast((row ? '已保存' : '已新增') + meta.label, 'ok');
      renderScreenList(root, type);
    });
  }
  if (editable) {
    $('#sl-title-save').onclick = () => withBusy($('#sl-title-save'), '保存中…', async () => {
      const title = $('#sl-title').value.trim();
      if (!title) return toast('栏目标题不能为空', 'err');
      try { await api(type + '/title', { method: 'POST', body: JSON.stringify({ title }) });
        toast('大屏标题已保存', 'ok'); renderScreenList(root, type);
      } catch (e) { toast(e.message, 'err'); }
    });
    $('#sl-bulk-save').onclick = () => confirmDelete(
      `批量覆盖会替换当前全部 ${rows.length} 条「${meta.label}」，确定继续？`,
      async () => {
        const text = $('#sl-bulk').value.trim();
        if (!text) return toast('请先粘贴要导入的数据', 'err');
        const res = await api(type + '/bulk', { method: 'POST', body: JSON.stringify({ text }) });
        toast('已导入 ' + res.count + ' 条' + meta.label, 'ok');
        renderScreenList(root, type);
      },
      '每行格式：' + meta.tip);
    $('#sl-add').onclick = () => saveRow(null);
    $$('[data-edit]', root).forEach(b => b.onclick = () => {
      const row = rows.find(r => String(r.id) === b.dataset.edit);
      if (row) saveRow(row);
    });
    $$('[data-del]', root).forEach(b => b.onclick = () => {
      const row = rows.find(r => String(r.id) === b.dataset.del);
      if (!row) return;
      confirmDelete(`确定删除「${row[meta.fields[0][0]]}」？`, async () => {
        await api(type + '/' + row.id, { method: 'DELETE' });
        toast('已删除', 'ok'); renderScreenList(root, type);
      }, '删除后目标大屏将不再显示该条记录。');
    });
  }
}

/* ---------------- shared table helpers ---------------- */
function selectHtml(name, label, options, value, includeAll = true, allLabel = '全部') {
  return `<label class="field" style="margin:0"><select name="${name}" data-filter="${name}" aria-label="${esc(label)}">
    ${includeAll ? `<option value="">${allLabel}</option>` : ''}
    ${options.map(v => `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(v || '空')}</option>`).join('')}
  </select></label>`;
}
function buildQuery(ts, mapped) {
  const p = new URLSearchParams();
  if (ts.q) p.set('q', ts.q);
  p.set('page', ts.page);
  p.set('size', ts.size);
  Object.entries(mapped).forEach(([key, param]) => {
    if (ts.filters[key]) p.set(param, ts.filters[key]);
  });
  return p.toString();
}
function renderPager(ts, total, refresh) {
  const pages = Math.max(1, Math.ceil(total / ts.size));
  const el = $('#pager');
  if (!el) return;
  el.innerHTML = `<span>共 <b>${total}</b> 条 · 第 ${ts.page} / ${pages} 页</span>
    <div class="pager-btns">
      <select id="page-size" style="width:auto;padding:5px 8px;font-size:12px">
        ${[20, 50, 100, 200].map(n => `<option value="${n}" ${n === ts.size ? 'selected' : ''}>${n} 条/页</option>`).join('')}
      </select>
      <button class="btn btn-outline btn-sm" data-p="prev" ${ts.page <= 1 ? 'disabled' : ''}>上一页</button>
      <button class="btn btn-outline btn-sm" data-p="next" ${ts.page >= pages ? 'disabled' : ''}>下一页</button>
    </div>`;
  el.querySelector('#page-size').onchange = (e) => { ts.size = +e.target.value; ts.page = 1; refresh(); };
  el.querySelectorAll('[data-p]').forEach(b => b.onclick = () => {
    if (b.dataset.p === 'prev' && ts.page > 1) ts.page--;
    if (b.dataset.p === 'next' && ts.page < pages) ts.page++;
    refresh();
  });
}
function bindToolbar(root, ts, refresh, filterMap) {
  const search = root.querySelector('[data-search]');
  let timer;
  if (search) {
    search.value = ts.q || '';
    search.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => { ts.q = search.value.trim(); ts.page = 1; refresh(); }, 220);
    });
  }
  root.querySelectorAll('[data-filter]').forEach(sel => {
    const key = sel.dataset.filter;
    if (ts.filters[key]) sel.value = ts.filters[key];
    sel.addEventListener('change', () => { ts.filters[key] = sel.value; ts.page = 1; refresh(); });
  });
}
function bindQuickBadges(scope, onSave) {
  const editable = can(state.view, 'edit');
  scope.querySelectorAll('[data-quick]').forEach(el => {
    if (!editable) {
      el.classList.add('badge-static', 'readonly');
      el.removeAttribute('data-quick');
      return;
    }
    el.addEventListener('click', (e) => {
      e.stopPropagation();
      const kind = el.dataset.quick;
      const cat = el.dataset.cat || '账号状态';
      openStatusPopover(el, {
        title: el.dataset.title || '修改状态',
        options: optList(cat),
        current: el.dataset.status || '',
        onSave: (val) => onSave(el, kind, val),
      });
    });
  });
}
function openStatusPopover(anchor, cfg) {
  closePopover();
  const pop = document.createElement('div');
  pop.className = 'popover';
  pop.innerHTML = `<h4>${esc(cfg.title)}</h4>
    <div class="pop-chips">${cfg.options.map(v => `<span class="chip ${v === cfg.current ? 'active' : ''}" data-v="${esc(v)}">${esc(v)}</span>`).join('')}</div>`;
  $('#popover-root').appendChild(pop);
  const chips = $$('.chip', pop);
  chips.forEach(c => c.addEventListener('click', () => withBusy(c, '保存中…', async () => {
    try { await cfg.onSave(c.dataset.v); closePopover(); } catch (e) { toast(e.message, 'err'); }
  })));
  const r = anchor.getBoundingClientRect();
  pop.style.left = Math.min(Math.max(8, r.left), window.innerWidth - 275) + 'px';
  pop.style.top = Math.min(r.bottom + 6, window.innerHeight - 220) + 'px';
  setTimeout(() => {
    const onDoc = (e) => { if (!pop.contains(e.target) && e.target !== anchor) { closePopover(); document.removeEventListener('mousedown', onDoc); } };
    document.addEventListener('mousedown', onDoc);
  }, 0);
}
function closePopover() { $('#popover-root').innerHTML = ''; }

function modal(html, wide = '') {
  $('#modal-root').innerHTML = `<div class="modal-mask"><div class="modal ${wide}">${html}</div></div>`;
  const mask = $('.modal-mask');
  mask.addEventListener('mousedown', e => { if (e.target === mask) closeModal(); });
  $$('[data-close]').forEach(b => b.addEventListener('click', closeModal));
}
function closeModal() { $('#modal-root').innerHTML = ''; }
function confirmDelete(text, onConfirm, hint = '删除操作会记入日志；业务台账可在「回收站」恢复。') {
  modal(`<div class="modal-head"><h3>确认删除</h3><button class="icon-btn" data-close>×</button></div>
    <div class="modal-body"><p>${esc(text)}</p><p class="muted" style="font-size:12px">${esc(hint)}</p></div>
    <div class="modal-foot"><button class="btn btn-outline" data-close>取消</button><button class="btn btn-danger" id="confirm-del">确认删除</button></div>`, 'narrow');
  $('#confirm-del').onclick = () => withBusy($('#confirm-del'), '删除中…', async () => {
    try { await onConfirm(); closeModal(); } catch (e) { toast(e.message, 'err'); }
  });
}
function openForm(title, sections, onSubmit) {
  const body = sections.map(sec => `<div class="form-section"><h4>${esc(sec.title)}</h4>
    <div class="form-grid">${sec.fields.map(f => inputField(f.name, f.label, f.value, f)).join('')}</div></div>`).join('');
  modal(`<div class="modal-head"><h3>${esc(title)}</h3><button class="icon-btn" data-close>×</button></div>
    <form id="entity-form"><div class="modal-body">${body}</div>
    <div class="modal-foot"><button type="button" class="btn btn-outline" data-close>取消</button><button type="submit" class="btn btn-primary">保存</button></div></form>`);
  $$('#entity-form textarea').forEach(ta => ta.addEventListener('keydown', e => {
    if (e.key !== 'Enter') return;
    if (ta.classList.contains('short-text') || e.ctrlKey || e.metaKey) {
      e.preventDefault();
      $('#entity-form').requestSubmit();
    }
  }));
  $('#entity-form').onsubmit = (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const data = {};
    fd.forEach((v, k) => data[k] = String(v).trim());
    return withBusy($('#entity-form button[type=submit]'), '保存中…', async () => {
      try { await onSubmit(data); closeModal(); } catch (ex) { toast(ex.message, 'err'); }
    });
  };
}

/* ---------------- devices ---------------- */
function renderDevices(root) {
  const ts = tstate('devices');
  const editable = can('devices', 'edit');
  const dis = editable ? '' : ' disabled';
  root.innerHTML = `<div class="card">
    <div class="toolbar">
      <input class="search" data-search placeholder="搜索编号 / 运营人 / 号码 / 抖音uid…">
      ${selectHtml('operator', '运营人', optList('运营人'), ts.filters.operator)}
      ${selectHtml('status', '账号状态', optList('账号状态'), ts.filters.status)}
      ${selectHtml('carrier', '运营商', optList('运营商'), ts.filters.carrier)}
      <select data-filter="slot" aria-label="卡槽">
        <option value="">全部卡槽</option><option value="dual" ${ts.filters.slot === 'dual' ? 'selected' : ''}>双卡设备</option>
        <option value="single" ${ts.filters.slot === 'single' ? 'selected' : ''}>单卡设备</option>
        <option value="empty" ${ts.filters.slot === 'empty' ? 'selected' : ''}>无卡/空设备</option>
      </select>
      <div class="spacer"></div>
      ${editable ? '<button class="btn btn-primary btn-sm" id="add-device">+ 新增设备</button>' : '<span class="role-tag readonly">只读视图</span>'}
    </div>
    <div id="batch-slot"></div>
    <div class="table-scroll" id="table-area"></div>
    <div id="pager" class="pager"></div>
  </div>`;
  bindToolbar(root, ts, loadDevices, {});
  if (editable) $('#add-device').onclick = () => deviceForm(null);
  loadDevices();

  async function loadDevices() {
    const res = await api('devices?' + buildQuery(ts, { operator: 'operator', status: 'status', carrier: 'carrier', slot: 'slot' }));
    const rows = res.rows;
    const selected = ts.selected;
    const slotCell = (r, n) => {
      const num = r[`slot${n}_number`];
      const carrier = r[`slot${n}_carrier`];
      const uid = r[`slot${n}_douyin_uid`];
      const bind = r[`slot${n}_bind_number`];
      const st = r[`slot${n}_status`];
      if (!num && !carrier && !uid && !bind && !st) return '<span class="empty-cell">—</span>';
      return `<div class="slot-box"><div class="primary-val">${esc(num || '无卡号')}</div>
        <div class="sub-val">${carrier ? esc(carrier) + ' · ' : ''}uid ${esc(uid || '—')}${bind && bind !== num ? ' · 绑定 ' + esc(bind) : ''}</div>
        <div style="margin-top:3px">${badge(st)}</div></div>`;
    };
    $('#table-area').innerHTML = `<table><thead>
      <tr class="group"><th rowspan="2" style="width:38px"><input type="checkbox" class="checkbox" id="chk-all"${dis}></th>
        <th rowspan="2">设备编号</th><th rowspan="2">运营人</th><th colspan="5">卡槽 1</th><th colspan="5">卡槽 2</th><th rowspan="2">操作</th></tr>
      <tr><th>号码</th><th>运营商</th><th>抖音uid</th><th>绑定号码</th><th>账号状态</th>
          <th>号码</th><th>运营商</th><th>抖音uid</th><th>绑定号码</th><th>账号状态</th></tr></thead><tbody>
      ${rows.map(r => `<tr class="${selected.has(r.id) ? 'selected' : ''}" data-id="${r.id}">
        <td><input type="checkbox" class="checkbox chk-row" value="${r.id}" ${selected.has(r.id) ? 'checked' : ''}${dis}></td>
        <td class="num"><b>${esc(r.device_no)}</b></td>
        <td>${esc(r.operator || '—')}</td>
        <td class="num">${esc(r.slot1_number || '—')}</td><td>${esc(r.slot1_carrier || '—')}</td>
        <td class="num">${esc(r.slot1_douyin_uid || '—')}</td><td class="num">${esc(r.slot1_bind_number || '—')}</td>
        <td><span class="badge ${statusClass(r.slot1_status)}" data-quick="device" data-slot="1" data-cat="账号状态" data-status="${esc(r.slot1_status)}">${esc(r.slot1_status || '未设置')}</span></td>
        <td class="num">${esc(r.slot2_number || '—')}</td><td>${esc(r.slot2_carrier || '—')}</td>
        <td class="num">${esc(r.slot2_douyin_uid || '—')}</td><td class="num">${esc(r.slot2_bind_number || '—')}</td>
        <td><span class="badge ${statusClass(r.slot2_status)}" data-quick="device" data-slot="2" data-cat="账号状态" data-status="${esc(r.slot2_status)}">${esc(r.slot2_status || '未设置')}</span></td>
        <td class="actions"><button class="link-btn" data-act="detail"${dis}>详情</button><button class="link-btn" data-act="edit"${dis}>编辑</button><button class="link-btn danger" data-act="del"${dis}>删除</button></td>
      </tr>`).join('') || '<tr><td colspan="14" class="empty"><div class="empty-icon">▣</div>没有符合条件的设备</td></tr>'}
      </tbody></table>`;
    renderPager(ts, res.total, loadDevices);
    bindQuickBadges($('#table-area'), async (el, kind, val) => {
      const d = await api(`devices/${el.closest('tr').dataset.id}/status`, {
        method: 'PATCH', body: JSON.stringify({ slot: el.dataset.slot, status: val }),
      });
      el.dataset.status = val;
      el.textContent = val || '未设置';
      el.className = 'badge ' + statusClass(val);
      toast('状态已更新', 'ok');
    });
    $$('#table-area tbody tr').forEach(tr => {
      const id = +tr.dataset.id;
      const row = rows.find(x => x.id === id);
      tr.querySelector('.chk-row').onchange = (e) => {
        if (e.target.checked) selected.add(id); else selected.delete(id);
        tr.classList.toggle('selected', e.target.checked);
        renderBatchBar();
      };
      tr.querySelector('[data-act="edit"]').onclick = () => deviceForm(row);
      tr.querySelector('[data-act="del"]').onclick = () => confirmDelete(`确定删除设备 ${row.device_no} 吗？`, async () => {
        await api('devices/' + id, { method: 'DELETE' }); selected.delete(id); toast('已删除，可在回收站恢复', 'ok'); loadDevices();
      });
      tr.querySelector('[data-act="detail"]').onclick = () => deviceDetail(row);
    });
    $('#chk-all').onchange = (e) => {
      rows.forEach(r => e.target.checked ? selected.add(r.id) : selected.delete(r.id));
      loadDevices();
    };
    renderBatchBar();
  }
  function renderBatchBar() {
    const box = $('#batch-slot');
    if (!can(state.view, 'edit') || !ts.selected.size) { box.innerHTML = ''; return; }
    box.innerHTML = `<div class="batch-bar" style="margin:12px 16px 0">
      <span>已选 <b>${ts.selected.size}</b> 条</span>
      <select id="batch-slot-no" style="width:auto"><option value="1">卡槽1状态</option><option value="2">卡槽2状态</option></select>
      <select id="batch-status" style="width:auto"><option value="">--选择状态--</option>${optList('账号状态').map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join('')}</select>
      <button class="btn btn-primary btn-sm" id="batch-apply">批量应用</button>
      <button class="btn btn-ghost btn-sm" id="batch-clear">取消选择</button></div>`;
    $('#batch-apply').onclick = () => {
      const status = $('#batch-status').value;
      if (!status) return toast('请选择状态', 'err');
      return withBusy($('#batch-apply'), '处理中…', async () => {
        try {
          const r = await api('devices/batch-status', {
            method: 'POST', body: JSON.stringify({ ids: [...ts.selected], slot: $('#batch-slot-no').value, status }),
          });
          toast(`已更新 ${r.count} 条记录`, 'ok'); ts.selected.clear(); loadDevices();
        } catch (ex) { toast(ex.message, 'err'); }
      });
    };
    $('#batch-clear').onclick = () => { ts.selected.clear(); loadDevices(); };
  }
  function deviceForm(row) {
    const ops = optList('运营人'), carriers = optList('运营商'), statuses = optList('账号状态');
    openForm(row ? `编辑设备 ${row.device_no}` : '新增设备', [
      { title: '基础信息', fields: [
        { name: 'device_no', label: '设备编号', value: row?.device_no, placeholder: '如 156 或 P11', required: true },
        { name: 'operator', label: '运营人', value: row?.operator, list: 'operator', values: ops },
      ]},
      { title: '卡槽 1', fields: [
        { name: 'slot1_number', label: '卡槽1号码', value: row?.slot1_number, placeholder: '11位手机号' },
        { name: 'slot1_carrier', label: '运营商', value: row?.slot1_carrier, list: 'carrier', values: carriers },
        { name: 'slot1_douyin_uid', label: '抖音uid', value: row?.slot1_douyin_uid },
        { name: 'slot1_bind_number', label: '绑定号码', value: row?.slot1_bind_number },
        { name: 'slot1_status', label: '账号状态', value: row?.slot1_status, list: 'status', values: statuses },
      ]},
      { title: '卡槽 2', fields: [
        { name: 'slot2_number', label: '卡槽2号码', value: row?.slot2_number, placeholder: '11位手机号' },
        { name: 'slot2_carrier', label: '运营商', value: row?.slot2_carrier, list: 'carrier', values: carriers },
        { name: 'slot2_douyin_uid', label: '抖音uid', value: row?.slot2_douyin_uid },
        { name: 'slot2_bind_number', label: '绑定号码', value: row?.slot2_bind_number },
        { name: 'slot2_status', label: '账号状态', value: row?.slot2_status, list: 'status', values: statuses },
      ]},
    ], async (d) => {
      if (row) await api('devices/' + row.id, { method: 'PUT', body: JSON.stringify(d) });
      else await api('devices', { method: 'POST', body: JSON.stringify(d) });
      toast(row ? '设备已更新' : '设备已新增', 'ok'); loadDevices();
    });
  }
  function deviceDetail(row) {
    const item = (label, val, quick) => `<div class="detail-item"><span>${label}</span><strong>${quick ? badge(val, 'data-quick="device" data-slot="' + quick + '" data-cat="账号状态" data-status="' + esc(val) + '"') : esc(val || '—')}</strong></div>`;
    modal(`<div class="modal-head"><h3>设备 ${esc(row.device_no)} · 详情</h3><button class="icon-btn" data-close>×</button></div>
      <div class="modal-body">
        <div class="form-section"><h4>基础信息</h4><div class="detail-grid">${item('设备编号', row.device_no)}${item('运营人', row.operator)}</div></div>
        <div class="form-section"><h4>卡槽 1（点击状态可直接修改）</h4><div class="detail-grid">
          ${item('卡槽1号码', row.slot1_number)}${item('运营商', row.slot1_carrier)}${item('抖音uid', row.slot1_douyin_uid)}
          ${item('绑定号码', row.slot1_bind_number)}${item('账号状态', row.slot1_status, '1')}</div></div>
        <div class="form-section"><h4>卡槽 2（点击状态可直接修改）</h4><div class="detail-grid">
          ${item('卡槽2号码', row.slot2_number)}${item('运营商', row.slot2_carrier)}${item('抖音uid', row.slot2_douyin_uid)}
          ${item('绑定号码', row.slot2_bind_number)}${item('账号状态', row.slot2_status, '2')}</div></div>
        <div class="muted" style="font-size:12px">创建：${esc(row.created_at)} · 最近更新：${esc(row.updated_at)}</div>
      </div>
      <div class="modal-foot"><button class="btn btn-outline" data-close>关闭</button>${can('devices', 'edit') ? '<button class="btn btn-primary" id="detail-edit">编辑此设备</button>' : ''}</div>`, 'wide');
    bindQuickBadges($('#modal-root'), async (el, kind, val) => {
      await api(`devices/${row.id}/status`, { method: 'PATCH', body: JSON.stringify({ slot: el.dataset.slot, status: val }) });
      el.dataset.status = val; el.textContent = val || '未设置'; el.className = 'badge ' + statusClass(val);
      toast('状态已更新', 'ok'); loadDevices();
    });
    if ($('#detail-edit')) $('#detail-edit').onclick = () => { closeModal(); deviceForm(row); };
  }
}

/* ---------------- sims ---------------- */
function renderSims(root) {
  const ts = tstate('sims');
  const editable = can('sims', 'edit');
  const dis = editable ? '' : ' disabled';
  root.innerHTML = `<div class="card">
    <div class="toolbar">
      <input class="search" data-search placeholder="搜索姓名 / 手机号 / 备注 / APP…">
      ${selectHtml('usage', '使用情况', optList('使用状态'), ts.filters.usage)}
      ${selectHtml('douyin', '抖音状态', optList('抖音状态'), ts.filters.douyin)}
      ${selectHtml('card_type', '主副卡', optList('主副卡'), ts.filters.card_type)}
      ${selectHtml('carrier', '运营商', optList('运营商'), ts.filters.carrier)}
      <div class="spacer"></div>
      ${editable ? '<button class="btn btn-primary btn-sm" id="add-sim">+ 新增手机卡</button>' : '<span class="role-tag readonly">只读视图</span>'}
    </div>
    <div id="batch-slot"></div>
    <div class="table-scroll" id="table-area"></div>
    <div id="pager" class="pager"></div>
  </div>`;
  bindToolbar(root, ts, loadSims, {});
  if (editable) $('#add-sim').onclick = () => simForm(null);
  loadSims();

  async function loadSims() {
    const res = await api('sims?' + buildQuery(ts, { usage: 'usage', douyin: 'douyin', card_type: 'card_type', carrier: 'carrier' }));
    const rows = res.rows;
    $('#table-area').innerHTML = `<table><thead><tr>
      <th style="width:38px"><input type="checkbox" class="checkbox" id="chk-all"${dis}></th>
      <th>编号</th><th>姓名</th><th>手机号码</th><th>主副卡</th><th>使用情况</th><th>抖音状态</th>
      <th>绑定APP</th><th>备注</th><th>运营商</th><th>操作</th></tr></thead><tbody>
      ${rows.map(r => `<tr class="${ts.selected.has(r.id) ? 'selected' : ''}" data-id="${r.id}">
        <td><input type="checkbox" class="checkbox chk-row" value="${r.id}" ${ts.selected.has(r.id) ? 'checked' : ''}${dis}></td>
        <td class="num">${esc(r.card_no)}</td><td>${esc(r.name || '—')}</td><td class="num"><b>${esc(r.phone || '—')}</b></td>
        <td>${esc(r.card_type || '—')}</td>
        <td><span class="badge ${statusClass(r.usage_status)}" data-quick="usage" data-cat="使用状态" data-title="修改使用情况" data-status="${esc(r.usage_status)}">${esc(r.usage_status || '未设置')}</span></td>
        <td><span class="badge ${statusClass(r.douyin_status)}" data-quick="douyin" data-cat="抖音状态" data-title="修改抖音状态" data-status="${esc(r.douyin_status)}">${esc(r.douyin_status || '未设置')}</span></td>
        <td>${esc(r.bound_apps || '—')}</td><td style="white-space:pre-wrap">${esc(r.remark || '—')}</td><td>${esc(r.carrier || '—')}</td>
        <td class="actions"><button class="link-btn" data-act="edit"${dis}>编辑</button><button class="link-btn danger" data-act="del"${dis}>删除</button></td>
      </tr>`).join('') || '<tr><td colspan="11" class="empty"><div class="empty-icon">▤</div>没有符合条件的手机卡</td></tr>'}
      </tbody></table>`;
    renderPager(ts, res.total, loadSims);
    bindQuickBadges($('#table-area'), async (el, kind, val) => {
      const field = kind === 'usage' ? 'usage_status' : 'douyin_status';
      await api(`sims/${el.closest('tr').dataset.id}/status`, { method: 'PATCH', body: JSON.stringify({ field, status: val }) });
      el.dataset.status = val; el.textContent = val || '未设置'; el.className = 'badge ' + statusClass(val);
      toast('状态已更新', 'ok');
    });
    $$('#table-area tbody tr').forEach(tr => {
      const id = +tr.dataset.id, row = rows.find(x => x.id === id);
      tr.querySelector('.chk-row').onchange = (e) => {
        e.target.checked ? ts.selected.add(id) : ts.selected.delete(id);
        tr.classList.toggle('selected', e.target.checked); renderBatchBar();
      };
      tr.querySelector('[data-act="edit"]').onclick = () => simForm(row);
      tr.querySelector('[data-act="del"]').onclick = () => confirmDelete(`确定删除手机号 ${row.phone} 吗？`, async () => {
        await api('sims/' + id, { method: 'DELETE' }); ts.selected.delete(id); toast('已删除，可在回收站恢复', 'ok'); loadSims();
      });
    });
    $('#chk-all').onchange = (e) => { rows.forEach(r => e.target.checked ? ts.selected.add(r.id) : ts.selected.delete(r.id)); loadSims(); };
    renderBatchBar();
  }
  function renderBatchBar() {
    const box = $('#batch-slot');
    if (!can(state.view, 'edit') || !ts.selected.size) { box.innerHTML = ''; return; }
    box.innerHTML = `<div class="batch-bar" style="margin:12px 16px 0"><span>已选 <b>${ts.selected.size}</b> 条</span>
      <select id="batch-field"><option value="usage_status">使用情况</option><option value="douyin_status">抖音状态</option></select>
      <select id="batch-status" style="width:auto"><option value="">--选择状态--</option></select>
      <button class="btn btn-primary btn-sm" id="batch-apply">批量应用</button>
      <button class="btn btn-ghost btn-sm" id="batch-clear">取消选择</button></div>`;
    const sync = () => {
      const cat = $('#batch-field').value === 'usage_status' ? '使用状态' : '抖音状态';
      $('#batch-status').innerHTML = '<option value="">--选择状态--</option>' + optList(cat).map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join('');
    };
    sync();
    $('#batch-field').onchange = sync;
    $('#batch-apply').onclick = () => {
      const status = $('#batch-status').value;
      if (!status) return toast('请选择状态', 'err');
      return withBusy($('#batch-apply'), '处理中…', async () => {
        try {
          const r = await api('sims/batch-status', {
            method: 'POST', body: JSON.stringify({ ids: [...ts.selected], field: $('#batch-field').value, status }),
          });
          toast(`已更新 ${r.count} 条记录`, 'ok'); ts.selected.clear(); loadSims();
        } catch (ex) { toast(ex.message, 'err'); }
      });
    };
    $('#batch-clear').onclick = () => { ts.selected.clear(); loadSims(); };
  }
  function simForm(row) {
    openForm(row ? `编辑手机卡 ${row.phone}` : '新增手机卡', [{ title: '手机卡信息', fields: [
      { name: 'card_no', label: '编号', value: row?.card_no },
      { name: 'name', label: '姓名', value: row?.name, list: 'name', values: optList('负责人') },
      { name: 'phone', label: '手机号码', value: row?.phone, required: true },
      { name: 'card_type', label: '主副卡', value: row?.card_type, list: 'card_type', values: optList('主副卡') },
      { name: 'usage_status', label: '使用情况', value: row?.usage_status, list: 'usage', values: optList('使用状态') },
      { name: 'douyin_status', label: '抖音状态', value: row?.douyin_status, list: 'douyin', values: optList('抖音状态') },
      { name: 'bound_apps', label: '绑定APP', value: row?.bound_apps, list: 'apps', values: optList('绑定APP') },
      { name: 'carrier', label: '运营商', value: row?.carrier, list: 'carrier', values: optList('运营商') },
      { name: 'remark', label: '备注', value: row?.remark, textarea: true },
    ]}], async (d) => {
      if (row) await api('sims/' + row.id, { method: 'PUT', body: JSON.stringify(d) });
      else await api('sims', { method: 'POST', body: JSON.stringify(d) });
      toast(row ? '手机卡已更新' : '手机卡已新增', 'ok'); loadSims();
    });
  }
}

/* ---------------- wechats ---------------- */
function renderWechats(root) {
  const ts = tstate('wechats');
  const editable = can('wechats', 'edit');
  const dis = editable ? '' : ' disabled';
  root.innerHTML = `<div class="card">
    <div class="toolbar">
      <input class="search" data-search placeholder="搜索运营人 / 微信名称 / 微信号 / 实名…">
      ${selectHtml('operator', '运营人', optList('运营人'), ts.filters.operator)}
      <div class="spacer"></div>
      ${editable ? '<button class="btn btn-primary btn-sm" id="add-wx">+ 新增微信号</button>' : '<span class="role-tag readonly">只读视图</span>'}
    </div>
    <div class="table-scroll" id="table-area"></div>
    <div id="pager" class="pager"></div>
  </div>`;
  bindToolbar(root, ts, loadWx, {});
  if (editable) $('#add-wx').onclick = () => wxForm(null);
  loadWx();

  async function loadWx() {
    const res = await api('wechats?' + buildQuery(ts, { operator: 'operator' }));
    const rows = res.rows;
    $('#table-area').innerHTML = `<table><thead><tr>
      <th>运营人</th><th>微信名称</th><th>微信号</th><th>密码</th><th>绑定号码</th><th>实名</th><th>操作</th>
      </tr></thead><tbody>
      ${rows.map(r => `<tr data-id="${r.id}">
        <td>${esc(r.operator || '—')}</td><td>${esc(r.nickname || '—')}</td><td><b>${esc(r.wechat_id || '—')}</b></td>
        <td><div class="pwd-cell"><span>${state.revealed.has(r.id) ? esc(r.password || '—') : '••••••'}</span>
          <button class="link-btn" data-eye="${r.id}">${state.revealed.has(r.id) ? '隐藏' : '显示'}</button></div></td>
        <td class="num">${esc(r.bind_phone || '—')}</td><td>${esc(r.real_name || '—')}</td>
        <td class="actions"><button class="link-btn" data-act="edit"${dis}>编辑</button><button class="link-btn danger" data-act="del"${dis}>删除</button></td>
      </tr>`).join('') || '<tr><td colspan="7" class="empty"><div class="empty-icon">◈</div>没有符合条件的微信号</td></tr>'}
      </tbody></table>`;
    renderPager(ts, res.total, loadWx);
    $$('#table-area [data-eye]').forEach(b => b.onclick = () => {
      const id = +b.dataset.eye;
      state.revealed.has(id) ? state.revealed.delete(id) : state.revealed.add(id);
      loadWx();
    });
    $$('#table-area tbody tr').forEach(tr => {
      const id = +tr.dataset.id, row = rows.find(x => x.id === id);
      tr.querySelector('[data-act="edit"]').onclick = () => wxForm(row);
      tr.querySelector('[data-act="del"]').onclick = () => confirmDelete(`确定删除微信号 ${row.wechat_id} 吗？`, async () => {
        await api('wechats/' + id, { method: 'DELETE' }); toast('已删除，可在回收站恢复', 'ok'); loadWx();
      });
    });
  }
  function wxForm(row) {
    openForm(row ? `编辑微信 ${row.wechat_id}` : '新增微信号', [{ title: '微信账号信息', fields: [
      { name: 'operator', label: '运营人', value: row?.operator, list: 'operator', values: optList('运营人') },
      { name: 'nickname', label: '微信名称', value: row?.nickname },
      { name: 'wechat_id', label: '微信号', value: row?.wechat_id, required: true },
      { name: 'password', label: '密码', value: row?.password },
      { name: 'bind_phone', label: '绑定号码', value: row?.bind_phone },
      { name: 'real_name', label: '实名', value: row?.real_name, list: 'realname', values: optList('负责人') },
    ]}], async (d) => {
      if (row) await api('wechats/' + row.id, { method: 'PUT', body: JSON.stringify(d) });
      else await api('wechats', { method: 'POST', body: JSON.stringify(d) });
      toast(row ? '微信号已更新' : '微信号已新增', 'ok'); loadWx();
    });
  }
}

/* ---------------- notes ---------------- */
function renderNotes(root) {
  const ts = tstate('notes');
  const editable = can('notes', 'edit');
  const dis = editable ? '' : ' disabled';
  root.innerHTML = `<div class="card">
    <div class="toolbar"><input class="search" data-search placeholder="搜索日期或备注内容…"><div class="spacer"></div>
      ${editable ? '<button class="btn btn-primary btn-sm" id="add-note">+ 新增备注</button>' : '<span class="role-tag readonly">只读视图</span>'}</div>
    <div class="table-scroll" id="table-area"></div><div id="pager" class="pager"></div>
  </div>`;
  bindToolbar(root, ts, loadNotes, {});
  if (editable) $('#add-note').onclick = () => noteForm(null);
  loadNotes();

  async function loadNotes() {
    const res = await api('notes?' + buildQuery(ts, {}));
    const rows = res.rows;
    $('#table-area').innerHTML = `<table><thead><tr><th style="width:120px">日期</th><th>备注内容</th><th>关联信息</th><th style="width:130px">操作</th></tr></thead><tbody>
      ${rows.map(r => {
        const extra = [r.name, r.phone, r.card_type, r.usage_status, r.douyin_status, r.bound_apps, r.remark, r.carrier].filter(Boolean);
        return `<tr data-id="${r.id}"><td class="num">${esc(r.note_date)}</td><td style="white-space:pre-wrap">${esc(r.content || '—')}</td>
          <td>${extra.length ? extra.map(x => `<span class="tag">${esc(x)}</span>`).join('') : '<span class="empty-cell">—</span>'}</td>
          <td class="actions"><button class="link-btn" data-act="edit"${dis}>编辑</button><button class="link-btn danger" data-act="del"${dis}>删除</button></td></tr>`;
      }).join('') || '<tr><td colspan="4" class="empty"><div class="empty-icon">✎</div>暂无备注</td></tr>'}
      </tbody></table>`;
    renderPager(ts, res.total, loadNotes);
    $$('#table-area tbody tr').forEach(tr => {
      const id = +tr.dataset.id, row = rows.find(x => x.id === id);
      tr.querySelector('[data-act="edit"]').onclick = () => noteForm(row);
      tr.querySelector('[data-act="del"]').onclick = () => confirmDelete('确定删除此条备注吗？', async () => {
        await api('notes/' + id, { method: 'DELETE' }); toast('已删除，可在回收站恢复', 'ok'); loadNotes();
      });
    });
  }
  function noteForm(row) {
    openForm(row ? '编辑备注' : '新增备注', [{ title: '备注信息', fields: [
      { name: 'note_date', label: '日期', value: row?.note_date || new Date().toISOString().slice(0, 10), type: 'date' },
      { name: 'content', label: '备注内容', value: row?.content, textarea: true, rows: 4, required: true },
      { name: 'name', label: '关联姓名（选填）', value: row?.name },
      { name: 'phone', label: '关联号码（选填）', value: row?.phone },
      { name: 'remark', label: '补充备注（选填）', value: row?.remark, textarea: true },
    ]}], async (d) => {
      if (row) await api('notes/' + row.id, { method: 'PUT', body: JSON.stringify(d) });
      else await api('notes', { method: 'POST', body: JSON.stringify(d) });
      toast('备注已保存', 'ok'); loadNotes();
    });
  }
}

/* ---------------- cancelled ---------------- */
function renderCancelled(root) {
  const ts = tstate('cancelled');
  const editable = can('cancelled', 'edit');
  const dis = editable ? '' : ' disabled';
  root.innerHTML = `<div class="card">
    <div class="toolbar"><input class="search" data-search placeholder="搜索注销号码 / 备注…">
      <div class="spacer"></div>${editable ? '<button class="btn btn-primary btn-sm" id="add-cancelled">+ 添加</button>' : '<span class="role-tag readonly">只读视图</span>'}</div>
    <div class="table-scroll" id="table-area"></div><div id="pager" class="pager"></div>
  </div>`;
  bindToolbar(root, ts, loadCancelled, {});
  if (editable) $('#add-cancelled').onclick = () => cancelledForm(null);
  loadCancelled();
  function cancelledForm(row) {
    openForm(row ? '编辑注销卡' : '新增注销卡', [{ title: '注销卡信息', fields: [
      { name: 'phone', label: '注销号码', value: row?.phone, required: true },
      { name: 'remark', label: '备注', value: row?.remark, textarea: true },
    ]}], async (d) => {
      if (row) await api('cancelled/' + row.id, { method: 'PUT', body: JSON.stringify(d) });
      else await api('cancelled', { method: 'POST', body: JSON.stringify(d) });
      toast(row ? '注销卡已更新' : '已添加', 'ok'); loadCancelled();
    });
  }
  async function loadCancelled() {
    const res = await api('cancelled?' + buildQuery(ts, {}));
    $('#table-area').innerHTML = `<table><thead><tr><th>注销号码</th><th>备注</th><th>登记时间</th><th>操作</th></tr></thead><tbody>
      ${res.rows.map(r => `<tr><td class="num"><b>${esc(r.phone)}</b></td><td style="white-space:pre-wrap">${esc(r.remark || '—')}</td><td class="num muted">${esc(r.created_at)}</td>
        <td class="actions"><button class="link-btn" data-edit="${r.id}"${dis}>编辑</button><button class="link-btn danger" data-del="${r.id}"${dis}>删除</button></td></tr>`).join('') || '<tr><td colspan="4" class="empty">暂无注销卡</td></tr>'}
      </tbody></table>`;
    renderPager(ts, res.total, loadCancelled);
    $$('#table-area [data-edit]').forEach(b => b.onclick = () => {
      cancelledForm(res.rows.find(x => x.id === +b.dataset.edit));
    });
    $$('#table-area [data-del]').forEach(b => b.onclick = () => confirmDelete('确定移除此注销号码吗？', async () => {
      await api('cancelled/' + b.dataset.del, { method: 'DELETE' }); toast('已删除，可在回收站恢复', 'ok'); loadCancelled();
    }));
  }
}

/* ---------------- reports: 客资上报 ---------------- */
function renderReports(root) {
  const editable = can('reports', 'edit');
  const dis = editable ? '' : ' disabled';
  let pending = [];
  root.innerHTML = `<div class="card" style="margin-bottom:16px">
    <div class="card-head"><h3>上传单据截图凭证</h3><small>支持多张图片 · JPG / PNG / WEBP / GIF · 单张 ≤ 8MB</small></div>
    <div class="card-body">
      ${editable ? `<div class="upload-box" id="report-drop">
        <input type="file" id="report-files" accept="image/*" multiple>
        <div class="upload-tip"><span class="tip-desktop">点击选择图片，或将截图拖到这里（可一次选择多张）</span><span class="tip-mobile">点击拍照或从相册选择图片（可多选）</span></div>
        <div class="thumb-list" id="report-preview"></div>
      </div>
      <div class="form-grid" style="margin-top:14px">${REPORT_FIELDS.map(([k, label, type]) =>
        type === 'textarea'
          ? `<label class="field field-wide"><span>${label}</span><textarea name="report_${k}" class="long-text" rows="3" placeholder="请输入${label}"></textarea></label>`
          : `<label class="field"><span>${label}</span><input type="text" name="report_${k}" placeholder="请输入${label}"></label>`).join('')}</div>
      <div style="display:flex;justify-content:flex-end;margin-top:18px"><button class="btn btn-primary" id="report-submit">上传并上报</button></div>`
        : '<span class="role-tag readonly">只读视图</span>'}
    </div>
  </div>
  <div class="card"><div class="card-head"><h3>上报记录</h3></div>
    <div class="table-scroll report-cards" id="report-table"></div>
  </div>`;
  if (!editable) { loadReports(); return; }

  function renderPreview() {
    $('#report-preview').innerHTML = pending.map((p, i) =>
      `<div class="thumb"><img src="${p.data}" alt="${esc(p.name)}"><button type="button" data-unpick="${i}" title="移除">×</button></div>`).join('');
    $$('#report-preview [data-unpick]').forEach(b => b.onclick = () => {
      pending.splice(+b.dataset.unpick, 1); renderPreview();
    });
  }
  function addFiles(files) {
    [...files].forEach(f => {
      if (!/^image\//.test(f.type)) return toast('只能选择图片文件：' + f.name, 'err');
      if (f.size > 8 * 1024 * 1024) return toast('单张图片不能超过 8MB：' + f.name, 'err');
      if (pending.length >= 20) return toast('单次最多上传 20 张图片', 'err');
      const reader = new FileReader();
      reader.onload = () => { pending.push({ name: f.name, data: String(reader.result) }); renderPreview(); };
      reader.readAsDataURL(f);
    });
  }
  $('#report-files').onchange = e => { addFiles(e.target.files); e.target.value = ''; };
  const drop = $('#report-drop');
  drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('dragover'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('dragover'));
  drop.addEventListener('drop', e => { e.preventDefault(); drop.classList.remove('dragover'); addFiles(e.dataTransfer.files); });
  $('#report-submit').onclick = async () => {
    if (!pending.length) return toast('请先选择要上传的图片', 'err');
    const btn = $('#report-submit');
    btn.disabled = true; btn.textContent = '上传中…';
    try {
      const up = await api('uploads', {
        method: 'POST',
        body: JSON.stringify({ images: pending.map(p => ({ name: p.name, data: p.data })) }),
      });
      const payload = { files: up.files.map(f => f.name) };
      $$('[name^="report_"]').forEach(el => { payload[el.name.slice(7)] = String(el.value || '').trim(); });
      await api('reports', { method: 'POST', body: JSON.stringify(payload) });
      pending = []; renderPreview();
      $$('[name^="report_"]').forEach(el => { el.value = ''; });
      toast('上报成功', 'ok'); loadReports();
    } catch (ex) { toast(ex.message, 'err'); }
    finally { btn.disabled = false; btn.textContent = '上传并上报'; }
  };
  loadReports();

  async function loadReports() {
    const res = await api('reports');
    $('#report-table').innerHTML = `<table><thead><tr><th style="width:260px">凭证图片</th><th>备注</th><th style="width:120px">分派给</th><th style="width:100px">审核状态</th><th style="width:150px">上报时间</th><th style="width:160px">操作</th></tr></thead><tbody>
      ${res.rows.map(r => `<tr data-id="${r.id}">
        <td data-label="凭证图片"><div class="report-imgs">${(r.files || []).map(f => `<img src="/api/uploads/${encodeURIComponent(f)}" data-zoom="/api/uploads/${encodeURIComponent(f)}" title="点击查看大图">`).join('') || '<span class="muted">无图片</span>'}</div></td>
        <td data-label="上报信息"><div class="remark-preview">${esc(reportSummary(r) || '—')}</div>${r.review_note ? `<div class="muted remark-preview" style="font-size:12px;margin-top:4px">审核意见：${esc(r.review_note)}</div>` : ''}</td>
        <td data-label="分派给">${r.assigned_to ? `<span class="tag">${esc(r.assigned_to)}</span>` : '<span class="muted">—</span>'}</td>
        <td data-label="审核状态">${reviewBadge(r.review_status)}</td>
        <td data-label="上报时间" class="num muted">${esc(r.created_at)}</td>
        <td data-label="操作" class="actions"><button class="link-btn" data-detail="${r.id}">详情</button><button class="link-btn" data-edit="${r.id}"${dis}>编辑</button><button class="link-btn danger" data-del="${r.id}"${dis}>删除</button></td>
      </tr>`).join('') || '<tr><td colspan="6" class="empty">暂无上报记录</td></tr>'}
      </tbody></table>`;
    $$('#report-table [data-zoom]').forEach(img => img.onclick = () => openImageZoom(img.dataset.zoom));
    $$('#report-table [data-detail]').forEach(b => b.onclick = () => {
      openReportDetail(res.rows.find(x => x.id === +b.dataset.detail));
    });
    $$('#report-table [data-edit]').forEach(b => b.onclick = () => {
      const r = res.rows.find(x => x.id === +b.dataset.edit);
      openForm('编辑上报信息', [{ title: '上报信息', fields: REPORT_FIELDS.map(([k, label]) => ({
        name: k, label, value: r[k], textarea: k === 'situation'
      })) }], async (d) => {
        await api('reports/' + r.id, { method: 'PUT', body: JSON.stringify(d) });
        toast('已更新', 'ok'); loadReports();
      });
    });
    $$('#report-table [data-del]').forEach(b => b.onclick = () => confirmDelete('确定删除这条上报记录及其凭证图片吗？', async () => {
      await api('reports/' + b.dataset.del, { method: 'DELETE' }); toast('已删除，可在回收站恢复', 'ok'); loadReports();
    }));
  }
}

/* ---------------- review: 客资列表（管理员审核） ---------------- */
function renderReview(root) {
  root.innerHTML = `<div class="card">
    <div class="toolbar">
      <select id="review-filter" style="width:auto" aria-label="审核状态">
        <option value="">全部状态</option><option value="pending">待审核</option>
        <option value="approved">已通过</option><option value="rejected">已驳回</option>
      </select>
      <div class="spacer"></div><button class="btn btn-outline btn-sm" id="review-refresh">刷新</button>
    </div>
    <div class="table-scroll" id="review-table"></div>
  </div>`;
  $('#review-filter').onchange = loadReview;
  $('#review-refresh').onclick = loadReview;
  loadReview();

  async function loadReview() {
    const status = $('#review-filter').value;
    const res = await api('review' + (status ? '?status=' + encodeURIComponent(status) : ''));
    $('#review-table').innerHTML = `<table><thead><tr>
      <th style="width:240px">凭证图片</th><th>上报信息 / 审核意见</th><th style="width:100px">上报人</th>
      <th style="width:120px">分派给</th><th style="width:150px">上报时间</th><th style="width:100px">审核状态</th><th style="width:260px">操作</th>
    </tr></thead><tbody>
      ${res.rows.map(r => `<tr data-id="${r.id}">
        <td><div class="report-imgs">${(r.files || []).map(f => `<img src="/api/uploads/${encodeURIComponent(f)}" data-zoom="/api/uploads/${encodeURIComponent(f)}" title="点击查看大图">`).join('') || '<span class="muted">无图片</span>'}</div></td>
        <td><div class="remark-preview">${esc(reportSummary(r) || '—')}</div>${r.review_note ? `<div class="muted remark-preview" style="font-size:12px;margin-top:4px">审核意见：${esc(r.review_note)}</div>` : ''}${r.reviewed_by ? `<div class="muted" style="font-size:11px;margin-top:3px">${esc(r.reviewed_by)} · ${esc(r.reviewed_at)}</div>` : ''}</td>
        <td>${esc(r.username)}</td>
        <td>${r.assigned_to ? `<span class="tag">${esc(r.assigned_to)}</span><div class="muted" style="font-size:11px;margin-top:3px">${esc(r.assigned_by || '')}</div>` : '<span class="muted">—</span>'}</td>
        <td class="num muted">${esc(r.created_at)}</td>
        <td>${reviewBadge(r.review_status)}</td>
        <td class="actions"><button class="link-btn" data-detail="${r.id}">详情</button><button class="link-btn" data-assign="${r.id}">分派</button><button class="link-btn" data-review="approved" data-id="${r.id}">通过</button><button class="link-btn danger" data-review="rejected" data-id="${r.id}">驳回</button></td>
      </tr>`).join('') || '<tr><td colspan="7" class="empty">暂无客资上报记录</td></tr>'}
      </tbody></table>`;
    $$('#review-table [data-zoom]').forEach(img => img.onclick = () => openImageZoom(img.dataset.zoom));
    $$('#review-table [data-detail]').forEach(b => b.onclick = () => {
      openReportDetail(res.rows.find(x => x.id === +b.dataset.detail));
    });
    $$('#review-table [data-assign]').forEach(b => b.onclick = () => {
      openAssign(res.rows.find(x => x.id === +b.dataset.assign));
    });
    $$('#review-table [data-review]').forEach(b => b.onclick = () => {
      openReview(res.rows.find(x => x.id === +b.dataset.id), b.dataset.review);
    });
  }

  function openAssign(row) {
    modal(`<div class="modal-head"><h3>分派上报 · ${esc(row.username)}</h3><button class="icon-btn" data-close>×</button></div>
      <form id="assign-form"><div class="modal-body">
        <div class="detail-grid" style="margin-bottom:16px">
          <div class="detail-item"><span>上报人</span><strong>${esc(row.username)}</strong></div>
          <div class="detail-item"><span>上报时间</span><strong>${esc(row.created_at)}</strong></div>
          <div class="detail-item"><span>当前分派</span><strong>${row.assigned_to ? esc(row.assigned_to) : '未分派'}</strong></div>
        </div>
        <label class="field"><span>分配给谁</span><textarea name="assigned_to" class="short-text" rows="1" placeholder="填写姓名或账号，留空表示取消分派">${esc(row.assigned_to || '')}</textarea></label>
        <div class="muted" style="font-size:12px;margin:-8px 0 0">分派结果会显示在「客资上报」记录中；已同步到「客资信息」的记录，对接人字段会一并更新，操作会记入日志。</div>
      </div><div class="modal-foot"><button type="button" class="btn btn-outline" data-close>取消</button><button type="submit" class="btn btn-primary">保存分派</button></div></form>`, 'narrow');
    $('#assign-form').onsubmit = (e) => {
      e.preventDefault();
      const assigned_to = String(new FormData(e.target).get('assigned_to') || '').trim();
      return withBusy($('#assign-form button[type=submit]'), '保存中…', async () => {
        try {
          await api('review/' + row.id + '/assign', { method: 'POST', body: JSON.stringify({ assigned_to }) });
          toast(assigned_to ? '已分派给 ' + assigned_to : '已取消分派', 'ok'); closeModal(); loadReview();
        } catch (ex) { toast(ex.message, 'err'); }
      });
    };
  }

  function openReview(row, status) {
    const approve = status === 'approved';
    modal(`<div class="modal-head"><h3>${approve ? '审核通过' : '审核驳回'} · ${esc(row.username)} 的上报</h3><button class="icon-btn" data-close>×</button></div>
      <form id="review-form"><div class="modal-body">
        <div class="form-section"><h4>上报信息</h4>
          <div class="detail-grid">
            <div class="detail-item"><span>上报人</span><strong>${esc(row.username)}</strong></div>
            <div class="detail-item"><span>上报时间</span><strong>${esc(row.created_at)}</strong></div>
          </div>
          <div class="detail-item" style="margin-top:12px"><span>上报信息</span><div style="white-space:pre-wrap;max-height:220px;overflow:auto;line-height:1.7">${esc(reportSummary(row) || '—')}</div></div>
          <div class="report-imgs" style="margin-top:12px">${(row.files || []).map(f => `<img src="/api/uploads/${encodeURIComponent(f)}" data-zoom="/api/uploads/${encodeURIComponent(f)}" title="点击查看大图">`).join('')}</div>
          <div class="muted" style="font-size:12px;margin-top:8px">当前状态：${reviewBadge(row.review_status)}</div>
        </div>
        <div id="lead-extract"></div>
        <label class="field" style="margin:0"><span>审核意见（选填）</span><textarea name="note" class="long-text" rows="3" placeholder="填写审核意见…">${esc(row.review_note || '')}</textarea></label>
      </div><div class="modal-foot"><button type="button" class="btn btn-outline" data-close>取消</button>
        <button type="submit" class="btn ${approve ? 'btn-primary' : 'btn-danger'}">确认${approve ? '通过' : '驳回'}</button></div></form>`, 'wide');
    $$('#review-form [data-zoom]').forEach(img => img.onclick = () => openImageZoom(img.dataset.zoom));
    if (approve) {
      api('review/' + row.id + '/parse', { silent: true }).then(res => {
        const box = $('#lead-extract');
        if (!box) return;
        const f = Object.assign({}, res.fields || {}, res.linked || {});
        const dup = res.dup_count ? `<div class="login-error show" style="margin:0 0 12px">库中已有 ${res.dup_count} 条相同联系方式/UID 的客资，请核对是否重复录入</div>` : '';
        const unparsed = (res.fields?._unparsed || []).length
          ? `<div class="muted" style="font-size:12px;margin-top:10px">未识别文本：${esc(res.fields._unparsed.join(' / ').slice(0, 200))}（可手动补到下方字段）</div>` : '';
        box.innerHTML = `<div class="form-section"><h4>提取客资信息 · 核对后入库</h4><div class="muted" style="font-size:12px;margin:0 0 10px">客资日期自动取上报时间（${esc((row.created_at || '').slice(0, 10))}），截流人自动取上传人，对接人取分派人员，无需填写</div>${dup}
          <div class="form-grid">${REPORT_FIELDS.map(([k, label, type]) =>
            type === 'textarea'
              ? `<label class="field field-wide"><span>${label}</span><textarea name="lead_${k}" class="long-text" rows="3">${esc(f[k] || '')}</textarea></label>`
              : `<label class="field"><span>${label}</span><input type="text" name="lead_${k}" value="${esc(f[k] || '')}"></label>`).join('')}</div>${unparsed}</div>`;
      }).catch(() => {});
    }
    $('#review-form').onsubmit = (e) => {
      e.preventDefault();
      const note = String(new FormData(e.target).get('note') || '');
      const lead = {};
      if (approve) $$('#review-form [name^="lead_"]').forEach(el => { lead[el.name.slice(5)] = String(el.value || '').trim(); });
      return withBusy($('#review-form button[type=submit]'), '提交中…', async () => {
        try {
          await api('review/' + row.id, { method: 'POST', body: JSON.stringify({ status, note, ...(approve ? { lead } : {}) }) });
          toast(approve ? '审核通过，客资信息已同步' : '审核已驳回', 'ok'); closeModal(); loadReview();
        } catch (ex) { toast(ex.message, 'err'); }
      });
    };
  }
}

/* ---------------- leads: 客资信息（管理者台账） ---------------- */
function renderLeads(root) {
  const ts = tstate('leads');
  root.innerHTML = `<div class="card">
    <div class="toolbar">
      <input class="search" data-search placeholder="搜索联系方式 / uid / 客户情况 / 截流人 / 对接人…">
      ${selectHtml('month', '月份', [], ts.filters.month)}
      ${selectHtml('source', '客户来源', [], ts.filters.source)}
      ${selectHtml('interceptor', '截流人', [], ts.filters.interceptor)}
      ${selectHtml('dock_person', '对接人', [], ts.filters.dock_person)}
      <div class="spacer"></div><button class="btn btn-primary btn-sm" id="add-lead">+ 新增客资</button>
    </div>
    <div class="table-scroll" id="lead-table"></div><div id="pager" class="pager"></div>
  </div>`;
  const filterMap = { month: 'month', source: 'source', interceptor: 'interceptor',
                      dock_person: 'dock_person' };
  bindToolbar(root, ts, loadLeads, filterMap);
  $('#add-lead').onclick = () => leadForm(null);
  initFilters();
  loadLeads();

  async function initFilters() {
    const d = await api('leads?size=1').catch(() => null);
    if (!d) return;
    const fill = (key, list) => {
      const sel = root.querySelector(`[data-filter="${key}"]`);
      if (!sel) return;
      const cur = ts.filters[key] || '';
      sel.innerHTML = `<option value="">全部${key === 'month' ? '月份' : ''}</option>` +
        list.map(v => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(v)}</option>`).join('');
    };
    fill('month', d.months || []);
    fill('source', d.options?.source || []);
    fill('interceptor', d.options?.interceptor || []);
    fill('dock_person', d.options?.dock_person || []);
  }

  async function loadLeads() {
    const res = await api('leads?' + buildQuery(ts, filterMap));
    $('#lead-table').innerHTML = `<table><thead><tr>
      <th style="width:100px">日期</th><th style="width:140px">联系方式</th><th style="width:80px">来源</th>
      <th style="width:110px">uid</th><th style="width:80px">截流人</th><th style="width:55px">性别</th>
      <th style="width:80px">地区</th><th>客户情况</th><th style="width:80px">对接人</th>
      <th style="width:150px">备注</th><th style="width:140px">操作</th>
    </tr></thead><tbody>
      ${res.rows.map(r => `<tr data-id="${r.id}">
        <td class="num muted">${esc(r.lead_date || '—')}</td>
        <td class="num"><b>${esc(r.contact || '—')}</b></td>
        <td>${esc(r.source || '—')}</td>
        <td class="num">${esc(r.uid || '—')}</td>
        <td>${esc(r.interceptor || '—')}</td>
        <td>${esc(r.gender || '—')}</td>
        <td>${esc(r.ip_region || '—')}</td>
        <td><div class="remark-preview" title="${esc(r.situation || '')}">${esc(r.situation || '—')}</div></td>
        <td>${esc(r.dock_person || '—')}</td>
        <td><div class="remark-preview" title="${esc(r.remark || '')}">${esc(r.remark || '—')}</div></td>
        <td class="actions"><button class="link-btn" data-detail="${r.id}">详情</button><button class="link-btn" data-edit="${r.id}">编辑</button><button class="link-btn danger" data-del="${r.id}">删除</button></td>
      </tr>`).join('') || '<tr><td colspan="11" class="empty">暂无客资信息</td></tr>'}
      </tbody></table>`;
    renderPager(ts, res.total, loadLeads);
    $$('#lead-table [data-detail]').forEach(b => b.onclick = () => leadDetailModal(res.rows.find(x => x.id === +b.dataset.detail)));
    $$('#lead-table [data-edit]').forEach(b => b.onclick = () => leadForm(res.rows.find(x => x.id === +b.dataset.edit)));
    $$('#lead-table [data-del]').forEach(b => b.onclick = () => confirmDelete('确定删除这条客资信息吗？', async () => {
      await api('leads/' + b.dataset.del, { method: 'DELETE' }); toast('已删除，可在回收站恢复', 'ok'); loadLeads();
    }));
  }

  function leadForm(row) {
    openForm(row ? '编辑客资' : '新增客资', [{ title: '客资信息', fields: [
      { name: 'lead_date', label: '日期', value: row?.lead_date, type: 'date' },
      { name: 'contact', label: '联系方式', value: row?.contact },
      { name: 'source', label: '客户来源', value: row?.source },
      { name: 'uid', label: 'uid', value: row?.uid },
      { name: 'interceptor', label: '截流人', value: row?.interceptor },
      { name: 'gender', label: '性别', value: row?.gender },
      { name: 'ip_region', label: 'ip（地区）', value: row?.ip_region },
      { name: 'dock_person', label: '对接人', value: row?.dock_person },
      { name: 'situation', label: '客户情况', value: row?.situation, textarea: true, rows: 4 },
      { name: 'remark', label: '备注', value: row?.remark, textarea: true },
    ]}], async (d) => {
      if (row) await api('leads/' + row.id, { method: 'PUT', body: JSON.stringify(d) });
      else await api('leads', { method: 'POST', body: JSON.stringify(d) });
      toast(row ? '客资已更新' : '客资已添加', 'ok'); loadLeads(); initFilters();
    });
  }
}

/* ---------------- lookup: 客资查询（运营独立查询） ---------------- */
function renderLookup(root) {
  const cards = [
    ['uid', '按 uid 查询', '输入平台 uid 精确查询'],
    ['contact', '按联系方式查询', '输入手机号 / 微信 / QQ 等精确查询'],
  ];
  root.innerHTML = `<div class="lookup-grid">${cards.map(([field, title, sub]) => `
    <div class="card"><div class="card-head"><h3>${title}</h3><small>${sub}</small></div>
      <div class="card-body">
        <div style="display:flex;gap:8px">
          <input id="lookup-${field}" placeholder="${field === 'uid' ? '请输入 uid…' : '请输入联系方式…'}" style="flex:1">
          <button class="btn btn-primary" id="lookup-btn-${field}">查询</button>
        </div>
        <div id="lookup-result-${field}" style="margin-top:14px"><span class="muted">输入后点「查询」，结果独立显示在本区域</span></div>
      </div></div>`).join('')}</div>`;
  cards.forEach(([field]) => bind(field));

  function bind(field) {
    const inp = $(`#lookup-${field}`), out = $(`#lookup-result-${field}`), btn = $(`#lookup-btn-${field}`);
    const label = field === 'uid' ? 'uid' : '联系方式';
    const run = async () => {
      const kw = inp.value.trim();
      if (!kw) return toast('请输入要查询的' + label, 'err');
      btn.disabled = true; btn.textContent = '查询中…';
      try {
        const res = await api('lookup?' + field + '=' + encodeURIComponent(kw));
        out.innerHTML = res.exists
          ? `<div class="lookup-status ok">存在重复 · 共 ${res.count} 条</div>`
          : `<div class="lookup-status none">无重复 · 库中不存在该${label}</div>`;
      } catch (ex) { toast(ex.message, 'err'); }
      finally { btn.disabled = false; btn.textContent = '查询'; }
    };
    btn.onclick = run;
    inp.addEventListener('keydown', e => { if (e.key === 'Enter') run(); });
  }
}

/* ---------------- employees (company department tree + staff files) ---------------- */
function renderEmployees(root) {
  const editable = can('employees', 'edit');
  if (!state.empUi) state.empUi = { q: '', dept_id: '', page: 1 };
  const ui = state.empUi;
  const roleOptions = () => state.options?.['角色身份'] || ['组长', '组员'];
  let nodes = [];

  function treeOptions(list, selected, allLabel, name = '') {
    const byId = Object.fromEntries(list.map(o => [o.id, o]));
    const depth = o => { let d = 0, cur = o; while (cur && cur.parent_id && byId[cur.parent_id] && d < 20) { d++; cur = byId[cur.parent_id]; } return d; };
    return `${name ? `<select name="${name}">` : ''}<option value="">${allLabel}</option>` + list.map(o =>
      `<option value="${o.id}" ${String(selected) === String(o.id) ? 'selected' : ''}>${'　'.repeat(depth(o))}${esc(o.name)}</option>`).join('') + (name ? '</select>' : '');
  }

  function pathOf(id) {
    const byId = Object.fromEntries(nodes.map(n => [n.id, n]));
    const chain = [];
    let cur = id, guard = 0;
    while (cur && byId[cur] && guard++ < 30) { chain.unshift(byId[cur].name); cur = byId[cur].parent_id; }
    return chain.join(' / ');
  }

  function deptTreeRows(pid, depth) {
    return nodes.filter(n => (n.parent_id == null ? null : n.parent_id) === pid)
      .sort((a, b) => a.sort_order - b.sort_order || a.id - b.id)
      .map(n => {
        const active = String(ui.dept_id) === String(n.id);
        return `<div class="org-node ${active ? 'active' : ''}" data-dept="${n.id}" style="padding-left:${10 + depth * 16}px">
          <span class="org-icon">${depth === 0 ? '▦' : '└'}</span>
          <span class="org-name" title="${esc(n.name)}">${esc(n.name)}</span>
          ${n.status === '停用' ? '<span class="badge badge-static b-muted">停用</span>' : ''}
          <span class="org-count">${n.employee_count} 人</span>
          <span class="org-ops">
            ${editable ? `${n.level !== '小组' ? `<button class="link-btn" data-add-child="${n.id}" title="新增下级部门">+ 下级</button>` : ''}<button class="link-btn" data-edit-dept="${n.id}" title="编辑部门">✎</button><button class="link-btn danger" data-del-dept="${n.id}" title="删除部门">×</button>` : ''}
          </span>
        </div>` + deptTreeRows(n.id, depth + 1);
      }).join('');
  }

  async function load() {
    root.innerHTML = '<div class="org-layout"><div class="card"><div class="empty">加载中…</div></div><div class="card"><div class="empty">加载中…</div></div></div>';
    const params = new URLSearchParams({ page: ui.page, page_size: 20 });
    if (ui.q) params.set('q', ui.q);
    if (ui.dept_id) params.set('dept_id', ui.dept_id);
    try {
      const [dRes, res] = await Promise.all([api('departments'), api('employees?' + params)]);
      nodes = dRes.nodes || [];
      if (ui.dept_id && !nodes.some(n => String(n.id) === String(ui.dept_id))) ui.dept_id = '';
      paint(res);
    } catch (e) { toast(e.message, 'err'); }
  }

  function paint(res) {
    const rows = res.rows || [], orgs = res.orgs || [];
    const departments = nodes.length ? nodes : (res.departments || []);
    const byId = Object.fromEntries(departments.map(n => [n.id, n]));
    const sel = ui.dept_id ? byId[+ui.dept_id] : null;
    const allCount = departments.reduce((s, n) => s + (n.employee_count || 0), 0);
    const pages = Math.max(1, Math.ceil((res.total || 0) / (res.page_size || 20)));
    const trs = rows.map(r => `<tr>
      <td><b>${esc(r.name)}</b></td>
      <td>${r.dept_name ? esc(r.dept_name) : '<span class="muted">—</span>'}</td>
      <td>${r.role_in_dept ? `<span class="tag">${esc(r.role_in_dept)}</span>` : '<span class="muted">—</span>'}</td>
      <td>${r.org_name ? esc(r.org_name) : '<span class="muted">—</span>'}</td>
      <td>${r.phone ? esc(r.phone) : '<span class="muted">—</span>'}</td>
      <td><span class="badge badge-static ${r.status === '在职' ? 'b-normal' : 'b-muted'}">${esc(r.status || '在职')}</span></td>
      <td>${r.admin_username ? `<span class="tag">${esc(r.admin_username)}</span>` : '<span class="muted">未开账号</span>'}</td>
      <td><div class="remark-preview" title="${esc(r.remark || '')}">${esc(r.remark || '—')}</div></td>
      <td class="actions">
        <button class="link-btn" data-detail="${r.id}">详情</button>
        ${editable ? `<button class="link-btn" data-edit="${r.id}">编辑</button><button class="link-btn danger" data-del="${r.id}">删除</button>` : ''}
      </td>
    </tr>`).join('');
    root.innerHTML = `<div class="org-layout">
      <div class="card">
        <div class="card-head"><div><h3>公司部门树</h3><small>点部门筛选人员（含下级）</small></div>
          ${editable ? '<button class="btn btn-primary btn-sm" id="dept-add">+ 新增部门</button>' : ''}</div>
        <div class="org-tree">
          <div class="org-node ${sel ? '' : 'active'}" data-dept="">
            <span class="org-icon">▤</span><span class="org-name">全部人员</span><span class="org-count">${allCount} 人</span>
          </div>
          ${deptTreeRows(null, 0) || '<div class="empty">暂无部门</div>'}
        </div>
        <div class="card-body muted" style="font-size:12px;border-top:1px solid var(--border)">
          部门树支持「公司 / 事业部 / 部门 / 小组」多级，小组为最末级、不能再新增下级；按部门筛选人员时会自动包含其所有下级部门。后台权限组织仍在「账号管理」中维护。
        </div>
      </div>
      <div class="card">
        <div class="card-head"><div><h3>${sel ? esc(sel.name) + ' · 人员' : '全部人员'}</h3><small>${sel ? esc(pathOf(sel.id)) + ' · 含下级部门' : '公司全部部门人员档案'}</small></div>
          ${editable ? '<button class="btn btn-primary btn-sm" id="emp-add">+ 新增人员</button>' : ''}</div>
        <div class="toolbar">
          <input class="search" id="emp-q" placeholder="搜索姓名 / 手机号…" value="${esc(ui.q)}">
          <div class="spacer"></div>
          <span class="muted" style="font-size:12px">共 ${res.total || 0} 人</span>
        </div>
        <div class="table-scroll"><table><thead><tr>
          <th>姓名</th><th>所属部门</th><th>角色身份</th><th>权限组织</th><th>联系方式</th>
          <th>状态</th><th>后台账号</th><th>备注</th><th>操作</th>
        </tr></thead><tbody>${trs || '<tr><td colspan="9" class="empty">暂无人员数据</td></tr>'}</tbody></table></div>
        <div class="card-body" style="display:flex;align-items:center;gap:10px;border-top:1px solid var(--border)">
          <button class="btn btn-outline btn-sm" id="emp-prev" ${ui.page <= 1 ? 'disabled' : ''}>上一页</button>
          <span class="muted" style="font-size:12px">第 ${ui.page} / ${pages} 页</span>
          <button class="btn btn-outline btn-sm" id="emp-next" ${ui.page >= pages ? 'disabled' : ''}>下一页</button>
          <div class="spacer"></div>
          <span class="muted" style="font-size:12px">角色身份仅用于人员档案与大屏统计，不决定后台权限；可在「账号管理」中关联登录账号。</span>
        </div>
      </div>
    </div>`;

    $$('[data-dept]', root).forEach(el => el.onclick = e => {
      if (e.target.closest('[data-add-child],[data-edit-dept],[data-del-dept]')) return;
      ui.dept_id = el.dataset.dept || '';
      ui.page = 1; load();
    });
    if (editable) {
      $('#dept-add').onclick = () => openDeptForm(null, null);
      $$('[data-add-child]', root).forEach(b => b.onclick = () => openDeptForm(null, +b.dataset.addChild));
      $$('[data-edit-dept]', root).forEach(b => b.onclick = () => openDeptForm(byId[+b.dataset.editDept], null));
      $$('[data-del-dept]', root).forEach(b => b.onclick = () => {
        const n = byId[+b.dataset.delDept];
        confirmDelete(`确定删除部门「${n.name}」吗？`, async () => {
          await api('departments/' + n.id, { method: 'DELETE' });
          toast('部门已删除', 'ok'); ui.dept_id = ''; ui.page = 1; load();
        });
      });
    }
    const applyFilter = () => { ui.page = 1; ui.q = $('#emp-q').value.trim(); load(); };
    let timer;
    $('#emp-q').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(applyFilter, 300); });
    $('#emp-prev').onclick = () => { if (ui.page > 1) { ui.page--; load(); } };
    $('#emp-next').onclick = () => { if (ui.page < pages) { ui.page++; load(); } };
    if (editable) $('#emp-add').onclick = () => openForm(null, orgs, departments, sel ? sel.id : null);
    $$('[data-detail]', root).forEach(b => b.onclick = () => detail(rows.find(r => String(r.id) === b.dataset.detail), orgs, departments));
    $$('[data-edit]', root).forEach(b => b.onclick = () => openForm(rows.find(r => String(r.id) === b.dataset.edit), orgs, departments));
    $$('[data-del]', root).forEach(b => b.onclick = () => {
      const r = rows.find(x => String(x.id) === b.dataset.del);
      confirmDelete(`确定删除人员「${r.name}」吗？`, async () => {
        await api('employees/' + r.id, { method: 'DELETE' });
        toast('人员已删除', 'ok'); load();
      });
    });
  }

  function openDeptForm(n, defaultParent) {
    const DEPT_LEVELS = ['公司', '事业部', '部门', '小组'];
    const byId = Object.fromEntries(nodes.map(d => [d.id, d]));
    const depth = d => { let k = 0, cur = d; while (cur && cur.parent_id && byId[cur.parent_id] && k < 20) { k++; cur = byId[cur.parent_id]; } return k; };
    const excluded = new Set();
    if (n) {
      const stack = [n.id];
      while (stack.length) {
        const id = stack.pop();
        excluded.add(id);
        nodes.forEach(d => { if (d.parent_id === id) stack.push(d.id); });
      }
    }
    const parentOpts = `<option value="">顶层（无上级）</option>` + nodes.filter(d => d.level !== '小组' && !excluded.has(d.id)).map(d =>
      `<option value="${d.id}" ${(n ? n.parent_id : defaultParent) === d.id ? 'selected' : ''}>${'　'.repeat(depth(d))}${esc(d.name)}</option>`).join('');
    const levelOptsFor = (pid) => {
      const p = pid ? byId[+pid] : null;
      const list = p ? DEPT_LEVELS.slice(DEPT_LEVELS.indexOf(p.level) + 1) : DEPT_LEVELS.slice(0, 1);
      return list.map(v => `<option value="${v}">${v}</option>`).join('');
    };
    const initParent = n ? (n.parent_id || '') : (defaultParent || '');
    modal(`<div class="modal-head"><h3>${n ? '编辑部门：' + esc(n.name) : '新增部门'}</h3><button class="icon-btn" data-close>×</button></div>
      <form id="dept-form"><div class="modal-body"><div class="form-grid">
        <label class="field"><span>部门名称 *</span><textarea name="name" class="short-text" rows="1" required>${esc(n?.name || '')}</textarea></label>
        <label class="field"><span>部门编码</span><textarea name="code" class="short-text" rows="1" placeholder="唯一，可留空">${esc(n?.code || '')}</textarea></label>
        <label class="field"><span>上级部门</span><select name="parent_id">${parentOpts}</select></label>
        <label class="field"><span>层级</span><select name="level">${levelOptsFor(initParent)}</select></label>
        <label class="field"><span>状态</span><select name="status">
          ${['启用', '停用'].map(v => `<option value="${v}" ${(n?.status || '启用') === v ? 'selected' : ''}>${v}</option>`).join('')}
        </select></label>
        <label class="field"><span>排序号</span><input type="number" name="sort_order" value="${n?.sort_order ?? 0}"></label>
      </div></div><div class="modal-foot"><button type="button" class="btn btn-outline" data-close>取消</button><button type="submit" class="btn btn-primary">保存</button></div></form>`, 'narrow');
    const parentSel = $('#dept-form [name=parent_id]'), levelSel = $('#dept-form [name=level]');
    const syncLevels = () => {
      const prev = levelSel.value;
      levelSel.innerHTML = levelOptsFor(parentSel.value);
      levelSel.value = [...levelSel.options].some(o => o.value === prev) ? prev : (levelSel.options[0]?.value || '小组');
    };
    parentSel.onchange = syncLevels;
    syncLevels();
    if (n) levelSel.value = n.level;
    $$('#dept-form textarea').forEach(ta => ta.addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); $('#dept-form').requestSubmit(); }
    }));
    $('#dept-form').onsubmit = (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const pid = fd.get('parent_id') ? +fd.get('parent_id') : null;
      const level = fd.get('level');
      const p = pid ? byId[pid] : null;
      if (p && p.level === '小组') return toast('小组为最末级，不能再新增下级', 'err');
      if (p && DEPT_LEVELS.indexOf(level) <= DEPT_LEVELS.indexOf(p.level)) return toast('下级层级必须低于上级部门', 'err');
      if (!p && level !== '公司') return toast('顶层部门层级只能为公司', 'err');
      const body = {
        name: fd.get('name'), code: fd.get('code'), level, status: fd.get('status'),
        sort_order: +fd.get('sort_order') || 0, parent_id: pid,
      };
      return withBusy($('#dept-form button[type=submit]'), '保存中…', async () => {
        try {
          if (n) await api('departments/' + n.id, { method: 'PUT', body: JSON.stringify(body) });
          else await api('departments', { method: 'POST', body: JSON.stringify(body) });
          toast('部门已保存', 'ok'); closeModal(); load();
        } catch (ex) { toast(ex.message, 'err'); }
      });
    };
  }

  function detail(r, orgs, departments) {
    if (!r) return;
    const org = (orgs || []).find(o => o.id === r.org_id);
    const dept = (departments || []).find(d => d.id === r.dept_id);
    const items = [
      ['姓名', r.name], ['工号', r.employee_no], ['所属部门', dept ? dept.name : ''], ['角色身份', r.role_in_dept], ['权限组织', org ? org.name : ''],
      ['岗位', r.position], ['联系方式', r.phone], ['状态', r.status],
      ['入职日期', r.hire_date], ['离职日期', r.leave_date], ['关联后台账号', r.admin_username || '未开账号'],
    ];
    modal(`<div class="modal-head"><h3>人员详情：${esc(r.name)}</h3><button class="icon-btn" data-close>×</button></div>
      <div class="modal-body">
        ${items.map(([k, v]) => `<div class="detail-item"><span>${k}</span><div>${v ? esc(v) : '<span class="muted">—</span>'}</div></div>`).join('')}
        <div class="detail-item" style="display:block"><span>备注</span><div style="white-space:pre-wrap;word-break:break-word;margin-top:6px">${esc(r.remark || '—')}</div></div>
      </div>
      <div class="modal-foot"><button class="btn btn-outline" data-close>关闭</button></div>`, 'narrow');
  }

  function openForm(r, orgs, departments, defaultDeptId) {
    const orgOpts = `<option value="">未分配权限组织</option>` + (orgs || []).map(o =>
      `<option value="${o.id}" ${r && r.org_id === o.id ? 'selected' : ''}>${esc(o.name)}</option>`).join('');
    const deptVal = r ? (r.dept_id ?? '') : (defaultDeptId ?? '');
    modal(`<div class="modal-head"><h3>${r ? '编辑人员：' + esc(r.name) : '新增人员'}</h3><button class="icon-btn" data-close>×</button></div>
      <form id="emp-form"><div class="modal-body"><div class="form-grid">
        <label class="field"><span>姓名 *</span><textarea name="name" class="short-text" rows="1" required>${esc(r?.name || '')}</textarea></label>
        <label class="field"><span>工号</span><textarea name="employee_no" class="short-text" rows="1" placeholder="唯一工号，可留空">${esc(r?.employee_no || '')}</textarea></label>
        <label class="field"><span>所属部门</span>${treeOptions(departments || [], deptVal, '未分配部门', 'dept_id')}</label>
        <label class="field"><span>角色身份</span><select name="role_in_dept">
          <option value="">未设置</option>
          ${roleOptions().map(v => `<option value="${esc(v)}" ${r?.role_in_dept === v ? 'selected' : ''}>${esc(v)}</option>`).join('')}
        </select></label>
        <label class="field"><span>权限组织（后台授权用）</span><select name="org_id">${orgOpts}</select></label>
        <label class="field"><span>岗位</span><textarea name="position" class="short-text" rows="1">${esc(r?.position || '')}</textarea></label>
        <label class="field"><span>联系方式</span><textarea name="phone" class="short-text" rows="1">${esc(r?.phone || '')}</textarea></label>
        <label class="field"><span>状态</span><select name="status">
          ${['在职', '离职'].map(s => `<option value="${s}" ${(r?.status || '在职') === s ? 'selected' : ''}>${s}</option>`).join('')}
        </select></label>
        <label class="field"><span>入职日期</span><input type="date" name="hire_date" value="${esc(r?.hire_date || '')}"></label>
        <label class="field"><span>离职日期</span><input type="date" name="leave_date" value="${esc(r?.leave_date || '')}"></label>
        <label class="field field-wide"><span>备注</span><textarea name="remark" class="long-text" rows="3" placeholder="可调优、补充人员说明">${esc(r?.remark || '')}</textarea></label>
      </div></div><div class="modal-foot"><button type="button" class="btn btn-outline" data-close>取消</button><button type="submit" class="btn btn-primary">保存</button></div></form>`, 'narrow');
    $$('#emp-form textarea').forEach(ta => ta.addEventListener('keydown', e => {
      if (e.key !== 'Enter') return;
      if (ta.classList.contains('short-text') || e.ctrlKey || e.metaKey) { e.preventDefault(); $('#emp-form').requestSubmit(); }
    }));
    $('#emp-form').onsubmit = (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {};
      ['name', 'employee_no', 'role_in_dept', 'position', 'phone', 'status', 'hire_date', 'leave_date', 'remark'].forEach(k => body[k] = fd.get(k) || '');
      body.org_id = fd.get('org_id') ? +fd.get('org_id') : null;
      body.dept_id = fd.get('dept_id') ? +fd.get('dept_id') : null;
      return withBusy($('#emp-form button[type=submit]'), '保存中…', async () => {
        try {
          if (r) await api('employees/' + r.id, { method: 'PUT', body: JSON.stringify(body) });
          else await api('employees', { method: 'POST', body: JSON.stringify(body) });
          toast('人员已保存', 'ok'); closeModal(); load();
        } catch (ex) { toast(ex.message, 'err'); }
      });
    };
  }

  load();
}

/* ---------------- options ---------------- */
function renderOptions(root) {
  const editable = can('options', 'edit');
  const dis = editable ? '' : ' disabled';
  root.innerHTML = '<div class="opt-grid" id="opt-grid"><div class="card"><div class="empty">加载中…</div></div></div>';
  api('options').then(res => {
    state.options = res.options;
    const cats = Object.keys(res.options);
    $('#opt-grid').innerHTML = cats.map(cat => `<div class="card">
      <div class="card-head"><h3>${esc(cat)}</h3><small>${res.options[cat].length} 项</small></div>
      <div class="card-body">
        <div data-chips="${esc(cat)}">${res.options[cat].map(v => `<span class="tag" style="font-size:12px;padding:4px 9px">${esc(v)} <button class="link-btn danger" data-remove="${esc(v)}" title="删除"${dis}>×</button></span>`).join('') || '<span class="muted">暂无选项</span>'}</div>
        ${editable ? `<div style="display:flex;gap:6px;margin-top:12px"><input data-new="${esc(cat)}" placeholder="新增选项…"><button class="btn btn-primary btn-sm" data-add="${esc(cat)}">添加</button></div>` : ''}
      </div></div>`).join('');
    $$('[data-add]').forEach(b => b.onclick = () => {
      const cat = b.dataset.add, inp = $(`[data-new="${cat}"]`), val = inp.value.trim();
      if (!val) return toast('请输入选项值', 'err');
      return withBusy(b, '添加中…', async () => {
        try {
          await api('options', { method: 'POST', body: JSON.stringify({ category: cat, value: val }) });
          toast('已添加选项', 'ok'); renderOptions(root);
        } catch (ex) { toast(ex.message, 'err'); }
      });
    });
    $$('[data-remove]').forEach(a => a.onclick = () => {
      const cat = a.closest('[data-chips]').dataset.chips;
      confirmDelete(`确定从「${cat}」中移除「${a.dataset.remove}」吗？`, async () => {
        await api('options/' + encodeURIComponent(cat) + '/' + encodeURIComponent(a.dataset.remove), { method: 'DELETE' });
        toast('已移除', 'ok'); renderOptions(root);
      });
    });
  });
}

/* ---------------- logs ---------------- */
function renderLogs(root) {
  const ts = tstate('logs');
  root.innerHTML = `<div class="card"><div class="toolbar">
    <input class="search" data-search placeholder="搜索管理员 / 详情…">
    <select data-filter="action" style="width:auto"><option value="">全部操作</option>
      ${['登录', '新增', '编辑', '修改状态', '批量修改状态', '删除', '导出', '重置数据', '新增管理员', '编辑管理员', '删除管理员', '新增角色', '编辑角色', '删除角色', '修改密码'].map(v => `<option value="${v}" ${ts.filters.action === v ? 'selected' : ''}>${v}</option>`).join('')}</select>
    <div class="spacer"></div><button class="btn btn-outline btn-sm" id="refresh-logs">刷新</button>
  </div><div class="table-scroll" id="table-area"></div><div id="pager" class="pager"></div></div>`;
  bindToolbar(root, ts, loadLogs, {});
  $('#refresh-logs').onclick = loadLogs;
  loadLogs();
  async function loadLogs() {
    const p = new URLSearchParams({ limit: ts.size });
    if (ts.q) p.set('q', ts.q);
    const res = await api('logs?' + p.toString());
    let rows = res.rows;
    if (ts.filters.action) rows = rows.filter(r => r.action === ts.filters.action);
    $('#table-area').innerHTML = `<table class="log-table"><thead><tr><th style="width:150px">时间</th><th>管理员</th><th>操作</th><th>对象</th><th>ID</th><th>详情</th></tr></thead><tbody>
      ${rows.map(r => `<tr><td class="num muted">${esc(r.created_at)}</td><td>${esc(r.admin)}</td><td><span class="tag">${esc(r.action)}</span></td>
      <td>${esc(r.entity)}</td><td class="num muted">${esc(r.entity_id)}</td><td>${esc(r.detail)}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">暂无日志</td></tr>'}
      </tbody></table>`;
    $('#pager').innerHTML = `<span>显示最近 ${rows.length} 条记录（最多 200 条）</span>`;
  }
}

/* ---------------- organization tree & menu-tree authorization ---------------- */
const MENU_TREE = [
  { label: '大屏', icon: '▣', children: [
    { key: 'screen_signs', label: '网络签单', icon: '¥' },
    { key: 'screen_visits', label: '到访记录', icon: '☷' },
  ] },
  { label: '业务数据', icon: '▣', children: [
    { key: 'devices', label: '设备账号', icon: '▣' },
    { key: 'sims', label: '手机卡', icon: '▤' },
    { key: 'wechats', label: '微信号', icon: '◈' },
    { key: 'notes', label: '备注日志', icon: '✎' },
    { key: 'cancelled', label: '注销卡', icon: '⊘' },
  ] },
  { label: '运营', icon: '◰', children: [
    { key: 'reports', label: '客资上报', icon: '◰' },
    { key: 'review', label: '客资列表', icon: '✓' },
    { key: 'lookup', label: '客资查询', icon: '⌕' },
  ] },
  { label: '客资管理', icon: '☷', children: [
    { key: 'leads', label: '客资信息', icon: '☷' },
  ] },
  { label: '组织人员', icon: '♟', children: [
    { key: 'employees', label: '人员管理', icon: '☺' },
    { key: 'users', label: '账号管理', icon: '♟' },
  ] },
  { label: '系统', icon: '⚙', children: [
    { key: 'options', label: '选项字典', icon: '☷' },
    { key: 'logs', label: '操作日志', icon: '◷' },
  ] },
];
const MENU_KEYS = MENU_TREE.flatMap(g => g.children.map(c => c.key));

function renderUsers(root) {
  root.innerHTML = '<div class="card"><div class="empty">加载中…</div></div>';
  Promise.all([api('org'), api('admins'), api('roles'), api('employees?page_size=100').catch(() => ({ rows: [] }))]).then(([orgRes, adminRes, roleRes, empRes]) => {
    const nodes = orgRes.nodes || [];
    const rows = adminRes.rows || [];
    const roles = (roleRes.rows || []).filter(r => state.user.is_super || r.code !== 'super_admin');
    const employees = empRes.rows || [];
    const editable = can('users', 'edit');
    const dis = editable ? '' : ' disabled';
    if (!state.orgUi) state.orgUi = { selected: null };
    if (!state.orgUi.selected || !nodes.some(n => n.id === state.orgUi.selected)) {
      state.orgUi.selected = nodes.length ? nodes[0].id : null;
    }

    const nodeById = () => Object.fromEntries(nodes.map(n => [n.id, n]));
    const roleById = () => Object.fromEntries(roles.map(r => [r.id, r]));
    const childrenOf = pid => nodes.filter(n => (n.parent_id || null) === pid)
      .sort((a, b) => a.sort_order - b.sort_order || a.id - b.id);
    function orgPath(nid) {
      const byId = nodeById(), chain = [];
      let cur = nid, guard = 0;
      while (cur && guard++ < 60) {
        const n = byId[cur];
        if (!n) break;
        chain.unshift(n.name); cur = n.parent_id;
      }
      return chain.join(' / ') || '—';
    }
    function descendants(nid) {
      const out = new Set([nid]);
      let changed = true;
      while (changed) {
        changed = false;
        nodes.forEach(n => {
          if (n.parent_id && out.has(n.parent_id) && !out.has(n.id)) { out.add(n.id); changed = true; }
        });
      }
      return out;
    }
    function rolePerms(role) {
      if (!role || role.code === 'super_admin') return { all: true };
      try { return JSON.parse(role.permissions || '{}'); } catch (e) { return {}; }
    }
    function roleSummary(role) {
      const p = rolePerms(role);
      if (p.all) return '全部菜单与操作权限';
      const names = MENU_KEYS.filter(k => p[k] === 'edit' || p[k] === 'view')
        .map(k => PERM_NAMES[k] + (p[k] === 'edit' ? '(编辑)' : ''));
      return names.length ? names.join('、') : '无菜单权限';
    }
    function treeRows(pid, depth) {
      return childrenOf(pid).map(n => {
        const active = n.id === state.orgUi.selected;
        const isDept = n.dept_id != null;
        const canAddGroup = isDept && n.dept_level !== '小组';
        return `<div class="org-node ${active ? 'active' : ''}" data-org="${n.id}" style="padding-left:${10 + depth * 16}px">
          <span class="org-icon">${isDept ? '▦' : '└'}</span>
          <span class="org-name" title="${esc(isDept ? '部门（由人员管理部门树同步）' : (n.description || n.name))}">${esc(n.name)}</span>
          <span class="org-count">${n.admin_count}人</span>
          <span class="org-ops">
            ${isDept
              ? (editable && canAddGroup ? `<button class="link-btn" data-org-add="${n.id}" title="在该部门下新增权限组">+ 组</button>` : '')
              : (editable ? `<button class="link-btn" data-org-edit="${n.id}" title="编辑权限组"${dis}>✎</button><button class="link-btn danger" data-org-del="${n.id}" title="删除权限组"${dis}>×</button>` : '')}
          </span>
        </div>` + treeRows(n.id, depth + 1);
      }).join('');
    }

    function paint() {
      const sel = nodeById()[state.orgUi.selected];
      const members = rows.filter(a => a.org_id === sel?.id);
      const memberRows = members.map(a => {
        const summary = a.is_super ? '<span class="badge badge-static b-purple">全部权限</span>'
          : MENU_KEYS.filter(k => a.permissions?.[k] === 'edit')
            .map(k => `<span class="tag">${esc(PERM_NAMES[k])}</span>`).join('');
        return `<tr>
          <td><b>${esc(a.username)}</b> ${a.id === state.user.id ? '<span class="tag">当前</span>' : ''}</td>
          <td>${a.employee_name ? esc(a.employee_name) : '<span class="muted">—</span>'}</td>
          <td><span class="tag">${esc(a.role_name)}</span></td>
          <td>${summary || '<span class="muted">无编辑权限</span>'}</td>
          <td>${a.is_super ? '<span class="muted">超管固定</span>' : '<span class="tag">账号独立授权</span>'}</td>
          <td class="num muted">${ts(a.created_at)}</td>
          <td class="actions"><button class="link-btn" data-admin-auth="${a.id}"${dis}>授权</button><button class="link-btn" data-admin-edit="${a.id}"${dis}>编辑</button>${a.id === state.user.id ? '' : `<button class="link-btn danger" data-admin-del="${a.id}"${dis}>删除</button>`}</td>
        </tr>`;
      }).join('');
      root.innerHTML = `<div class="org-layout">
        <div class="card"><div class="card-head"><h3>权限组织树</h3><small>点部门后的「+ 组」新增权限组</small></div>
          <div class="org-tree">${treeRows(null, 0) || '<div class="empty">暂无部门节点</div>'}</div>
          <div class="card-body muted" style="font-size:12px;border-top:1px solid var(--border)">部门节点由「人员管理」的公司部门树自动同步，改名/增删部门请到人员管理；小组为最末级、不能再新增权限组；此处只用于归类账号，不再影响权限。</div>
        </div>
        <div class="card">${sel ? `<div class="card-head"><div><h3>${esc(sel.name)} · 账号</h3><small>${esc(orgPath(sel.id))}${sel.description ? ' · ' + esc(sel.description) : ''}</small></div>
            ${editable ? '<button class="btn btn-primary btn-sm" id="add-admin">+ 添加账号</button>' : ''}</div>
          <div class="table-scroll"><table><thead><tr>
            <th>登录账号</th><th>关联人员</th><th>角色</th><th>可编辑菜单</th><th>授权方式</th><th>创建时间</th><th>操作</th>
          </tr></thead><tbody>${memberRows || '<tr><td colspan="7" class="empty">该组织暂无账号</td></tr>'}</tbody></table></div>
          <div class="card-body muted" style="font-size:12px;border-top:1px solid var(--border)">点账号行「授权」直接设置该账号每个菜单的「全部 / 只读 / 屏蔽」，不再从组织或角色继承；角色仅用于新建账号时预填默认权限。</div>
        </div>` : '<div class="empty">请在左侧选择组织节点</div>'}</div>
      </div>`;
      bindEvents();
    }

    function reload() {
      Promise.all([api('org'), api('admins'), api('roles'), api('employees?page_size=100').catch(() => ({ rows: [] }))]).then(([o, a, r, e]) => {
        nodes.splice(0, nodes.length, ...(o.nodes || []));
        rows.splice(0, rows.length, ...(a.rows || []));
        roles.splice(0, roles.length, ...((r.rows || []).filter(x => state.user.is_super || x.code !== 'super_admin')));
        employees.splice(0, employees.length, ...(e.rows || []));
        if (!nodes.some(n => n.id === state.orgUi.selected)) state.orgUi.selected = nodes[0]?.id || null;
        paint();
      }).catch(e => toast(e.message, 'err'));
    }

    function orgSelectHtml(selected, allowEmpty, excludeId, fieldName = 'parent_id') {
      const excluded = excludeId ? descendants(excludeId) : new Set();
      const opts = nodes.filter(n => !excluded.has(n.id)).map(n =>
        `<option value="${n.id}" ${selected === n.id ? 'selected' : ''}>${esc(orgPath(n.id))}</option>`).join('');
      return `<select name="${fieldName}">${allowEmpty ? `<option value="" ${!selected ? 'selected' : ''}>顶层组织</option>` : ''}${opts}</select>`;
    }
    function deptSelectHtml(selected) {
      const opts = nodes.filter(n => n.dept_id != null && n.dept_level !== '小组').map(n =>
        `<option value="${n.id}" ${selected === n.id ? 'selected' : ''}>${esc(n.name)}</option>`).join('');
      return `<select name="parent_id">${opts}</select>`;
    }
    function openOrgForm(node, defaultParent) {
      modal(`<div class="modal-head"><h3>${node ? '编辑权限组：' + esc(node.name) : '新增权限组'}</h3><button class="icon-btn" data-close>×</button></div>
        <form id="org-form"><div class="modal-body">
          <label class="field"><span>权限组名称</span><textarea name="name" class="short-text" rows="1" required>${esc(node?.name || '')}</textarea></label>
          <label class="field"><span>所属部门</span>${deptSelectHtml(node ? node.parent_id : defaultParent)}</label>
          <label class="field"><span>说明</span><textarea name="description" class="long-text" rows="3" placeholder="该权限组负责的业务范围">${esc(node?.description || '')}</textarea></label>
        </div><div class="modal-foot"><button type="button" class="btn btn-outline" data-close>取消</button><button type="submit" class="btn btn-primary">保存</button></div></form>`, 'narrow');
      $$('#org-form textarea').forEach(ta => ta.addEventListener('keydown', e => {
        if (e.key !== 'Enter') return;
        if (ta.classList.contains('short-text') || e.ctrlKey || e.metaKey) { e.preventDefault(); $('#org-form').requestSubmit(); }
      }));
      $('#org-form').onsubmit = (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const body = { name: fd.get('name'), description: fd.get('description'), parent_id: fd.get('parent_id') ? +fd.get('parent_id') : null };
        return withBusy($('#org-form button[type=submit]'), '保存中…', async () => {
          try {
            if (node) await api('org/' + node.id, { method: 'PUT', body: JSON.stringify(body) });
            else {
              const r = await api('org', { method: 'POST', body: JSON.stringify(body) });
              state.orgUi.selected = r.id;
            }
            toast('组织已保存', 'ok'); closeModal(); reload();
          } catch (ex) { toast(ex.message, 'err'); }
        });
      };
    }

    function openMemberForm(admin) {
      const defaultRole = roles.find(r => r.code === 'operator') || roles.find(r => r.code !== 'super_admin') || roles[0];
      const roleOptions = roles.map(r => `<option value="${r.id}" ${admin ? (admin.role_id === r.id ? 'selected' : '') : (defaultRole && r.id === defaultRole.id ? 'selected' : '')}>${esc(r.name)}${r.code === 'super_admin' ? '（全部权限）' : ''}</option>`).join('');
      const curPw = admin && state.user.is_super
        ? `<div class="detail-item" style="margin-bottom:18px"><span>当前密码（仅超级管理员可见）</span><div style="font-family:ui-monospace,Menlo,monospace;font-size:13px;word-break:break-all">${admin.plain_password ? esc(admin.plain_password) : '<span class="muted">历史密码无明文记录，可在下方直接重置</span>'}</div></div>`
        : '';
      modal(`<div class="modal-head"><h3>${admin ? '编辑账号：' + esc(admin.username) : '添加账号'}</h3><button class="icon-btn" data-close>×</button></div>
        <form id="member-form"><div class="modal-body">
          ${admin ? '' : '<label class="field"><span>登录账号</span><textarea name="username" class="short-text" rows="1" required placeholder="至少 2 位"></textarea></label>'}
          ${curPw}
          <label class="field"><span>${admin ? '重置密码（至少 6 位，留空则不修改）' : '登录密码（至少 6 位）'}</span><input type="password" name="password" ${admin ? '' : 'required'}></label>
          <label class="field"><span>角色</span><select name="role_id">${roleOptions}</select></label>
          <label class="field"><span>所属组织</span>${orgSelectHtml(admin ? admin.org_id : state.orgUi.selected, false, null, 'org_id')}</label>
          <label class="field"><span>关联人员（选填，一人仅限一个后台账号）</span><select name="employee_id"><option value="">不关联</option>${employees.map(p => {
            const taken = p.admin_username && p.admin_username !== admin?.username;
            return `<option value="${p.id}" ${admin && admin.employee_id === p.id ? 'selected' : ''} ${taken ? 'disabled' : ''}>${esc(p.name)}${p.employee_no ? ' · ' + esc(p.employee_no) : ''}${taken ? '（已关联账号：' + esc(p.admin_username) + '）' : ''}</option>`;
          }).join('')}</select></label>
          <div class="detail-item" style="margin-bottom:0"><span>角色模板权限（新建账号时预填，之后单独授权）</span><div id="role-perm-preview" class="muted" style="font-size:12px;line-height:1.7"></div></div>
        </div><div class="modal-foot"><button type="button" class="btn btn-outline" data-close>取消</button><button type="submit" class="btn btn-primary">保存</button></div></form>`, 'narrow');
      const preview = () => {
        const r = roleById()[+$('#member-form [name=role_id]').value];
        $('#role-perm-preview').textContent = roleSummary(r);
      };
      $('#member-form [name=role_id]').onchange = preview;
      const usernameField = $('#member-form [name=username]');
      if (usernameField) usernameField.addEventListener('keydown', e => {
        if (e.key === 'Enter') { e.preventDefault(); $('#member-form').requestSubmit(); }
      });
      preview();
      $('#member-form').onsubmit = (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const body = { org_id: +fd.get('org_id'), role_id: +fd.get('role_id'), employee_id: fd.get('employee_id') ? +fd.get('employee_id') : null, password: fd.get('password') || '' };
        return withBusy($('#member-form button[type=submit]'), '保存中…', async () => {
          try {
            if (admin) await api('admins/' + admin.id, { method: 'PUT', body: JSON.stringify(body) });
            else await api('admins', { method: 'POST', body: JSON.stringify({ username: fd.get('username'), ...body }) });
            toast('账号已保存', 'ok'); closeModal(); reload();
          } catch (ex) { toast(ex.message, 'err'); }
        });
      };
    }

    function openAuthModal(admin) {
      const subject = admin.username;
      const values = {};
      MENU_KEYS.forEach(k => { values[k] = admin.permissions?.[k] || 'none'; });
      const opts = [['edit', '全部'], ['view', '只读'], ['none', '屏蔽']];
      const collapsed = new Set();
      const locked = admin.is_super;

      function segHtml(keys) {
        const vals = keys.map(k => values[k]);
        const same = vals.every(v => v === vals[0]);
        return `<div class="seg">${opts.map(([v, label]) =>
          `<button type="button" data-set="${v}" data-keys="${esc(keys.join(','))}" class="${same && vals[0] === v ? 'on' : ''}" ${locked ? 'disabled' : ''}>${label}</button>`).join('')}</div>`;
      }
      function treeHtml() {
        return MENU_TREE.map((g, gi) => {
          const keys = g.children.map(c => c.key);
          const isCollapsed = collapsed.has(gi);
          return `<div class="menu-group">
            <div class="menu-row menu-group-row">
              <button type="button" class="menu-caret" data-toggle="${gi}">${isCollapsed ? '▸' : '▾'}</button>
              <span class="menu-icon">${g.icon}</span><span class="menu-label">${esc(g.label)}</span>
              <span class="menu-eff muted">批量设置</span>
              ${segHtml(keys)}
            </div>
            ${isCollapsed ? '' : g.children.map(c => `<div class="menu-row menu-leaf">
              <span class="menu-caret"></span><span class="menu-icon">${c.icon}</span>
              <span class="menu-label">${esc(c.label)}</span>
              ${segHtml([c.key])}
            </div>`).join('')}
          </div>`;
        }).join('');
      }
      modal(`<div class="modal-head"><div><h3>菜单授权 · ${esc(subject)}</h3>
          <small class="muted" style="font-size:12px">${locked ? '超级管理员始终拥有全部菜单权限' : '直接设置该账号每个菜单的权限，点成什么样就是什么样'}</small>
        </div><button class="icon-btn" data-close>×</button></div>
        <div class="modal-body"><div class="menu-tree" id="menu-tree">${treeHtml()}</div></div>
        <div class="modal-foot" style="justify-content:flex-start">
          ${editable && !locked ? '<button type="button" class="btn btn-outline btn-sm" id="auth-clear">全部设为屏蔽</button>' : ''}
          <div class="spacer"></div><button type="button" class="btn btn-outline" data-close>${editable ? '取消' : '关闭'}</button>
          ${editable && !locked ? '<button type="button" class="btn btn-primary" id="auth-save">保存授权</button>' : ''}
        </div>`, 'wide');
      function bindSeg() {
        $$('#menu-tree [data-toggle]').forEach(b => b.onclick = () => {
          const gi = +b.dataset.toggle;
          collapsed.has(gi) ? collapsed.delete(gi) : collapsed.add(gi);
          refresh();
        });
        $$('#menu-tree [data-set]').forEach(b => b.onclick = () => {
          b.dataset.keys.split(',').forEach(k => { values[k] = b.dataset.set; });
          refresh();
        });
      }
      function refresh() { $('#menu-tree').innerHTML = treeHtml(); bindSeg(); }
      bindSeg();
      if ($('#auth-clear')) $('#auth-clear').onclick = () => {
        MENU_KEYS.forEach(k => { values[k] = 'none'; });
        refresh();
      };
      if ($('#auth-save')) $('#auth-save').onclick = () => withBusy($('#auth-save'), '保存中…', async () => {
        try {
          await api('admins/' + admin.id + '/permissions', { method: 'PUT', body: JSON.stringify({ permissions: values }) });
          toast('菜单授权已保存', 'ok'); closeModal(); reload();
        } catch (ex) { toast(ex.message, 'err'); }
      });
    }

    function bindEvents() {
      $$('.org-node', root).forEach(el => el.onclick = (e) => {
        if (e.target.closest('[data-org-add], [data-org-edit], [data-org-del]')) return;
        state.orgUi.selected = +el.dataset.org; paint();
      });
      $$('[data-org-add]', root).forEach(b => b.onclick = (e) => {
        e.stopPropagation(); openOrgForm(null, +b.dataset.orgAdd);
      });
      $$('[data-org-edit]', root).forEach(b => b.onclick = (e) => {
        e.stopPropagation(); openOrgForm(nodeById()[+b.dataset.orgEdit]);
      });
      $$('[data-org-del]', root).forEach(b => b.onclick = (e) => {
        e.stopPropagation();
        const n = nodeById()[+b.dataset.orgDel];
        confirmDelete(`确定删除组织「${n.name}」吗？`, async () => {
          await api('org/' + n.id, { method: 'DELETE' });
          state.orgUi.selected = null; toast('组织已删除', 'ok'); reload();
        });
      });
      if ($('#add-admin', root)) $('#add-admin', root).onclick = () => openMemberForm(null);
      $$('[data-admin-auth]', root).forEach(b => b.onclick = () => openAuthModal(rows.find(a => a.id === +b.dataset.adminAuth)));
      $$('[data-admin-edit]', root).forEach(b => b.onclick = () => openMemberForm(rows.find(a => a.id === +b.dataset.adminEdit)));
      $$('[data-admin-del]', root).forEach(b => b.onclick = () => {
        const a = rows.find(x => x.id === +b.dataset.adminDel);
        confirmDelete(`确定删除账号「${a.username}」吗？`, async () => {
          await api('admins/' + a.id, { method: 'DELETE' });
          toast('已删除', 'ok'); reload();
        });
      });
    }
    paint();
  }).catch(e => toast(e.message, 'err'));
}

/* ---------------- trash: 回收站（仅超管） ---------------- */
function renderTrash(root) {
  if (!state.user?.is_super) {
    root.innerHTML = '<div class="card"><div class="empty">仅超级管理员可使用回收站。</div></div>';
    return;
  }
  const ts = tstate('trash', { table: '', q: '', page: 1, size: 20 });
  root.innerHTML = '<div class="card"><div class="empty">加载中…</div></div>';
  let qTimer;

  async function load() {
    try {
      const p = new URLSearchParams({ page: ts.page, size: ts.size });
      if (ts.table) p.set('table', ts.table);
      if (ts.q) p.set('q', ts.q);
      const res = await api('trash?' + p);
      const counts = res.counts || {};
      const totalAll = Object.values(counts).reduce((a, b) => a + b, 0);
      const tabs = [['', '全部', totalAll]].concat(
        Object.entries(res.tables || {}).map(([k, v]) => [k, v, counts[k] || 0]));
      const pages = Math.max(1, Math.ceil((res.total || 0) / (res.size || 20)));
      root.innerHTML = `<div class="card">
        <div class="card-head"><div><h3>回收站</h3><small>业务台账删除后保留在此，可恢复或彻底删除；仅超级管理员可见</small></div>
          <span class="badge badge-static b-muted">共 ${totalAll} 条</span></div>
        <div class="toolbar">
          <input class="search" id="trash-q" placeholder="搜索内容 / 编号 / 删除人…" value="${esc(ts.q)}">
          <span class="spacer"></span>
          <span class="muted" style="font-size:12px">当前 ${res.total || 0} 条</span>
        </div>
        <div style="padding:0 16px 12px;display:flex;flex-wrap:wrap;gap:6px">
          ${tabs.map(([k, label, cnt]) => `<button type="button" class="chip ${ts.table === k ? 'active' : ''}" data-tab="${esc(k)}">${esc(label)} ${cnt}</button>`).join('')}
        </div>
        <div class="table-scroll"><table><thead><tr>
          <th style="width:100px">类型</th><th>内容摘要</th><th style="width:240px">补充信息</th>
          <th style="width:100px">删除人</th><th style="width:150px">删除时间</th><th style="width:160px">操作</th>
        </tr></thead><tbody>
          ${(res.rows || []).map(r => `<tr>
            <td><span class="badge badge-static b-info">${esc(r.table_label)}</span></td>
            <td><b>${esc(r.title)}</b><div class="muted" style="font-size:11px">#${r.id}</div></td>
            <td><div class="remark-preview" title="${esc(r.extra || '')}">${esc(r.extra || '—')}</div></td>
            <td>${esc(r.deleted_by || '—')}</td>
            <td class="num muted">${esc(r.deleted_at)}</td>
            <td class="actions"><button class="link-btn" data-restore="${esc(r.table)}|${r.id}">恢复</button><button class="link-btn danger" data-purge="${esc(r.table)}|${r.id}">彻底删除</button></td>
          </tr>`).join('') || '<tr><td colspan="6" class="empty">回收站为空</td></tr>'}
        </tbody></table></div>
        <div class="card-body" style="display:flex;align-items:center;gap:10px;border-top:1px solid var(--border)">
          <button class="btn btn-outline btn-sm" id="trash-prev" ${ts.page <= 1 ? 'disabled' : ''}>上一页</button>
          <span class="muted" style="font-size:12px">第 ${ts.page} / ${pages} 页</span>
          <button class="btn btn-outline btn-sm" id="trash-next" ${ts.page >= pages ? 'disabled' : ''}>下一页</button>
        </div>
      </div>`;
      $('#trash-q').oninput = () => {
        clearTimeout(qTimer);
        qTimer = setTimeout(() => { ts.q = $('#trash-q').value.trim(); ts.page = 1; load(); }, 250);
      };
      $$('[data-tab]', root).forEach(b => b.onclick = () => { ts.table = b.dataset.tab; ts.page = 1; load(); });
      $('#trash-prev').onclick = () => { if (ts.page > 1) { ts.page--; load(); } };
      $('#trash-next').onclick = () => { if (ts.page < pages) { ts.page++; load(); } };
      $$('[data-restore]', root).forEach(b => b.onclick = () => {
        const [table, id] = b.dataset.restore.split('|');
        withBusy(b, '恢复中…', async () => {
          try {
            await api('trash/restore', { method: 'POST', body: JSON.stringify({ table, id: +id }) });
            toast('已恢复', 'ok'); load();
          } catch (ex) { toast(ex.message, 'err'); }
        });
      });
      $$('[data-purge]', root).forEach(b => b.onclick = () => {
        const [table, id] = b.dataset.purge.split('|');
        confirmDelete('彻底删除后无法恢复' + (table === 'reports' ? '，对应凭证图片也会清理' : '') + '，确定继续吗？', async () => {
          await api('trash/' + encodeURIComponent(table) + '/' + id, { method: 'DELETE' });
          toast('已彻底删除', 'ok'); load();
        }, '此操作不可撤销，并会记入操作日志。');
      });
    } catch (e) { toast(e.message, 'err'); }
  }
  load();
}


/* ---------------- mail-config: 大屏邮件定时发送 ---------------- */
async function renderMailConfig(root) {
  root.innerHTML = '<div class="card"><div class="empty">加载中…</div></div>';
  let d;
  try { d = await api('mail-config'); } catch (e) { root.innerHTML = `<div class="card"><div class="empty">${esc(e.message)}</div></div>`; return; }
  const cfg = d.config || {};
  cfg.accounts = cfg.accounts || [];
  cfg.recipients = cfg.recipients || [];
  root.innerHTML = `<div class="card">
      <div class="card-head"><h3>发件邮箱（SMTP）</h3><small>授权码只保存在本机 data/mail.json，不进 Git；留空或 ******** 表示不修改原授权码</small></div>
      <div class="card-body">
        <div id="mail-accounts"></div>
        <div class="form-grid" style="margin-top:14px;align-items:end">
          <label class="field"><span>发件邮箱</span><input id="ma-sender" placeholder="如 123456@qq.com"></label>
          <label class="field"><span>SMTP 服务器</span><input id="ma-host" value="smtp.qq.com"></label>
          <label class="field"><span>端口</span><input id="ma-port" type="number" value="465"></label>
          <label class="field"><span>SMTP 授权码</span><input id="ma-code" placeholder="16 位授权码" autocomplete="off"></label>
          <button type="button" class="btn btn-outline" id="ma-add">+ 添加发件账号</button>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="card-head"><h3>收件人与定时</h3><small>可添加多个收件邮箱；每个发件账号都会把大屏截图发给全部收件人</small></div>
      <div class="card-body">
        <div id="mail-recips" style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px"></div>
        <div style="display:flex;gap:8px;max-width:520px">
          <input id="mr-input" placeholder="添加收件邮箱，如 786978232@qq.com">
          <button type="button" class="btn btn-outline" id="mr-add">添加</button>
        </div>
        <div class="form-grid" style="margin-top:16px;max-width:520px">
          <label class="field"><span>每日发送时间</span><input type="time" id="mc-time" value="${esc(cfg.send_time || '22:00')}"></label>
          <label class="field"><span>定时发送</span><select id="mc-enabled">
            <option value="1" ${cfg.enabled !== false ? 'selected' : ''}>启用</option>
            <option value="0" ${cfg.enabled === false ? 'selected' : ''}>暂停</option>
          </select></label>
        </div>
        <div style="margin-top:16px"><button type="button" class="btn btn-primary" id="mc-save">保存配置</button>
          <span class="muted" style="font-size:12px;margin-left:10px">保存后定时脚本自动热加载，无需重启</span></div>
      </div>
    </div>
    <div class="card"><div class="card-body" style="display:flex;justify-content:center">
      <button type="button" class="btn btn-primary" id="mt-send">立即发送</button>
    </div></div>`;

  function drawAccounts() {
    $('#mail-accounts').innerHTML = cfg.accounts.length
      ? `<table><thead><tr><th>发件邮箱</th><th>SMTP 服务器</th><th>授权码</th><th style="width:90px">操作</th></tr></thead><tbody>
        ${cfg.accounts.map((a, i) => `<tr><td>${esc(a.sender)}</td><td>${esc(a.smtp_host || 'smtp.qq.com')}:${esc(a.smtp_port || 465)}</td>
          <td>${a.auth_code ? '<span class="badge b-normal">已配置</span>' : '<span class="muted">未配置</span>'}</td>
          <td><button type="button" class="link-btn danger" data-del-acc="${i}">删除</button></td></tr>`).join('')}
        </tbody></table>`
      : '<div class="muted" style="font-size:13px">还没有发件账号，请先在下方添加。</div>';
    $$('#mail-accounts [data-del-acc]').forEach(b => b.onclick = () => {
      cfg.accounts.splice(+b.dataset.delAcc, 1); drawAccounts();
    });
  }
  function drawRecips() {
    $('#mail-recips').innerHTML = cfg.recipients.length
      ? cfg.recipients.map((r, i) => `<span class="tag" style="display:inline-flex;align-items:center;gap:6px">${esc(r)}
          <button type="button" data-del-recip="${i}" style="border:0;background:none;cursor:pointer;color:inherit;font-size:14px;line-height:1">×</button></span>`).join('')
      : '<span class="muted" style="font-size:13px">还没有收件邮箱。</span>';
    $$('#mail-recips [data-del-recip]').forEach(b => b.onclick = () => {
      cfg.recipients.splice(+b.dataset.delRecip, 1); drawRecips();
    });
  }
  drawAccounts(); drawRecips();

  $('#ma-add').onclick = () => {
    const sender = $('#ma-sender').value.trim(), host = $('#ma-host').value.trim() || 'smtp.qq.com';
    const port = +$('#ma-port').value || 465, code = $('#ma-code').value.trim();
    if (!sender || !code) return toast('请填写发件邮箱和 SMTP 授权码', 'err');
    if (cfg.accounts.some(a => a.sender === sender)) return toast('该发件邮箱已添加', 'err');
    cfg.accounts.push({ sender, smtp_host: host, smtp_port: port, auth_code: code });
    $('#ma-sender').value = ''; $('#ma-code').value = '';
    drawAccounts();
  };
  $('#mr-add').onclick = () => {
    const v = $('#mr-input').value.trim();
    if (!v) return toast('请输入收件邮箱', 'err');
    if (!cfg.recipients.includes(v)) cfg.recipients.push(v);
    $('#mr-input').value = ''; drawRecips();
  };
  $('#mr-input').onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); $('#mr-add').click(); } };
  $('#mc-save').onclick = () => withBusy($('#mc-save'), '保存中…', async () => {
    const body = {
      accounts: cfg.accounts,
      recipients: cfg.recipients,
      send_time: $('#mc-time').value || '22:00',
      enabled: $('#mc-enabled').value === '1',
    };
    try {
      await api('mail-config', { method: 'POST', body: JSON.stringify(body) });
      toast('大屏邮件配置已保存', 'ok'); renderMailConfig(root);
    } catch (ex) { toast(ex.message, 'err'); }
  });
  $('#mt-send').onclick = () => withBusy($('#mt-send'), '提交中…', async () => {
    try {
      await api('mail-config/test', { method: 'POST', body: JSON.stringify({}) });
      toast('已提交发送，请稍后查收邮件', 'ok');
    } catch (ex) { toast(ex.message, 'err'); }
  });
}

start();
