/* 全站通用交互：提示条自动淡出、按钮加载态 */
(function () {
  document.querySelectorAll('.flash').forEach(function (el) {
    setTimeout(function () {
      el.style.transition = 'opacity .4s ease';
      el.style.opacity = '0';
      setTimeout(function () { el.remove(); }, 420);
    }, 4000);
  });

  document.querySelectorAll('form').forEach(function (form) {
    form.addEventListener('submit', function () {
      var btn = form.querySelector('button[type=submit]');
      if (btn && !btn.dataset.keep) {
        btn.dataset.label = btn.textContent;
        btn.textContent = '处理中…';
        btn.disabled = true;
        setTimeout(function () {
          btn.disabled = false;
          if (btn.dataset.label) { btn.textContent = btn.dataset.label; }
        }, 15000);
      }
    });
  });
})();
