/* PC用ダッシュボードのグラフ（Chart.js）。スマホ用ページでは読み込まない。
   色は CSS のトークンから読むので、テーマ切替時は作り直す。
   単位の違う量は1つのグラフに重ねない（体重・体脂肪率・エクササイズ・歩数・睡眠を別々に描く）。 */
(function () {
  "use strict";
  const el = document.getElementById("chart-data");
  if (!el || !window.Chart) return;
  const data = JSON.parse(el.textContent);
  const nf = (digits) => new Intl.NumberFormat("ja-JP", { maximumFractionDigits: digits, minimumFractionDigits: digits });
  const charts = [];
  // 期間が長いと日別の棒が細くなりすぎるので、棒グラフは週ごとにまとめる
  const WEEKLY = data.labels.length > 120;

  function tokens() {
    const css = getComputedStyle(document.documentElement);
    const v = (n) => css.getPropertyValue(n).trim();
    return { surface: v("--surface"), ink: v("--ink"), ink2: v("--ink-2"), grid: v("--hairline"), axis: v("--axis"),
             font: v("--font"), slot: (i) => v(i === 0 ? "--axis" : `--s${i}`) };
  }
  function alpha(hex, a) {
    const n = parseInt(hex.replace("#", ""), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }

  // 週（月曜はじまり）ごとに 1日あたりの平均にまとめる。記録の無い日は平均に入れない
  function weekly(values) {
    const labels = [], sums = [], counts = [];
    data.dates.forEach((d, i) => {
      const day = new Date(d + "T00:00:00");
      const monday = new Date(day); monday.setDate(day.getDate() - ((day.getDay() + 6) % 7));
      const label = `${monday.getMonth() + 1}/${monday.getDate()}週`;
      if (labels[labels.length - 1] !== label) { labels.push(label); sums.push(0); counts.push(0); }
      const v = values[i];
      if (v !== null && v !== undefined) { sums[sums.length - 1] += v; counts[counts.length - 1] += 1; }
    });
    return { labels, values: sums.map((s, i) => (counts[i] ? s / counts[i] : null)) };
  }
  function series(values) { return WEEKLY ? weekly(values) : { labels: data.labels, values }; }

  function options(t, { yTitle, beginAtZero = false, stacked = false, unit = "", digits = 1 }) {
    const fmt = nf(digits);
    return {
      responsive: true, maintainAspectRatio: false, animation: { duration: 300 },
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false }, // 凡例はカードの見出しに HTML で置いている
        tooltip: {
          backgroundColor: t.ink, titleColor: t.surface, bodyColor: t.surface, footerColor: t.surface, padding: 10, cornerRadius: 8,
          usePointStyle: true, boxWidth: 8, boxHeight: 8, boxPadding: 4,
          titleFont: { family: t.font, weight: "600" }, bodyFont: { family: t.font }, footerFont: { family: t.font, weight: "600" },
          filter: (item) => item.parsed.y !== null && !(stacked && !item.parsed.y),
          callbacks: { label: (c) => ` ${c.dataset.label}：${fmt.format(c.parsed.y)}${unit}` },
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

  // 目標線（睡眠 7時間）。線と重なっても読めるよう、文字の下に背景色の帯を敷く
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
  function bars(label, values, color) {
    return { label, data: values, backgroundColor: color, borderSkipped: "start", maxBarThickness: 24,
             borderRadius: { topLeft: 3, topRight: 3 }, categoryPercentage: 0.85, barPercentage: 0.9 };
  }

  function render() {
    charts.splice(0).forEach((c) => c.destroy());
    const t = tokens();
    Chart.defaults.font.family = t.font;
    const blue = t.slot(1);
    const dense = data.labels.length > 60;

    charts.push(new Chart(document.getElementById("chart-weight"), {
      type: "line",
      data: { labels: data.labels, datasets: [
        line("日々の記録", data.weight, alpha(blue, 0.5), { showLine: false, pointRadius: data.labels.length > 120 ? 1.5 : 2.5 }),
        line("7日平均", data.weight_ma7, blue),
      ] },
      options: options(t, { yTitle: "kg", unit: "kg" }),
    }));

    charts.push(new Chart(document.getElementById("chart-fat"), {
      type: "line",
      data: { labels: data.labels, datasets: [line("体脂肪率", data.body_fat, blue, { pointRadius: dense ? 0 : 2 })] },
      options: options(t, { yTitle: "%", unit: "%" }),
    }));

    const ex = series(data.exercise_min);
    charts.push(new Chart(document.getElementById("chart-exercise"), {
      type: "bar",
      data: { labels: ex.labels, datasets: [bars("エクササイズ", ex.values, blue)] },
      options: options(t, { yTitle: "分", beginAtZero: true, unit: "分", digits: 0 }),
    }));

    const st = series(data.steps);
    charts.push(new Chart(document.getElementById("chart-steps"), {
      type: "bar",
      data: { labels: st.labels, datasets: [bars("歩数", st.values, blue)] },
      options: options(t, { yTitle: "歩", beginAtZero: true, unit: "歩", digits: 0 }),
    }));

    // 睡眠：コア・深い・REM を積み上げ、合計はツールチップの末尾に出す
    const parts = data.sleep_parts.map((p) => ({ ...p, s: series(p.values) }));
    const total = series(data.sleep);
    const sleepOpts = options(t, { yTitle: "時間", beginAtZero: true, stacked: true, unit: "時間", digits: 2 });
    sleepOpts.plugins.goalLine = { value: data.sleep_goal, color: t.ink2, surface: t.surface, font: t.font };
    sleepOpts.plugins.tooltip.callbacks.footer = (items) => {
      const v = items.length ? total.values[items[0].dataIndex] : null;
      return v == null ? "" : `合計：${nf(2).format(v)}時間`;
    };
    charts.push(new Chart(document.getElementById("chart-sleep"), {
      type: "bar",
      data: { labels: total.labels, datasets: parts.map((p) => ({
        ...bars(p.label, p.s.values, t.slot(p.slot)), borderRadius: 0, borderColor: t.surface, borderWidth: { top: 1 } })) },
      options: sleepOpts,
      plugins: [goalLine],
    }));

    // 週ごとにまとめたときは、見出しの単位表示を変える
    const set = (sel, text) => document.querySelectorAll(sel).forEach((n) => { n.textContent = text; });
    set("[data-unit-exercise]", WEEKLY ? "分 / 日（週平均）" : "分 / 日");
    set("[data-unit-steps]", WEEKLY ? "歩 / 日（週平均）" : "歩 / 日");
    set("[data-unit-sleep]", WEEKLY ? "（週平均）" : "");
  }

  render();
  window.addEventListener("themechange", render);
})();
