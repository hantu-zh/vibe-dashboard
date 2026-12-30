/* review_tabs.js v3 — 给每日自动重写的 ai_analysis.html / research.html 注入多 Tab 壳
 * 设计要点：
 *  1. iframe 内不注入（?embed=1），防自我递归
 *  2. 原页 .container 搬到顶层 wrapper（不进 iframe），B 版 K 线弹窗 position:fixed 照常工作
 *  3. 站点根前缀由 boot 脚本算好（兼容 research.html 的 vibe-dashboard/ 镜像副本）
 *  v2 变更：
 *  - 支持 N 个扩展 Tab（TABS 配置），不再固定 1 个
 *  - research.html 首个标签由「原报告」改为「投研信息」；其它页面仍为「原报告」
 *  - 子页通过 postMessage({type:'rt-height'}) 上报高度，Tab 高度自适应
 *  v3 变更：
 *  - iframe 增加资产版本 query，避免 sector_flow.html 长期命中旧 CDN 缓存
 */
(function () {
  'use strict';
  if (/[?&]embed=1/.test(location.search)) return;
  var root = document.getElementById('review-root');
  if (!root) return;
  var page = root.getAttribute('data-page') || '';
  var label = root.getAttribute('data-label') || '复盘页';
  var base = window.__SR__ || location.pathname.substring(0, location.pathname.lastIndexOf('/') + 1);
  var ASSET_VERSION = '20261230a';

  // 按页面文件名的 Tab 配置；未匹配的页面退化为「原报告 + data-label 单页」
  var TABS = {
    'research.html': {
      originLabel: '投研信息',
      extra: [
        { label: '5步执行闸门', page: 'review_checklist.html' },
        { label: '板块资金', page: 'sector_flow.html' },
        { label: '游资排行榜', page: 'hot-money-leaderboard.html' }
      ]
    }
  };

  function currentFile() {
    var p = location.pathname;
    return p.substring(p.lastIndexOf('/') + 1) || 'index.html';
  }

  function init() {
    var container = document.querySelector('.container');
    if (!container) return;

    var cfg = TABS[currentFile()] || null;
    var items = cfg
      ? [{ label: cfg.originLabel, page: '' }].concat(
          cfg.extra.filter(function (t) { return t && t.page; })
        )
      : [{ label: '原报告', page: '' }, { label: label, page: page }];

    var bar = document.createElement('div');
    bar.className = 'review-tabbar';
    items.forEach(function (it, i) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'rt-tab' + (i === 0 ? ' on' : '');
      b.setAttribute('data-rt', String(i));
      b.textContent = it.label;
      bar.appendChild(b);
    });

    // Tab0：把原容器整体搬进 wrapper（仍在顶层 DOM，弹窗不受影响）
    var wrap = document.createElement('div');
    wrap.className = 'rt-pane rt-origin';
    container.parentNode.insertBefore(bar, container);
    container.parentNode.insertBefore(wrap, container);
    wrap.appendChild(container);

    // 其余 Tab：各自一个 iframe pane
    var panes = [wrap], frames = [];
    for (var i = 1; i < items.length; i++) {
      if (!items[i].page) continue;
      var pe = document.createElement('div');
      pe.className = 'rt-pane rt-extra';
      pe.style.display = 'none';
      var f = document.createElement('iframe');
      f.className = 'rt-frame';
      f.setAttribute('src', base + items[i].page +
        (items[i].page.indexOf('?') >= 0 ? '&' : '?') + 'embed=1&v=' + ASSET_VERSION);
      f.setAttribute('loading', 'lazy');
      pe.appendChild(f);
      document.body.appendChild(pe);
      panes.push(pe);
      frames.push(f);
    }

    bar.addEventListener('click', function (e) {
      var btn = e.target && e.target.closest ? e.target.closest('.rt-tab') : null;
      if (!btn) return;
      var idx = parseInt(btn.getAttribute('data-rt'), 10) || 0;
      var tabs = bar.querySelectorAll('.rt-tab');
      for (var k = 0; k < tabs.length; k++) tabs[k].classList.toggle('on', tabs[k] === btn);
      for (var j = 0; j < panes.length; j++) panes[j].style.display = (j === idx) ? '' : 'none';
      try { window.scrollTo({ top: 0, behavior: 'smooth' }); } catch (err) { window.scrollTo(0, 0); }
    });

    // 子页高度上报 -> 自适应（避免 iframe 内部再套一层滚动条）
    window.addEventListener('message', function (e) {
      var d = e.data;
      if (!d || d.type !== 'rt-height' || typeof d.h !== 'number') return;
      for (var n = 0; n < frames.length; n++) {
        if (frames[n].contentWindow === e.source) {
          var h = Math.max(600, Math.min(24000, Math.round(d.h)));
          if (Math.abs(h - (parseInt(frames[n].style.height, 10) || 0)) < 8) return;
          frames[n].style.height = h + 'px';
          return;
        }
      }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
