/* PC・スマホ共通の小さな動き。JS が無くても全機能は使える（補助のみ）。 */
(function () {
  "use strict";
  const root = document.documentElement;

  // テーマ切替（OS設定に追従 → ボタンで手動切替、ブラウザに保存）
  function theme() {
    return root.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  }
  function announce() { window.dispatchEvent(new CustomEvent("themechange")); }
  document.querySelectorAll("[data-theme-toggle]").forEach((btn) =>
    btn.addEventListener("click", () => {
      root.dataset.theme = theme() === "dark" ? "light" : "dark";
      try { localStorage.setItem("theme", root.dataset.theme); } catch (e) { /* 保存できなくても今の表示は切り替える */ }
      announce();
    })
  );
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (!root.dataset.theme) announce(); });

  // よく使う値のチップ：押すと対応する入力欄に値を入れる
  document.querySelectorAll(".chips[data-fill]").forEach((group) => {
    const input = document.getElementById(group.dataset.fill) || document.querySelector(`[name="${group.dataset.fill}"]`);
    if (!input) return;
    const mark = () => group.querySelectorAll(".chip").forEach((c) => c.classList.toggle("is-picked", c.dataset.value === input.value));
    group.addEventListener("click", (e) => {
      const chip = e.target.closest(".chip");
      if (!chip) return;
      input.value = chip.dataset.value;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      mark();
    });
    input.addEventListener("input", mark);
    mark();
  });

  // 削除前の確認
  document.querySelectorAll("form[data-confirm]").forEach((form) =>
    form.addEventListener("submit", (e) => { if (!confirm(form.dataset.confirm)) e.preventDefault(); })
  );

  // タブ（比較表の 週ごと / 月ごと）
  document.querySelectorAll("[data-tabs]").forEach((box) => {
    const tabs = box.querySelectorAll('[role="tab"]');
    tabs.forEach((tab) =>
      tab.addEventListener("click", () => {
        tabs.forEach((t) => {
          const on = t === tab;
          t.setAttribute("aria-selected", on);
          document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
        });
      })
    );
  });
})();
