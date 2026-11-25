/* 主题切换：浅色 / 深色 两态，默认浅色。
   放在 <head> 里尽早执行，避免首屏闪一下深色。
   切换时给 <html> 临时加 .theme-transitioning（约 260ms），
   过渡只在这段时间生效，平时零 transition 开销，不影响 hover 等交互。 */
(function () {
  'use strict';
  var KEY = 'yyy-theme';
  var root = document.documentElement;
  var timer = null;

  function stored() {
    var v = null;
    try { v = localStorage.getItem(KEY); } catch (e) {}
    return v === 'dark' ? 'dark' : 'light';
  }
  function apply() {
    var mode = stored();
    root.setAttribute('data-theme', mode);
    return mode;
  }
  apply();

  function label(mode) { return mode === 'dark' ? '深色' : '浅色'; }
  function icon(mode) { return mode === 'dark' ? '☾' : '☀'; }
  function paintButtons() {
    var mode = stored();
    document.querySelectorAll('[data-theme-toggle]').forEach(function (b) {
      var txt = b.querySelector('.theme-label');
      if (txt) txt.textContent = label(mode);
      var ic = b.querySelector('.theme-icon');
      if (ic) ic.textContent = icon(mode);
      b.setAttribute('title', '当前：' + label(mode) + '（点击切换）');
      b.setAttribute('aria-label', '切换主题，当前' + label(mode));
    });
  }
  function cycle() {
    var next = stored() === 'light' ? 'dark' : 'light';
    try { localStorage.setItem(KEY, next); } catch (e) {}
    // 只在切换瞬间开启颜色过渡，短时后移除
    root.classList.add('theme-transitioning');
    if (timer) clearTimeout(timer);
    timer = setTimeout(function () {
      root.classList.remove('theme-transitioning');
      timer = null;
    }, 300);
    apply();
    paintButtons();
    window.dispatchEvent(new Event('themechange'));
  }

  function bind() {
    document.querySelectorAll('[data-theme-toggle]').forEach(function (b) {
      b.addEventListener('click', cycle);
    });
    paintButtons();
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bind);
  } else { bind(); }

  window.__yyyTheme = { apply: apply, cycle: cycle, refresh: paintButtons,
                        get mode() { return stored(); } };
})();
