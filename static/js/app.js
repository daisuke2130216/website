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

  // ファイル選択欄へのドラッグ＆ドロップ（取り込み画面）
  document.querySelectorAll("[data-drop]").forEach((zone) => {
    const input = zone.querySelector('input[type="file"]');
    const name = zone.querySelector("[data-drop-name]");
    const show = () => { if (name) name.textContent = input.files.length ? input.files[0].name : ""; };
    ["dragenter", "dragover"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.add("is-over"); }));
    ["dragleave", "drop"].forEach((t) => zone.addEventListener(t, () => zone.classList.remove("is-over")));
    zone.addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; show(); } });
    input.addEventListener("change", show);
  });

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
