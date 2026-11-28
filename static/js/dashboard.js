/* Dashboard charts (Chart.js). Colours come from the CSS tokens so the charts
   follow the light/dark theme; charts are rebuilt when the theme changes. */
(function () {
  "use strict";

  const source = document.getElementById("chart-data");
  if (!source || !window.Chart) return;
  const data = JSON.parse(source.textContent);
  const charts = [];
  const nf = new Intl.NumberFormat("ja-JP");

  function tokens() {
    const css = getComputedStyle(document.documentElement);
    const v = (name) => css.getPropertyValue(name).trim();
    return {
      surface: v("--surface"), ink: v("--ink"), ink2: v("--ink-2"),
      grid: v("--hairline"), axis: v("--axis"), s1: v("--s1"), s2: v("--s2"),
      font: v("--font"),
    };
  }

  function withAlpha(hex, alpha) {
    const n = parseInt(hex.replace("#", ""), 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
  }

  function baseOptions(t) {
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 350 },
      interaction: { mode: "index", intersect: false },
      layout: { padding: { top: 4, right: 8 } },
      plugins: {
        legend: { display: false }, // HTML legends sit in the card header
        tooltip: {
          backgroundColor: t.ink, titleColor: t.surface, bodyColor: t.surface,
          padding: 10, cornerRadius: 8, displayColors: true, boxWidth: 8, boxHeight: 8, boxPadding: 4,
          usePointStyle: true,
          titleFont: { family: t.font, weight: "600" }, bodyFont: { family: t.font },
          callbacks: { label: (ctx) => ` ${ctx.dataset.label}：${nf.format(ctx.parsed.y ?? ctx.parsed.x)}件` },
        },
      },
      scales: {},
    };
  }

  function axis(t, extra) {
    return Object.assign(
      {
        grid: { color: t.grid, lineWidth: 1, drawTicks: false },
        border: { color: t.axis },
        ticks: { color: t.ink2, padding: 8, font: { family: t.font, size: 11.5 } },
      },
      extra
    );
  }

  // Draws the latest value at the end of each line (selective direct labels).
  const endLabels = {
    id: "endLabels",
    afterDatasetsDraw(chart, _args, opts) {
      const { ctx } = chart;
      const placed = [];
      chart.data.datasets.forEach((ds, i) => {
        const meta = chart.getDatasetMeta(i);
        const pt = meta.data[meta.data.length - 1];
        if (!pt || meta.hidden) return;
        let y = pt.y;
        // Skip a label that would collide with one already drawn; the legend and tooltip still name it.
        if (placed.some((py) => Math.abs(py - y) < 14)) return;
        placed.push(y);
        ctx.save();
        ctx.font = `600 12px ${opts.font}`;
        ctx.fillStyle = opts.color;
        ctx.textBaseline = "middle";
        ctx.fillText(`${ds.label} ${nf.format(ds.data[ds.data.length - 1])}`, pt.x + 10, y);
        ctx.restore();
      });
    },
  };

  function trendChart(t) {
    const el = document.getElementById("trendChart");
    if (!el) return;
    const tr = data.trend;
    const opts = baseOptions(t);
    opts.layout.padding.right = 84;
    opts.plugins.endLabels = { color: t.ink, font: t.font };
    opts.scales = {
      x: axis(t, { grid: { display: false }, ticks: { color: t.ink2, maxRotation: 0, autoSkipPadding: 16, font: { family: t.font, size: 11.5 } } }),
      y: axis(t, { beginAtZero: true, border: { display: false }, ticks: { color: t.ink2, padding: 8, precision: 0, font: { family: t.font, size: 11.5 } } }),
    };
    const line = (label, values, color, fill) => ({
      label, data: values, borderColor: color, backgroundColor: fill ? withAlpha(color, 0.1) : color,
      fill: fill ? "origin" : false, borderWidth: 2, tension: 0.3, cubicInterpolationMode: "monotone", // never overshoots below zero
      pointRadius: 0, pointHoverRadius: 5, pointHoverBorderWidth: 2, pointHoverBorderColor: t.surface,
      pointHitRadius: 12, pointBackgroundColor: color, borderCapStyle: "round", borderJoinStyle: "round",
    });
    charts.push(new Chart(el, {
      type: "line",
      data: { labels: tr.labels, datasets: [line("起票", tr.created, t.s1, true), line("解決", tr.resolved, t.s2, false)] },
      options: opts,
      plugins: [endLabels, crosshair],
    }));
  }

  // Vertical hairline under the hovered index.
  const crosshair = {
    id: "crosshair",
    afterDraw(chart) {
      const active = chart.tooltip && chart.tooltip.getActiveElements();
      if (!active || !active.length) return;
      const x = active[0].element.x;
      const { top, bottom } = chart.chartArea;
      const ctx = chart.ctx;
      ctx.save();
      ctx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue("--axis").trim();
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, top);
      ctx.lineTo(x, bottom);
      ctx.stroke();
      ctx.restore();
    },
  };

  // Value at the tip of each bar.
  const barValues = {
    id: "barValues",
    afterDatasetsDraw(chart, _args, opts) {
      const { ctx } = chart;
      const horizontal = chart.options.indexAxis === "y";
      const meta = chart.getDatasetMeta(0);
      ctx.save();
      ctx.font = `600 12px ${opts.font}`;
      ctx.fillStyle = opts.color;
      meta.data.forEach((bar, i) => {
        const v = chart.data.datasets[0].data[i];
        if (horizontal) {
          ctx.textBaseline = "middle";
          ctx.textAlign = "left";
          ctx.fillText(nf.format(v), bar.x + 6, bar.y);
        } else {
          ctx.textBaseline = "bottom";
          ctx.textAlign = "center";
          ctx.fillText(nf.format(v), bar.x, bar.y - 4);
        }
      });
      ctx.restore();
    },
  };

  function barDataset(label, values, color, horizontal) {
    return {
      label, data: values, backgroundColor: color, hoverBackgroundColor: color,
      maxBarThickness: 24, barPercentage: 0.7, categoryPercentage: 0.9,
      borderSkipped: "start", // square at the baseline...
      borderRadius: horizontal ? { topRight: 4, bottomRight: 4 } : { topLeft: 4, topRight: 4 }, // ...rounded data end
    };
  }

  function categoryChart(t) {
    const el = document.getElementById("categoryChart");
    if (!el || !data.categories.length) return;
    const opts = baseOptions(t);
    opts.indexAxis = "y";
    opts.interaction = { mode: "nearest", axis: "y", intersect: false };
    opts.layout.padding.right = 40;
    opts.plugins.barValues = { color: t.ink, font: t.font };
    opts.plugins.tooltip.callbacks.label = (ctx) => ` 起票：${nf.format(ctx.parsed.x)}件`;
    opts.scales = {
      x: axis(t, { beginAtZero: true, border: { display: false }, ticks: { color: t.ink2, precision: 0, font: { family: t.font, size: 11.5 } } }),
      y: axis(t, { grid: { display: false }, ticks: { color: t.ink, font: { family: t.font, size: 12.5 } } }),
    };
    charts.push(new Chart(el, {
      type: "bar",
      data: { labels: data.categories.map((c) => c.name), datasets: [barDataset("起票", data.categories.map((c) => c.count), t.s1, true)] },
      options: opts,
      plugins: [barValues],
    }));
  }

  function agingChart(t) {
    const el = document.getElementById("agingChart");
    if (!el) return;
    const opts = baseOptions(t);
    opts.interaction = { mode: "nearest", axis: "x", intersect: false };
    opts.layout.padding.top = 18;
    opts.plugins.barValues = { color: t.ink, font: t.font };
    opts.plugins.tooltip.callbacks.label = (ctx) => ` 未解決：${nf.format(ctx.parsed.y)}件`;
    opts.scales = {
      x: axis(t, { grid: { display: false }, ticks: { color: t.ink2, maxRotation: 0, font: { family: t.font, size: 11 } } }),
      y: { display: false, beginAtZero: true, grace: "10%" },
    };
    charts.push(new Chart(el, {
      type: "bar",
      data: { labels: data.aging.map((a) => a.label), datasets: [barDataset("未解決", data.aging.map((a) => a.count), t.s1, false)] },
      options: opts,
      plugins: [barValues],
    }));
  }

  function render() {
    charts.splice(0).forEach((c) => c.destroy());
    const t = tokens();
    Chart.defaults.font.family = t.font;
    Chart.defaults.color = t.ink2;
    trendChart(t);
    categoryChart(t);
    agingChart(t);
  }

  render();
  window.addEventListener("themechange", render);
})();
