/* yyy web app v0.1 —— 图表渲染与少量页面交互（原生 JS，无框架） */
(function () {
  'use strict';

  // ---------- 表单联动：选择「自定义新任务」时才显示输入框 ----------
  document.querySelectorAll('[data-toggle-select]').forEach(function (sel) {
    var wrap = document.getElementById(sel.dataset.toggleSelect);
    if (!wrap) return;
    function sync() { wrap.style.display = (sel.value === 'custom') ? '' : 'none'; }
    sel.addEventListener('change', sync);
    sync();
  });

  // ---------- 删除确认（文件名走 data 属性，避免内联 JS 注入） ----------
  document.querySelectorAll('form.js-confirm').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      if (!confirm('确定删除 ' + (f.dataset.name || '这个文件') + '？')) e.preventDefault();
    });
  });

  // ---------- 图表 ----------
  if (typeof echarts === 'undefined') {
    document.querySelectorAll('[data-chart]').forEach(function (el) {
      el.innerHTML = '<p class="empty">图表库未加载，请检查 /static/echarts.min.js</p>';
    });
    return;
  }

  var dark, AXIS, LABEL, SPLIT, BAR, CAL_BG, CAL_BORDER, LEVELS;
  function palette() {
    dark = document.documentElement.getAttribute('data-theme') === 'dark';
    AXIS = '#9aa1ad';
    LABEL = dark ? '#bbb' : '#6b7280';
    SPLIT = dark ? '#454545' : '#eef0f4';
    BAR = '#fc6423';
    CAL_BG = dark ? '#3a3a3a' : '#f1f3f6';
    CAL_BORDER = dark ? '#333' : '#fff';
    LEVELS = dark
      ? ['#3a3a3a', '#5b3a24', '#8a5228', '#b96a22', '#fc6423']
      : ['#ebedf0', '#fde3d4', '#fac9a6', '#fda46b', '#fc6423'];
  }
  palette();

  var HEATMAP_CELL = 11;
  var HEATMAP_LEFT = 42;
  var HEATMAP_RIGHT = 18;

  function isMobileChart() { return window.innerWidth <= 780; }

  // 日历从周一开始（dayLabel.firstDay = 1），按周计算需要多少列
  function weeksInYear(year) {
    var start = new Date(year, 0, 1);
    var days = Math.round((new Date(year + 1, 0, 1) - start) / 86400000);
    return Math.ceil(((start.getDay() + 6) % 7 + days) / 7);
  }

  function heatmapWidth(year) {
    return weeksInYear(year) * HEATMAP_CELL + HEATMAP_LEFT + HEATMAP_RIGHT;
  }

  function heatmapOption(p, mobile) {
    var data = p.data || [];
    var max = 4;
    data.forEach(function (d) { if (d[1] > max) max = d[1]; });
    return {
      tooltip: {
        formatter: function (o) { return o.value[0] + '：' + o.value[1] + ' 小时'; }
      },
      visualMap: {
        min: 0, max: max, calculable: true, orient: 'horizontal',
        left: 'center', bottom: 0, itemWidth: 12, itemHeight: 12,
        inRange: { color: LEVELS }
      },
      calendar: {
        range: String(p.year),
        cellSize: mobile ? [HEATMAP_CELL, 14] : ['auto', 14],
        left: HEATMAP_LEFT, right: HEATMAP_RIGHT, top: 26, bottom: 42,
        itemStyle: { color: CAL_BG, borderWidth: 2, borderColor: CAL_BORDER },
        splitLine: { show: false },
        yearLabel: { show: false },
        dayLabel: { firstDay: 1, nameMap: 'cn', color: AXIS },
        monthLabel: { nameMap: 'cn', color: LABEL }
      },
      series: [{ type: 'heatmap', coordinateSystem: 'calendar', data: data }]
    };
  }

  function trendOption(p, mobile) {
    var dates = p.dates || [];
    var hours = p.hours || [];
    if (mobile && dates.length > 14) {
      dates = dates.slice(-14);
      hours = hours.slice(-14);
    }
    var label = { interval: mobile ? 2 : 4, color: AXIS, hideOverlap: true };
    if (mobile) {
      label.formatter = function (v) { return v.slice(5); };
    }
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 44, right: 18, top: 24, bottom: 34 },
      xAxis: { type: 'category', data: dates, axisLabel: label },
      yAxis: { type: 'value', name: 'h', splitLine: { lineStyle: { color: SPLIT } } },
      series: [{
        type: 'bar', data: hours, barMaxWidth: mobile ? 20 : 14,
        itemStyle: { color: BAR, borderRadius: [3, 3, 0, 0] }
      }]
    };
  }

  // ---------- 甘特图：按天为列的飞书式时间轴（原生 DOM，不依赖图表库） ----------
  // 每天占固定宽度，横向滚动即可长期查看；月份/日号双层表头、周末底色、今日线、
  // 左侧固定任务名列。颜色走 CSS 变量，深浅主题自动适配。
  var DAY_W = 36;    // 每天的像素宽度
  var ROW_H = 36;    // 每行的像素高度
  var LABEL_W = 180; // 左侧任务名列宽

  function pad2(n) { return n < 10 ? '0' + n : '' + n; }

  function parseDay(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || '');
    return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])) : null;
  }

  function fmtDay(d) {
    return d.getUTCFullYear() + '-' + pad2(d.getUTCMonth() + 1) + '-' + pad2(d.getUTCDate());
  }

  function dayDiff(a, b) { return Math.round((a - b) / 86400000); }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function renderGantt(el, payload) {
    // 今天（按本地日历归一到 UTC 的 00:00，避免时区错位）
    var now = new Date();
    var today = new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()));

    // 终点按状态推导：进行中画到今天（每天自动延长），已完成画到完成日，计划中只占开始日
    var tasks = (payload.tasks || []).map(function (t) {
      var start = parseDay(t.start);
      var end = start;
      if (t.status === 'done') {
        var done = parseDay(t.completed);
        end = done && done > start ? done : start;
      } else if (t.status === 'doing') {
        end = today > start ? today : start;
      }
      return { name: t.name, status: t.status, start: start, end: end };
    }).filter(function (t) { return t.start; });
    tasks.sort(function (a, b) { return a.start - b.start; });

    if (!tasks.length) {
      el.innerHTML = '<p class="empty">还没有任务。</p>';
      return;
    }

    // 日期范围：覆盖所有任务与今天，前后各留余量，收尾到整周
    var min = tasks[0].start, max = tasks[0].end;
    tasks.forEach(function (t) {
      if (t.start < min) min = t.start;
      if (t.end > max) max = t.end;
    });
    if (today < min) min = today;
    if (today > max) max = today;
    var base = new Date(+min - 2 * 86400000);
    var n = Math.max(14, dayDiff(max, base) + 5);
    n = Math.ceil(n / 7) * 7;

    // 表头：按自然月分组的月份 + 每一天的日号
    var months = [], i = 0;
    while (i < n) {
      var d = new Date(+base + i * 86400000);
      var key = d.getUTCFullYear() + '-' + d.getUTCMonth();
      var j = i;
      while (j < n) {
        var dj = new Date(+base + j * 86400000);
        if (dj.getUTCFullYear() + '-' + dj.getUTCMonth() !== key) break;
        j++;
      }
      months.push({ label: d.getUTCFullYear() + '年' + (d.getUTCMonth() + 1) + '月', span: j - i });
      i = j;
    }
    var monthsHtml = months.map(function (m) {
      return '<div class="gantt-month" style="width:' + (m.span * DAY_W) + 'px">' + esc(m.label) + '</div>';
    }).join('');

    var daysHtml = '', bgHtml = '';
    for (i = 0; i < n; i++) {
      var dd = new Date(+base + i * 86400000);
      var wd = dd.getUTCDay();
      var weekend = (wd === 0 || wd === 6);
      daysHtml += '<div class="gantt-day' + (weekend ? ' weekend' : '') + (i === dayDiff(today, base) ? ' today' : '') +
        '" style="width:' + DAY_W + 'px">' + dd.getUTCDate() + '</div>';
      bgHtml += '<div class="gantt-col' + (weekend ? ' weekend' : '') +
        '" style="left:' + (i * DAY_W) + 'px;width:' + DAY_W + 'px"></div>';
    }

    var todayIdx = dayDiff(today, base);
    var todayLine = (todayIdx >= 0 && todayIdx < n)
      ? '<div class="gantt-today-line" style="left:' + (todayIdx * DAY_W + DAY_W / 2) + 'px"></div>' : '';

    var statusText = { todo: '计划中', doing: '进行中', done: '已完成' };
    var labelsHtml = '', barsHtml = '';
    tasks.forEach(function (t, idx) {
      labelsHtml += '<div class="gantt-rowlabel" title="' + esc(t.name) + '">' + esc(t.name) + '</div>';
      var s = dayDiff(t.start, base), e = dayDiff(t.end, base);
      var span = t.status === 'doing'
        ? fmtDay(t.start) + ' ~ 今天（进行中）'
        : fmtDay(t.start) + ' ~ ' + fmtDay(t.end);
      var tip = t.name + '\n' + span +
                '\n状态：' + (statusText[t.status] || t.status || '—');
      barsHtml += '<div class="gantt-bar ' + esc(t.status || 'todo') + '" title="' + esc(tip) +
        '" style="left:' + (s * DAY_W + 3) + 'px;width:' + ((e - s + 1) * DAY_W - 6) +
        'px;top:' + (idx * ROW_H + (ROW_H - 22) / 2) + 'px"><span>' + esc(t.name) + '</span></div>';
    });

    el.classList.add('gantt-scroll');
    el.innerHTML =
      '<div class="gantt-inner" style="width:' + (LABEL_W + n * DAY_W) + 'px">' +
        '<div class="gantt-head">' +
          '<div class="gantt-corner">任务</div>' +
          '<div class="gantt-cal">' +
            '<div class="gantt-months">' + monthsHtml + '</div>' +
            '<div class="gantt-days">' + daysHtml + '</div>' +
          '</div>' +
        '</div>' +
        '<div class="gantt-body">' +
          '<div class="gantt-labels">' + labelsHtml + '</div>' +
          '<div class="gantt-timeline" style="width:' + (n * DAY_W) + 'px;height:' + (tasks.length * ROW_H) + 'px">' +
            '<div class="gantt-bg">' + bgHtml + '</div>' +
            '<div class="gantt-rowlines"></div>' +
            todayLine + barsHtml +
          '</div>' +
        '</div>' +
      '</div>';
  }

  var builders = { heatmap: heatmapOption, trend: trendOption };
  var charts = [];

  function applyHeatmapWidth(c) {
    if (c.kind !== 'heatmap') return;
    c.el.style.width = c.mobile ? heatmapWidth(c.payload.year) + 'px' : '';
  }

  function scrollHeatmapToEnd(c) {
    if (c.kind !== 'heatmap' || !c.mobile) return;
    setTimeout(function () {
      var box = c.el.parentElement;
      if (box && box.classList.contains('chart-scroll')) {
        box.scrollLeft = box.scrollWidth - box.clientWidth;
      }
    }, 0);
  }

  document.querySelectorAll('[data-chart]').forEach(function (el) {
    var kind = el.dataset.chart;
    var payload = {};
    try { payload = JSON.parse(el.dataset.payload || '{}'); } catch (e) { payload = {}; }
    if (kind === 'gantt') { renderGantt(el, payload); return; }
    if (!builders[kind]) return;
    var c = { el: el, kind: kind, payload: payload, mobile: isMobileChart() };
    applyHeatmapWidth(c);
    c.chart = echarts.init(el);
    charts.push(c);
    c.chart.setOption(builders[kind](payload, c.mobile));
    scrollHeatmapToEnd(c);
  });

  var resizeTimer = null;
  window.addEventListener('resize', function () {
    if (resizeTimer) clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      var mobile = isMobileChart();
      var crossed = charts.some(function (c) { return c.mobile !== mobile; });
      charts.forEach(function (c) {
        c.mobile = mobile;
        applyHeatmapWidth(c);
        if (crossed) c.chart.setOption(builders[c.kind](c.payload, mobile), true);
        c.chart.resize();
      });
      if (crossed) charts.forEach(scrollHeatmapToEnd);
    }, 150);
  });
  // 主题切换后按新配色重绘
  window.addEventListener('themechange', function () {
    palette();
    charts.forEach(function (c) {
      c.chart.setOption(builders[c.kind](c.payload, c.mobile), true);
    });
  });
})();
