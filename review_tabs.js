/* review_tabs.js v1 — 给每日自动重写的 ai_analysis.html / research.html 注入「原报告 ↔ 复盘页」Tab 壳
 * 设计要点：
 *  1. iframe 内不注入（?embed=1），防自我递归
 *  2. 原页 .container 搬到顶层 wrapper（不进 iframe），B 版 K 线弹窗 position:fixed 照常工作
 *  3. 站点根前缀由 boot 脚本算好（兼容 research.html 的 vibe-dashboard/ 镜像副本）
 */
(function () {
  'use strict';
  if (/[?&]embed=1/.test(location.search)) return;
  var root = document.getElementById('review-root');
  if (!root) return;
  var page = root.getAttribute('data-page') || '';
  var label = root.getAttribute('data-label') || '复盘页';
  var base = window.__SR__ || location.pathname.substring(0, location.pathname.lastIndexOf('/') + 1);

  function init() {
    var container = document.querySelector('.container');
    if (!container) return;

    var bar = document.createElement('div');
    bar.className = 'review-tabbar';
    bar.innerHTML =
      '<button type="button" class="rt-tab on" data-rt="origin">原报告</button>' +
      '<button type="button" class="rt-tab" data-rt="extra">' + label + '</button>';

    // Tab1：把原容器整体搬进 wrapper（仍在顶层 DOM，弹窗不受影响）
    var wrap = document.createElement('div');
    wrap.className = 'rt-pane rt-origin';
    container.parentNode.insertBefore(bar, container);
    container.parentNode.insertBefore(wrap, container);
    wrap.appendChild(container);

    // Tab2：iframe 载入独立复盘页（永不覆盖）
    var extra = document.createElement('div');
    extra.className = 'rt-pane rt-extra';
    extra.style.display = 'none';
    var f = document.createElement('iframe');
    f.className = 'rt-frame';
    f.setAttribute('src', base + page + (page.indexOf('?') >= 0 ? '&' : '?') + 'embed=1');
    f.setAttribute('loading', 'lazy');
    extra.appendChild(f);
    document.body.appendChild(extra);

    bar.addEventListener('click', function (e) {
      var btn = e.target && e.target.closest ? e.target.closest('.rt-tab') : null;
      if (!btn) return;
      var which = btn.getAttribute('data-rt');
      var tabs = bar.querySelectorAll('.rt-tab');
      for (var i = 0; i < tabs.length; i++) tabs[i].classList.toggle('on', tabs[i] === btn);
      wrap.style.display = (which === 'origin') ? '' : 'none';
      extra.style.display = (which === 'extra') ? '' : 'none';
      if (which === 'extra' && !f.dataset.loaded) { f.dataset.loaded = '1'; }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
