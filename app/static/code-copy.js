/* 代码块复制按钮：零依赖，仅文章页按需绑定。
   - 老站 figure.highlight：<figure><table><td class="gutter"><td class="code"><pre><span class="line">...<br>
   - 新文 md：<pre><code>...
   figure/pre 是各自的横向滚动容器（CSS 中显式设置 overflow-x:auto），
   按钮统一放在外层 .code-wrap 上，避免被横向滚动裁切；
   复制时排除行号列并把 <br> 还原为换行。 */
(function () {
  'use strict';

  function extractText(block) {
    var code = block.querySelector('td.code pre') ||
               block.querySelector('pre') || block;
    var clone = code.cloneNode(true);
    clone.querySelectorAll('br').forEach(function (br) {
      br.replaceWith(document.createTextNode('\n'));
    });
    return clone.textContent.replace(/\n+$/, '');
  }

  function copy(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try {
        var ok = document.execCommand('copy');
        document.body.removeChild(ta);
        ok ? resolve() : reject(new Error('execCommand failed'));
      } catch (e) {
        document.body.removeChild(ta);
        reject(e);
      }
    });
  }

  function wrap(block) {
    if (block.dataset.copyBound) return;
    block.dataset.copyBound = '1';
    var wrapEl = document.createElement('div');
    wrapEl.className = 'code-wrap';
    block.parentNode.insertBefore(wrapEl, block);
    wrapEl.appendChild(block);

    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'code-copy';
    btn.textContent = '复制';
    btn.setAttribute('aria-label', '复制代码');
    btn.addEventListener('click', function () {
      copy(extractText(block)).then(function () {
        btn.textContent = '已复制';
        btn.classList.add('done');
        setTimeout(function () {
          btn.textContent = '复制';
          btn.classList.remove('done');
        }, 1600);
      }).catch(function () {
        btn.textContent = '失败';
        setTimeout(function () { btn.textContent = '复制'; }, 1600);
      });
    });
    wrapEl.appendChild(btn);
  }

  function init() {
    var blocks = document.querySelectorAll(
      '.article-body figure.highlight, .article-body pre'
    );
    blocks.forEach(function (b) {
      // 老站 figure 内部的 pre 不单独处理
      if (b.tagName === 'PRE' && b.closest('figure.highlight')) return;
      wrap(b);
    });
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else { init(); }
})();
