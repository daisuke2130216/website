/* Site-wide behaviour: theme toggle, tooltips, label fitting, filters, table sort. */
(function () {
  "use strict";

  const root = document.documentElement;

  // ------------------------------------------------------------ theme
  function effectiveTheme() {
    if (root.dataset.theme) return root.dataset.theme;
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function announceTheme() {
    window.dispatchEvent(new CustomEvent("themechange", { detail: { theme: effectiveTheme() } }));
  }

  document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = effectiveTheme() === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      try { localStorage.setItem("theme", next); } catch (e) { /* storage unavailable: still switch for this view */ }
      announceTheme();
    });
  });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    if (!root.dataset.theme) announceTheme();
  });

  // ------------------------------------------------------------ tooltip
  const tip = document.querySelector(".tooltip");

  function placeTip(x, y) {
    const pad = 12;
    const rect = tip.getBoundingClientRect();
    let left = x + pad;
    let top = y - rect.height - pad;
    if (left + rect.width > window.innerWidth - 8) left = x - rect.width - pad;
    if (top < 8) top = y + pad;
    tip.style.left = Math.max(8, left) + "px";
    tip.style.top = top + "px";
  }

  function showTip(el, x, y) {
    tip.textContent = el.dataset.tip;
    tip.hidden = false;
    placeTip(x, y);
  }

  function hideTip() { if (tip) tip.hidden = true; }

  if (tip) {
    document.addEventListener("pointerover", (e) => {
      const el = e.target.closest("[data-tip]");
      if (el) showTip(el, e.clientX, e.clientY);
    });
    document.addEventListener("pointermove", (e) => {
      const el = e.target.closest("[data-tip]");
      if (!el) return hideTip();
      if (tip.hidden) showTip(el, e.clientX, e.clientY);
      else placeTip(e.clientX, e.clientY);
    });
    document.addEventListener("pointerleave", hideTip);
    document.addEventListener("focusin", (e) => {
      const el = e.target.closest("[data-tip]");
      if (!el) return hideTip();
      const r = el.getBoundingClientRect();
      showTip(el, r.left + r.width / 2, r.top);
    });
    document.addEventListener("focusout", hideTip);
    window.addEventListener("scroll", hideTip, { passive: true });
  }

  // ------------------------------------------------------------ label fitting
  // A label is printed inside a segment only when it fits with padding;
  // otherwise it is hidden and the tooltip / legend / table carry the value.
  function fitLabels() {
    document.querySelectorAll("[data-fit]").forEach((part) => {
      const label = part.firstElementChild;
      if (!label) return;
      part.removeAttribute("data-nofit");
      const needed = label.scrollWidth + 16;
      if (needed > part.clientWidth) part.setAttribute("data-nofit", "");
    });
  }
  fitLabels();
  window.addEventListener("resize", fitLabels);

  // ------------------------------------------------------------ auto-submit filters
  document.querySelectorAll("form[data-autosubmit]").forEach((form) => {
    // Drop empty fields so the URL stays clean (?days=90 rather than ?days=90&team=).
    form.addEventListener("submit", () => {
      form.querySelectorAll("select, input").forEach((f) => { if (f.name && f.value === "") f.disabled = true; });
    });
    form.addEventListener("change", () => form.requestSubmit ? form.requestSubmit() : form.submit());
  });

  // ------------------------------------------------------------ sortable tables
  document.querySelectorAll("table[data-sortable]").forEach((table) => {
    const headers = Array.from(table.tHead.rows[0].cells);
    headers.forEach((th, index) => {
      if (!th.dataset.sort) return;
      th.tabIndex = 0;
      const sort = () => {
        const numeric = th.dataset.sort === "num";
        const current = th.getAttribute("aria-sort");
        // First click: numbers largest-first, text A-Z; later clicks toggle.
        const asc = current ? current === "descending" : !numeric;
        headers.forEach((h) => h.removeAttribute("aria-sort"));
        th.setAttribute("aria-sort", asc ? "ascending" : "descending");
        const body = table.tBodies[0];
        const rows = Array.from(body.rows);
        const key = (row) => {
          const cell = row.cells[index];
          if (!numeric) return cell.textContent.trim();
          const raw = cell.dataset.value;
          return raw === "" || raw === undefined ? null : parseFloat(raw);
        };
        rows.sort((a, b) => {
          const ka = key(a), kb = key(b);
          if (ka === null && kb === null) return 0;
          if (ka === null) return 1; // empty values always last
          if (kb === null) return -1;
          const cmp = numeric ? ka - kb : String(ka).localeCompare(String(kb), "ja");
          return asc ? cmp : -cmp;
        });
        rows.forEach((r) => body.appendChild(r));
      };
      th.addEventListener("click", sort);
      th.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); sort(); }
      });
    });
  });
})();
