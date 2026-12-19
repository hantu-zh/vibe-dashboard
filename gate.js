/* vibe-dashboard access gate — PBKDF2-SHA256, 30-day remember */
(function () {
  var SALT = 'fbvgyve8gfciVorMm4xlxA==';
  var HASH = 'V+wJY9FLUssANOFle8JJs3KIdPHEUw8uRvq+Hlvy3FY=';
  var ITER = 210000;
  var KEY = 'vgate_until';
  var LOCK_CSS = '#vgate-lockbtn{position:fixed;right:16px;bottom:16px;z-index:2147483646;height:36px;padding:0 14px;border-radius:999px;border:1px solid rgba(125,211,252,.45);background:rgba(15,23,42,.86);color:#e2e8f0;cursor:pointer;font-family:inherit;font-size:13px;font-weight:600;letter-spacing:.04em;line-height:1;display:inline-flex;align-items:center;gap:5px;opacity:.88;box-shadow:0 6px 20px rgba(0,0,0,.4);transition:opacity .15s,border-color .15s;white-space:nowrap}'
    + '#vgate-lockbtn:hover{opacity:1;border-color:#38bdf8;background:rgba(15,23,42,.98)}';
  var DAYS = 30;
  var root = document.documentElement;

  function b64ToBytes(b64) {
    var bin = atob(b64), out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  function bytesToB64(buf) {
    var b = new Uint8Array(buf), s = '';
    for (var i = 0; i < b.length; i++) s += String.fromCharCode(b[i]);
    return btoa(s);
  }
  function unlocked() {
    try {
      var until = parseInt(localStorage.getItem(KEY) || '0', 10);
      return until > Date.now();
    } catch (e) { return false; }
  }
  function lockPage() {
    var st = document.createElement('style');
    st.id = 'vgate-style';
    st.textContent = 'html.vgate-locked body{visibility:hidden!important;overflow:hidden!important}';
    (document.head || root).appendChild(st);
    root.classList.add('vgate-locked');
  }
  function unlockPage() {
    root.classList.remove('vgate-locked');
    var st = document.getElementById('vgate-style');
    if (st) st.parentNode.removeChild(st);
    var ov = document.getElementById('vgate-overlay');
    if (ov) ov.parentNode.removeChild(ov);
    var lb = document.getElementById('vgate-lockbtn');
    if (lb) lb.parentNode.removeChild(lb);
  }
  function derive(pw, cb) {
    if (!(window.crypto && crypto.subtle && crypto.subtle.importKey)) { cb(null, 'no-crypto'); return; }
    crypto.subtle.importKey('raw', new TextEncoder().encode(pw), { name: 'PBKDF2' }, false, ['deriveBits'])
      .then(function (k) {
        return crypto.subtle.deriveBits({ name: 'PBKDF2', salt: b64ToBytes(SALT), iterations: ITER, hash: 'SHA-256' }, k, 256);
      })
      .then(function (bits) { cb(bytesToB64(bits), null); })
      .catch(function () { cb(null, 'derive-failed'); });
  }
  function buildOverlay() {
    if (document.getElementById('vgate-overlay')) return;
    var css = document.createElement('style');
    css.textContent = ''
      + '#vgate-overlay{position:fixed;inset:0;z-index:2147483647;visibility:visible!important;display:flex;align-items:center;justify-content:center;background:#0b1020;background-image:radial-gradient(900px 500px at 15% 0%,rgba(56,189,248,.18),transparent 60%),radial-gradient(700px 420px at 100% 100%,rgba(168,85,247,.16),transparent 55%);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;padding:20px;box-sizing:border-box}'
      + '#vgate-overlay *{box-sizing:border-box}'
      + '.vg-card{width:100%;max-width:360px;background:rgba(17,24,39,.88);border:1px solid rgba(125,211,252,.28);border-radius:16px;padding:26px 24px 22px;box-shadow:0 20px 60px rgba(0,0,0,.55),0 0 0 1px rgba(255,255,255,.03) inset;color:#e5e7eb}'
      + '.vg-badge{display:inline-flex;align-items:center;gap:6px;font-size:12px;letter-spacing:.08em;color:#7dd3fc;border:1px solid rgba(125,211,252,.35);border-radius:999px;padding:3px 10px;margin-bottom:14px}'
      + '.vg-title{font-size:19px;font-weight:700;margin:0 0 4px;color:#f9fafb}'
      + '.vg-sub{font-size:12.5px;color:#9ca3af;margin:0 0 18px;line-height:1.5}'
      + '.vg-field{position:relative;margin-bottom:12px}'
      + '.vg-input{width:100%;height:42px;border-radius:10px;border:1px solid rgba(148,163,184,.35);background:#0f172a;color:#f3f4f6;font-size:15px;padding:0 42px 0 12px;outline:none;transition:border-color .15s,box-shadow .15s}'
      + '.vg-input:focus{border-color:#38bdf8;box-shadow:0 0 0 3px rgba(56,189,248,.18)}'
      + '.vg-eye{position:absolute;right:8px;top:50%;transform:translateY(-50%);width:30px;height:30px;border:0;background:transparent;color:#94a3b8;cursor:pointer;font-size:13px;border-radius:6px}'
      + '.vg-eye:hover{color:#e2e8f0;background:rgba(148,163,184,.12)}'
      + '.vg-row{display:flex;align-items:center;justify-content:space-between;margin:4px 0 16px;font-size:12.5px;color:#cbd5e1}'
      + '.vg-row label{display:inline-flex;align-items:center;gap:6px;cursor:pointer;user-select:none}'
      + '.vg-row input{accent-color:#38bdf8;width:14px;height:14px;margin:0}'
      + '.vg-btn{width:100%;height:42px;border:0;border-radius:10px;background:linear-gradient(90deg,#0ea5e9,#6366f1);color:#fff;font-size:15px;font-weight:600;cursor:pointer;letter-spacing:.04em}'
      + '.vg-btn:hover{filter:brightness(1.08)}.vg-btn:disabled{opacity:.55;cursor:not-allowed;filter:none}'
      + '.vg-err{min-height:18px;font-size:12.5px;color:#fca5a5;margin:10px 2px 0}'
      + '.vg-foot{margin-top:14px;font-size:11.5px;color:#6b7280;text-align:center;line-height:1.5}'
      ;
    document.head.appendChild(css);

    var ov = document.createElement('div');
    ov.id = 'vgate-overlay';
    ov.innerHTML = ''
      + '<form class="vg-card" autocomplete="off" novalidate>'
      + '  <div class="vg-badge">&#128274; PRIVATE</div>'
      + '  <h1 class="vg-title">Vibe Dashboard</h1>'
      + '  <p class="vg-sub">这是私人看板，请输入访问密码后继续。</p>'
      + '  <div class="vg-field">'
      + '    <input class="vg-input" id="vgate-pw" type="password" placeholder="访问密码" autocomplete="current-password" inputmode="text" spellcheck="false" autofocus>'
      + '    <button class="vg-eye" type="button" id="vgate-eye" aria-label="显示或隐藏密码">显示</button>'
      + '  </div>'
      + '  <div class="vg-row">'
      + '    <label><input type="checkbox" id="vgate-remember" checked> 记住此设备 30 天</label>'
      + '  </div>'
      + '  <button class="vg-btn" type="submit" id="vgate-go">进入</button>'
      + '  <div class="vg-err" id="vgate-err"></div>'
      + '  <div class="vg-foot">仅限本人使用 · 请勿在公共设备上勾选记住</div>'
      + '</form>';

    var pw = ov.querySelector('#vgate-pw');
    var eye = ov.querySelector('#vgate-eye');
    var go = ov.querySelector('#vgate-go');
    var err = ov.querySelector('#vgate-err');
    var rem = ov.querySelector('#vgate-remember');
    var form = ov.querySelector('form');

    function showErr(msg) { err.textContent = msg; }
    function fail(msg) {
      go.disabled = true; pw.disabled = true;
      setTimeout(function () { go.disabled = false; pw.disabled = false; pw.focus(); pw.select(); }, 1000);
      showErr(msg);
    }
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var v = pw.value;
      if (!v) { showErr('请输入密码'); pw.focus(); return; }
      go.disabled = true; showErr('');
      derive(v, function (got, e2) {
        if (e2 === 'no-crypto') { go.disabled = false; showErr('当前环境不支持本地校验，请用 https 打开'); return; }
        if (got && got === HASH) {
          try {
            var until = Date.now() + DAYS * 86400000;
            if (rem.checked) localStorage.setItem(KEY, String(until));
            else sessionStorage.setItem(KEY, String(until));
          } catch (e3) {}
          unlockPage();
          mountLockBtn();
        } else {
          fail('密码不对，请再试一次');
        }
      });
    });
    eye.addEventListener('click', function () {
      var show = pw.type === 'password';
      pw.type = show ? 'text' : 'password';
      eye.textContent = show ? '隐藏' : '显示';
      pw.focus();
    });
    document.body.appendChild(ov);
    setTimeout(function () { try { pw.focus(); } catch (e) {} }, 30);
  }
  function mountLockBtn() {
    var existing = document.getElementById('vgate-lockbtn');
    if (existing && existing.parentNode === document.body) return;
    if (existing && existing.parentNode) existing.parentNode.removeChild(existing);
    if (!document.body) return;
    if (!document.getElementById('vgate-lockcss')) {
      var st = document.createElement('style');
      st.id = 'vgate-lockcss';
      st.textContent = LOCK_CSS;
      (document.head || root).appendChild(st);
    }
    var b = document.createElement('button');
    b.id = 'vgate-lockbtn';
    b.type = 'button';
    b.title = '退出登录并锁定（清除本机记住状态）';
    b.textContent = '\uD83D\uDD12 锁定';
    b.addEventListener('click', function () {
      try { localStorage.removeItem(KEY); sessionStorage.removeItem(KEY); } catch (e) {}
      location.reload();
    });
    document.body.appendChild(b);
  }
  function ensureLockBtn() {
    if (!unlocked() || !document.body) return;
    var b = document.getElementById('vgate-lockbtn');
    if (!b || b.parentNode !== document.body) mountLockBtn();
  }
  function start() {
    if (unlocked()) { ensureLockBtn(); return; }
    buildOverlay();
  }

  // 先同步锁定，避免正文闪现；不等 DOMContentLoaded（大页面可能迟迟不触发），
  // 只要 <body> 出现就立刻建遮罩；之后看门狗兜底补回被页面脚本冲掉的锁定胶囊。
  lockPage();
  function boot() {
    if (unlocked()) { unlockPage(); ensureLockBtn(); }
    else start();
    setInterval(function () { if (unlocked()) ensureLockBtn(); }, 700);
  }
  var booted = false;
  var bootTimer = setInterval(function () {
    if (booted || !document.body) return;
    booted = true; clearInterval(bootTimer); boot();
  }, 50);
  if (document.body) { booted = true; clearInterval(bootTimer); boot(); }
})();
