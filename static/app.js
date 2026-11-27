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

/* 暗色模式：记忆在 localStorage，跨页面生效（与最初版的“切换暗色模式”一致） */
(function () {
  try {
    if (localStorage.getItem('theme') === 'dark') { document.body.classList.add('dark'); }
  } catch (e) { /* 隐私模式下忽略 */ }
})();

function toggleDarkMode() {
  document.body.classList.toggle('dark');
  try {
    localStorage.setItem('theme', document.body.classList.contains('dark') ? 'dark' : 'light');
  } catch (e) { /* 忽略 */ }
}