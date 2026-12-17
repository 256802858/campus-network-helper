/* =====================================================================
   main.js —— 通用前端脚本（不依赖任何框架，断网也不影响核心功能）
   说明：网络检测全部在后端执行，这里只做交互体验（确认、防重复提交、字符计数）。
   ===================================================================== */
(function () {
  "use strict";

  // 1) 危险/不可逆操作用二次确认（例如标记自助解决、状态流转）
  document.querySelectorAll("[data-confirm]").forEach(function (el) {
    el.addEventListener("submit", function (e) {
      if (!window.confirm(el.getAttribute("data-confirm"))) {
        e.preventDefault();
      }
    });
  });

  // 2) 表单提交后禁用按钮，防重复点击造成重复提交
  document.querySelectorAll("form[data-once]").forEach(function (form) {
    form.addEventListener("submit", function () {
      var btn = form.querySelector("button[type=submit]");
      if (btn) { btn.disabled = true; }
    });
  });

  // 3) 文本域字数提示（如故障描述 >= 10 字）
  document.querySelectorAll("textarea[data-minlen]").forEach(function (ta) {
    var min = parseInt(ta.getAttribute("data-minlen"), 10) || 0;
    var tip = document.createElement("div");
    tip.className = "form-text";
    function update() {
      var n = (ta.value || "").trim().length;
      tip.textContent = "已输入 " + n + " 字" + (n < min ? "（至少 " + min + " 字）" : " ✓");
      tip.style.color = n < min ? "#d9363e" : "#1f9d55";
    }
    ta.addEventListener("input", update);
    ta.parentNode.appendChild(tip);
    update();
  });

  // 4) form[data-once] 提交时按钮进入加载文案（提交后都是 302 跳转，无需定时恢复）
  //    按钮带 data-loading-text 则用其值，否则统一显示「处理中…」。
  //    优先取实际触发提交的按钮（e.submitter），找不到再回退到第一个提交按钮。
  document.querySelectorAll("form[data-once]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (e.defaultPrevented) { return; }
      var btn = (e.submitter && e.submitter.type === "submit")
        ? e.submitter
        : form.querySelector("button[type=submit]");
      if (btn) { btn.textContent = btn.getAttribute("data-loading-text") || "处理中…"; }
    });
  });
})();
