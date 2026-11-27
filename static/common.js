const 投递台 = {
  async getJSON(url, opt) {
    const r = await fetch(url, opt);
    if (r.status === 401) { location.href = '/login'; throw new Error('未登录'); }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.错误 || data.error || r.statusText);
    return data;
  },
  async postJSON(url, body) {
    return this.getJSON(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    });
  },
  安全文本(s) {
    const d = document.createElement('div');
    d.textContent = s == null ? '' : String(s);
    return d.innerHTML;
  },
  徽章(状态) {
    const span = document.createElement('span');
    span.className = '徽章 ' + (状态 || '');
    span.textContent = 状态 || '—';
    return span;
  },
  行(html) {
    const tr = document.createElement('tr');
    tr.innerHTML = html;
    return tr;
  },
  空态(msg) { return msg || '暂无数据'; },
};

document.addEventListener('DOMContentLoaded', () => {
  const chip = document.getElementById('tzcut-chip');
  if (!chip) return;
  fetch('/api/tzcut/看板')
    .then(r => (r.ok ? r.json() : Promise.reject(new Error('tzcut unavailable'))))
    .then(d => fetch('/api/tzcut/时刻对账')
      .then(r => (r.ok ? r.json() : null))
      .catch(() => null)
      .then(time => ({ d, time })))
    .then(({ d, time }) => {
      const redCount = time && Array.isArray(time.红点事件) ? time.红点事件.length : 0;
      const timeRed = Boolean(time && time.全部对齐 === false);
      chip.dataset.readTrack = d.active_read || '';
      chip.dataset.timeReconcileAligned = time ? String(time.全部对齐) : 'unknown';
      if (timeRed) {
        chip.textContent = `时刻红点 ${redCount}`;
        chip.classList.add('bad');
        chip.classList.remove('ok');
        chip.title = `读轨：${d.active_read || 'unknown'}；红点：${(time.红点事件 || []).join(', ')}`;
        return;
      }
      chip.textContent = d.aligned ? '偏移在轨' : (d.truth || '偏移被削');
      chip.classList.toggle('ok', Boolean(d.aligned));
      chip.classList.toggle('bad', !d.aligned);
      chip.title = `读轨：${d.active_read || 'unknown'}`;
    })
    .catch(() => { /* 未登录或看板不可用时保留静态提示，不阻断主链 */ });
});
