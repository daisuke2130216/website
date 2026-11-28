/* PC用ダッシュボードのグラフ（Chart.js）。スマホ用ページでは読み込まない。
   色は CSS のトークンから読むので、テーマ切替時は作り直す。 */
(function () {
  "use strict";
  const el = document.getElementById("chart-data");
  if (!el || !window.Chart) return;
  const data = JSON.parse(el.textContent);
  const nf1 = new Intl.NumberFormat("ja-JP", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
  const charts = [];

  function tokens() {
    const css = getComputedStyle(document.documentElement);
    const v = (n) => css.getPropertyValue(n).trim();
    return { surface: v("--surface"), ink: v("--ink"), ink2: v("--ink-2"), grid: v("--hairline"), axis: v("--axis"),
             font: v("--font"), slot: (i) => v(`--s${i}`) };
  }
  function alpha(hex, a) {
    const n = parseInt(hex.replace("#", ""), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }

  function options(t, { yTitle, beginAtZero = false, stacked = false, suffix = "" }) {
    return {
      responsive: true, maintainAspectRatio: false, animation: { duration: 300 },
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false }, // 凡例はカードの見出しに HTML で置いている
        tooltip: {
          backgroundColor: t.ink, titleColor: t.surface, bodyColor: t.surface, padding: 10, cornerRadius: 8,
          usePointStyle: true, boxWidth: 8, boxHeight: 8, boxPadding: 4,
          titleFont: { family: t.font, weight: "600" }, bodyFont: { family: t.font },
          filter: (item) => item.parsed.y !== null && !(stacked && item.parsed.y === 0),
          callbacks: { label: (c) => ` ${c.dataset.label}：${suffix === "分" ? c.parsed.y : nf1.format(c.parsed.y)}${suffix}` },
        },
      },
      scales: {
        x: { stacked, grid: { display: false }, border: { color: t.axis },
             ticks: { color: t.ink2, maxRotation: 0, autoSkipPadding: 18, font: { family: t.font, size: 11.5 } } },
        y: { stacked, beginAtZero, grace: beginAtZero ? 0 : "5%", border: { display: false },
             grid: { color: t.grid, drawTicks: false },
             title: { display: !!yTitle, text: yTitle, color: t.ink2, font: { family: t.font, size: 11.5 } },
             ticks: { color: t.ink2, padding: 8, font: { family: t.font, size: 11.5 } } },
      },
    };
  }

  // 目標線（睡眠 7時間）
  const goalLine = {
    id: "goalLine",
    afterDatasetsDraw(chart, _a, opts) {
      if (opts.value == null) return;
      const y = chart.scales.y.getPixelForValue(opts.value);
      const { left, right } = chart.chartArea;
      const ctx = chart.ctx;
      ctx.save();
      ctx.strokeStyle = opts.color; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke();
      // 線と重なっても読めるよう、文字の下に背景色の帯を敷く
      const text = `目標 ${opts.value}時間`;
      ctx.font = `600 11px ${opts.font}`; ctx.textAlign = "left"; ctx.textBaseline = "middle";
      const w = ctx.measureText(text).width;
      ctx.fillStyle = opts.surface; ctx.fillRect(left + 4, y - 9, w + 8, 18);
      ctx.fillStyle = opts.color; ctx.fillText(text, left + 8, y);
      ctx.restore();
    },
  };

  function line(label, values, color, extra) {
    return Object.assign({ label, data: values, borderColor: color, backgroundColor: color, borderWidth: 2,
      pointRadius: 0, pointHoverRadius: 5, pointHoverBorderColor: "#fff", pointHoverBorderWidth: 2,
      tension: 0.3, cubicInterpolationMode: "monotone", spanGaps: true }, extra);
  }

  // 長い期間は日別の棒が細くなりすぎるので、運動は週ごとに合計する
  function weekly(labels, dates, series) {
    const keys = [], index = new Map();
    dates.forEach((d, i) => {
      const day = new Date(d + "T00:00:00");
      const monday = new Date(day); monday.setDate(day.getDate() - ((day.getDay() + 6) % 7));
      const key = `${monday.getMonth() + 1}/${monday.getDate()}週`;
      if (!index.has(key)) { index.set(key, keys.length); keys.push(key); }
      series.forEach((s) => { s._w = s._w || []; const k = index.get(key); s._w[k] = (s._w[k] || 0) + s.minutes[i]; });
    });
    return { labels: keys, series: series.map((s) => ({ ...s, minutes: s._w })) };
  }

  function render() {
    charts.splice(0).forEach((c) => c.destroy());
    const t = tokens();
    Chart.defaults.font.family = t.font;
    const blue = t.slot(1);

    charts.push(new Chart(document.getElementById("chart-weight"), {
      type: "line",
      data: { labels: data.labels, datasets: [
        line("日々の記録", data.weight, alpha(blue, 0.5), { showLine: false, pointRadius: data.labels.length > 120 ? 1.5 : 2.5, pointHoverRadius: 5 }),
        line("7日平均", data.weight_ma7, blue),
      ] },
      options: options(t, { yTitle: "kg", suffix: "kg" }),
    }));

    charts.push(new Chart(document.getElementById("chart-fat"), {
      type: "line",
      data: { labels: data.labels, datasets: [line("体脂肪率", data.body_fat, blue, { pointRadius: data.labels.length > 60 ? 0 : 2 })] },
      options: options(t, { yTitle: "%", suffix: "%" }),
    }));

    // 運動：種類ごとに積み上げ。色は種類に固定（期間によって色が変わらない）
    let ex = { labels: data.labels, series: data.exercise };
    const isWeekly = data.labels.length > 120;
    if (isWeekly) ex = weekly(data.labels, data.dates, data.exercise.map((s) => ({ ...s })));
    const exOpts = options(t, { yTitle: isWeekly ? "分 / 週" : "分", beginAtZero: true, stacked: true, suffix: "分" });
    charts.push(new Chart(document.getElementById("chart-exercise"), {
      type: "bar",
      data: { labels: ex.labels, datasets: ex.series.map((s) => ({
        label: s.label, data: s.minutes, backgroundColor: t.slot(s.slot), borderColor: t.surface,
        borderWidth: { top: 1 }, borderSkipped: "start", maxBarThickness: 24, borderRadius: 2,
        categoryPercentage: 0.85, barPercentage: 0.9,
      })) },
      options: exOpts,
    }));
    const legend = document.getElementById("exercise-legend");
    if (legend) legend.innerHTML = data.exercise.map((s) => `<li><span class="key key-box s${s.slot}"></span>${s.label}</li>`).join("")
      + (isWeekly ? '<li class="subtle">（週ごとの合計）</li>' : "");

    const sleepOpts = options(t, { yTitle: "時間", suffix: "時間" });
    sleepOpts.plugins.goalLine = { value: data.sleep_goal, color: t.ink2, surface: t.surface, font: t.font };
    charts.push(new Chart(document.getElementById("chart-sleep"), {
      type: "line",
      data: { labels: data.labels, datasets: [line("睡眠", data.sleep, blue, { fill: "origin", backgroundColor: alpha(blue, 0.1), pointRadius: data.labels.length > 60 ? 0 : 2 })] },
      options: sleepOpts,
      plugins: [goalLine],
    }));
  }

  render();
  window.addEventListener("themechange", render);
})();
