"""
reporter.py – Generate a self-contained HTML report from TestResult objects.

The report is a single .html file (no external dependencies) that contains:
  • A summary banner  –  total / pass / fail / timeout counts + overall status
  • A timing bar chart  –  one bar per test case, coloured by status
  • A filterable, searchable results table
  • Per-row expandable detail sections showing stdout + stderr
"""

from __future__ import annotations

import html
import json
import os
import sys
from datetime import datetime, timezone

from .runner import TestResult


# ── Public API ────────────────────────────────────────────────────────────────

def write_report(results:   list[TestResult],
                 out_path:  str,
                 input_file: str = "",
                 interactions: int = 2,
                 jobs: int = 1,
                 repro_dir: str = "") -> None:
    """
    Render *results* as a self-contained HTML file at *out_path*.

    Parameters
    ----------
    results      : list[TestResult]
    out_path     : str              destination .html path
    input_file   : str              shown in the report header
    interactions : int              shown in the report header
    jobs         : int              shown in the report header
    """
    try:
        with open(out_path, 'w', encoding='utf-8') as fh:
            fh.write(_render(results, input_file, interactions, jobs, repro_dir))
    except OSError as exc:
        print(f"\nERROR: Cannot write HTML report '{out_path}': {exc}\n")
        sys.exit(1)

    print(f"HTML report written to: {out_path}")


# ── Rendering ─────────────────────────────────────────────────────────────────

def _render(results: list[TestResult],
            input_file: str,
            interactions: int,
            jobs: int,
            repro_dir: str = "") -> str:

    total    = len(results)
    passed   = sum(1 for r in results if r.status == "PASS")
    failed   = sum(1 for r in results if r.status == "FAIL")
    timeouts = sum(1 for r in results if r.status == "TIMEOUT")
    errors   = sum(1 for r in results if r.status == "ERROR")
    bad      = failed + timeouts + errors
    overall  = "PASS" if bad == 0 else "FAIL"

    repro_count  = sum(1 for r in results if r.repro_path)
    repro_card   = ""
    if repro_dir:
        repro_card = f"""
    <div class="card card-repro">
      <div class="card-value">{repro_count}</div>
      <div class="card-label">Repro scripts</div>
    </div>"""

    total_time   = sum(r.duration_s for r in results)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    # Build JSON data for the chart (used by inline JS)
    chart_data = json.dumps([
        {"tc": r.index, "dur": round(r.duration_s, 2),
         "status": r.status, "neg": r.is_negative}
        for r in results
    ])

    # Build the rows HTML
    rows_html = "\n".join(_result_row(r) for r in results)

    overall_cls = "overall-pass" if overall == "PASS" else "overall-fail"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>combust – Run Report</title>
<style>
{_CSS}
</style>
</head>
<body>
<div class="page">

  <!-- ── Header ── -->
  <div class="header {overall_cls}">
    <div class="header-title">
      <span class="logo">combust</span>
      <span class="subtitle">Run Report</span>
    </div>
    <div class="header-meta">
      <span>Input: <code>{html.escape(os.path.basename(input_file))}</code></span>
      <span>Interactions: <strong>{interactions}-way</strong></span>
      <span>Jobs: <strong>{jobs}</strong></span>
      <span>Generated: {generated_at}</span>
    </div>
  </div>

  <!-- ── Summary cards ── -->
  <div class="summary">
    <div class="card card-total">
      <div class="card-value">{total}</div>
      <div class="card-label">Total</div>
    </div>
    <div class="card card-pass">
      <div class="card-value">{passed}</div>
      <div class="card-label">Pass</div>
    </div>
    <div class="card card-fail">
      <div class="card-value">{failed}</div>
      <div class="card-label">Fail</div>
    </div>
    <div class="card card-timeout">
      <div class="card-value">{timeouts}</div>
      <div class="card-label">Timeout</div>
    </div>
    <div class="card card-error">
      <div class="card-value">{errors}</div>
      <div class="card-label">Error</div>
    </div>
    <div class="card card-time">
      <div class="card-value">{_fmt_duration(total_time)}</div>
      <div class="card-label">Total time</div>
    </div>
{repro_card}
  </div>

  <!-- ── Chart ── -->
  <div class="section">
    <h2>Duration per test case</h2>
    <div class="chart-wrap">
      <canvas id="chart" height="160"></canvas>
    </div>
    <div class="chart-legend">
      <span class="leg pass">PASS</span>
      <span class="leg fail">FAIL</span>
      <span class="leg timeout">TIMEOUT</span>
      <span class="leg error">ERROR</span>
      <span class="leg neg">negative case</span>
    </div>
  </div>

  <!-- ── Filter bar ── -->
  <div class="section">
    <h2>Results</h2>
    <div class="toolbar">
      <input id="search" type="text" placeholder="Search test cases…" oninput="filterRows()"/>
      <label><input type="checkbox" id="chk-pass"    checked onchange="filterRows()"/> Pass</label>
      <label><input type="checkbox" id="chk-fail"    checked onchange="filterRows()"/> Fail</label>
      <label><input type="checkbox" id="chk-timeout" checked onchange="filterRows()"/> Timeout</label>
      <label><input type="checkbox" id="chk-error"   checked onchange="filterRows()"/> Error</label>
      <label><input type="checkbox" id="chk-neg"     checked onchange="filterRows()"/> Negative</label>
      <button onclick="expandAll()">Expand all</button>
      <button onclick="collapseAll()">Collapse all</button>
    </div>

    <table id="results-table">
      <thead>
        <tr>
          <th>#</th>
          <th>Status</th>
          <th>Type</th>
          <th>Description</th>
          <th>Exit code</th>
          <th>Duration</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
{rows_html}
      </tbody>
    </table>
    <div id="no-match" style="display:none;padding:1rem;color:#666">
      No test cases match the current filter.
    </div>
  </div>

</div><!-- .page -->

<script>
const CHART_DATA = {chart_data};
{_JS}
</script>
</body>
</html>"""


def _result_row(r: TestResult) -> str:
    status_cls = r.status.lower()
    neg_label  = "negative" if r.is_negative else "positive"
    # Strip "Test case: NNN  " prefix to get just the description
    desc = r.header
    for prefix in ("Test case:", ):
        if prefix in desc:
            after = desc.split(prefix, 1)[1].strip()
            # after is "   1  " for positive or "   7  -NEGATIVE ..." for negative
            parts = after.split(None, 1)
            desc  = parts[1].strip() if len(parts) > 1 else ""
            break
    desc_escaped = html.escape(desc) if desc else '<em style="color:#aaa">—</em>'

    stdout_esc = html.escape(str(r.stdout)[-8000:]) if r.stdout else ""
    stderr_esc = html.escape(str(r.stderr)[-8000:]) if r.stderr else ""

    # Repro / datadir info block (shown only when present)
    repro_html = ""
    if r.datadir or r.repro_path:
        datadir_row = (
            f'<tr><td class="ri-label">Preserved datadir</td>'
            f'<td class="ri-val"><code>{html.escape(r.datadir)}</code></td></tr>'
            if r.datadir else ""
        )
        repro_row = (
            f'<tr><td class="ri-label">Repro script</td>'
            f'<td class="ri-val"><code>{html.escape(r.repro_path)}</code>'
            f'  <span class="repro-hint">(bash {html.escape(r.repro_path)})</span></td></tr>'
            if r.repro_path else ""
        )
        repro_html = f"""
              <div class="repro-info">
                <table class="ri-table">{datadir_row}{repro_row}</table>
              </div>"""

    detail_id = f"detail-{r.index}"

    return f"""\
        <tr class="result-row" data-status="{r.status}" data-neg="{str(r.is_negative).lower()}"
            data-header="{html.escape(r.header)}">
          <td class="tc-num">{r.index}</td>
          <td><span class="badge {status_cls}">{r.status}</span></td>
          <td><span class="type-badge {neg_label}">{neg_label}</span></td>
          <td class="desc">{desc_escaped}</td>
          <td class="exit-code">{r.exit_code}</td>
          <td class="duration">{r.duration_s:.2f}s</td>
          <td><button class="toggle-btn" onclick="toggleDetail('{detail_id}', this)">▶ detail</button></td>
        </tr>
        <tr class="detail-row" id="{detail_id}" style="display:none">
          <td colspan="7">
            <div class="detail-inner">
{repro_html}
              <div class="detail-panes">
                <div class="detail-pane">
                  <div class="detail-label">stdout</div>
                  <pre class="output-pre">{stdout_esc if stdout_esc else '<span class="empty">(empty)</span>'}</pre>
                </div>
                <div class="detail-pane">
                  <div class="detail-label">stderr</div>
                  <pre class="output-pre">{stderr_esc if stderr_esc else '<span class="empty">(empty)</span>'}</pre>
                </div>
              </div>
            </div>
          </td>
        </tr>"""


def _fmt_duration(seconds: float) -> str:
    s = int(seconds)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}h {m}m {s}s"
    if m:
        return f"{m}m {s}s"
    return f"{seconds:.1f}s"


# ── CSS ───────────────────────────────────────────────────────────────────────

_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
       background: #f4f6f9; color: #1a1a2e; font-size: 14px; }
.page { max-width: 1300px; margin: 0 auto; padding: 24px 20px; }

/* Header */
.header { border-radius: 10px; padding: 20px 28px; margin-bottom: 20px;
          display: flex; justify-content: space-between; align-items: center;
          flex-wrap: wrap; gap: 12px; }
.overall-pass { background: linear-gradient(135deg, #1a6b3c 0%, #27ae60 100%); color: #fff; }
.overall-fail { background: linear-gradient(135deg, #7b1a1a 0%, #c0392b 100%); color: #fff; }
.logo   { font-size: 1.5rem; font-weight: 700; letter-spacing: -0.5px; }
.subtitle { font-size: 1rem; opacity: .8; margin-left: 10px; }
.header-meta { display: flex; flex-wrap: wrap; gap: 14px; font-size: .85rem; opacity: .9; }
.header-meta code { background: rgba(255,255,255,.2); border-radius: 4px;
                    padding: 2px 6px; font-size: .82rem; }

/* Summary cards */
.summary { display: flex; gap: 14px; flex-wrap: wrap; margin-bottom: 24px; }
.card { background: #fff; border-radius: 10px; padding: 16px 20px; min-width: 100px;
        box-shadow: 0 1px 4px rgba(0,0,0,.08); text-align: center; flex: 1; }
.card-value { font-size: 2rem; font-weight: 700; line-height: 1; }
.card-label { font-size: .75rem; text-transform: uppercase; letter-spacing: .5px;
              color: #666; margin-top: 4px; }
.card-pass    .card-value { color: #27ae60; }
.card-fail    .card-value { color: #c0392b; }
.card-timeout .card-value { color: #e67e22; }
.card-error   .card-value { color: #8e44ad; }
.card-total   .card-value { color: #2980b9; }
.card-time    .card-value { color: #34495e; font-size: 1.4rem; }
.card-repro   .card-value { color: #d35400; }

/* Repro info block inside detail panel */
.repro-info { background: #2a1a0a; padding: 10px 16px;
              border-bottom: 1px solid #444; }
.ri-table   { border-collapse: collapse; width: 100%; }
.ri-label   { color: #e67e22; font-size: .78rem; font-weight: 600;
              padding: 3px 12px 3px 0; white-space: nowrap; }
.ri-val     { color: #ffd580; font-size: .82rem; }
.ri-val code { background: rgba(255,255,255,.08); padding: 1px 6px;
               border-radius: 4px; }
.repro-hint { color: #888; font-size: .75rem; font-style: italic;
              margin-left: 8px; }

/* Section */
.section { background: #fff; border-radius: 10px; padding: 20px 24px;
           margin-bottom: 20px; box-shadow: 0 1px 4px rgba(0,0,0,.08); }
.section h2 { font-size: 1rem; font-weight: 600; margin-bottom: 14px;
              color: #34495e; text-transform: uppercase; letter-spacing: .4px; }

/* Chart */
.chart-wrap { width: 100%; overflow-x: auto; }
#chart { display: block; width: 100%; }
.chart-legend { display: flex; gap: 16px; margin-top: 10px; font-size: .8rem; }
.leg { display: flex; align-items: center; gap: 6px; }
.leg::before { content: ''; display: inline-block; width: 12px; height: 12px;
               border-radius: 3px; }
.leg.pass::before    { background: #27ae60; }
.leg.fail::before    { background: #c0392b; }
.leg.timeout::before { background: #e67e22; }
.leg.error::before   { background: #8e44ad; }
.leg.neg::before     { background: transparent; border: 2px solid #555; }

/* Toolbar */
.toolbar { display: flex; align-items: center; gap: 14px; flex-wrap: wrap;
           margin-bottom: 14px; }
.toolbar input[type=text] { flex: 1; min-width: 200px; padding: 7px 12px;
                             border: 1px solid #ddd; border-radius: 6px;
                             font-size: .9rem; outline: none; }
.toolbar input[type=text]:focus { border-color: #3498db; }
.toolbar label  { display: flex; align-items: center; gap: 5px;
                  font-size: .85rem; cursor: pointer; white-space: nowrap; }
.toolbar button { padding: 6px 12px; border: 1px solid #ddd; border-radius: 6px;
                  background: #fff; cursor: pointer; font-size: .85rem; }
.toolbar button:hover { background: #f0f0f0; }

/* Results table */
#results-table { width: 100%; border-collapse: collapse; font-size: .88rem; }
#results-table th { text-align: left; padding: 8px 12px; border-bottom: 2px solid #e8e8e8;
                    color: #666; text-transform: uppercase; font-size: .75rem;
                    letter-spacing: .4px; }
#results-table td { padding: 9px 12px; border-bottom: 1px solid #f0f0f0;
                    vertical-align: middle; }
.result-row:hover td { background: #fafbff; }
.tc-num    { font-weight: 600; color: #888; width: 50px; }
.exit-code { font-family: monospace; color: #555; }
.duration  { font-family: monospace; color: #666; white-space: nowrap; }
.desc      { color: #555; max-width: 400px; }

/* Badges */
.badge { display: inline-block; padding: 3px 9px; border-radius: 12px;
         font-size: .78rem; font-weight: 600; letter-spacing: .3px; }
.badge.pass    { background: #d4edda; color: #1a6b3c; }
.badge.fail    { background: #f8d7da; color: #7b1a1a; }
.badge.timeout { background: #fdebd0; color: #7d4e00; }
.badge.error   { background: #e8d5f5; color: #5b2c8d; }

.type-badge { display: inline-block; padding: 2px 8px; border-radius: 10px;
              font-size: .75rem; }
.type-badge.positive { background: #eaf4fb; color: #1f618d; }
.type-badge.negative { background: #fef9e7; color: #7d6608; }

/* Detail rows */
.detail-row td { padding: 0; }
.detail-inner { display: flex; flex-direction: column;
                background: #1e1e2e; }
.detail-panes { display: flex; }
.detail-pane  { flex: 1; padding: 14px 16px; overflow: hidden; }
.detail-pane + .detail-pane { border-left: 1px solid #333; }
.detail-label { font-size: .72rem; text-transform: uppercase; letter-spacing: .5px;
                color: #888; margin-bottom: 6px; }
.output-pre   { font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', monospace;
                font-size: .8rem; color: #cdd6f4; white-space: pre-wrap;
                word-break: break-all; max-height: 400px; overflow-y: auto; }
.empty        { color: #555; font-style: italic; }

.toggle-btn { padding: 4px 10px; font-size: .78rem; border: 1px solid #ddd;
              border-radius: 5px; background: #fff; cursor: pointer; white-space: nowrap; }
.toggle-btn:hover { background: #f5f5f5; }
.toggle-btn.open  { background: #eaf4fb; border-color: #3498db; color: #1a5276; }
"""


# ── JavaScript ────────────────────────────────────────────────────────────────

_JS = r"""
// ── Chart ────────────────────────────────────────────────────────────────────
(function() {
  const canvas = document.getElementById('chart');
  if (!canvas || !CHART_DATA.length) return;

  const STATUS_COLOR = {
    PASS:    '#27ae60',
    FAIL:    '#c0392b',
    TIMEOUT: '#e67e22',
    ERROR:   '#8e44ad',
  };
  const BAR_GAP  = 2;
  const MIN_H    = 4;
  const LABEL_H  = 18;
  const CHART_H  = 140;

  function draw() {
    const W = canvas.parentElement.clientWidth || 900;
    canvas.width  = W;
    canvas.height = CHART_H + LABEL_H;
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, W, canvas.height);

    const n      = CHART_DATA.length;
    const barW   = Math.max(1, Math.floor((W - BAR_GAP * (n - 1)) / n));
    const maxDur = Math.max(...CHART_DATA.map(d => d.dur), 1);

    CHART_DATA.forEach((d, i) => {
      const x  = i * (barW + BAR_GAP);
      const hh = Math.max(MIN_H, Math.round((d.dur / maxDur) * CHART_H));
      const y  = CHART_H - hh;

      ctx.fillStyle = STATUS_COLOR[d.status] || '#aaa';
      ctx.globalAlpha = d.neg ? 0.55 : 1.0;
      ctx.fillRect(x, y, barW, hh);

      // Negative border overlay
      if (d.neg) {
        ctx.globalAlpha = 1.0;
        ctx.strokeStyle = '#333';
        ctx.lineWidth   = 1;
        ctx.strokeRect(x + 0.5, y + 0.5, barW - 1, hh - 1);
      }
      ctx.globalAlpha = 1.0;
    });

    // X-axis tick labels (every ~50 test cases or min every 10)
    ctx.fillStyle = '#888';
    ctx.font      = '10px sans-serif';
    ctx.textAlign = 'center';
    const step = CHART_DATA.length > 200 ? 50 : CHART_DATA.length > 50 ? 20 : 10;
    CHART_DATA.forEach((d, i) => {
      if ((d.tc % step === 0) || i === 0 || i === n - 1) {
        const x = i * (barW + BAR_GAP) + barW / 2;
        ctx.fillText(d.tc, x, CHART_H + LABEL_H - 2);
      }
    });
  }

  draw();
  window.addEventListener('resize', draw);
})();

// ── Filter & search ───────────────────────────────────────────────────────────
function filterRows() {
  const q       = document.getElementById('search').value.toLowerCase();
  const chkPass = document.getElementById('chk-pass').checked;
  const chkFail = document.getElementById('chk-fail').checked;
  const chkTO   = document.getElementById('chk-timeout').checked;
  const chkErr  = document.getElementById('chk-error').checked;
  const chkNeg  = document.getElementById('chk-neg').checked;

  const statusMap = { PASS: chkPass, FAIL: chkFail, TIMEOUT: chkTO, ERROR: chkErr };

  let visible = 0;
  document.querySelectorAll('.result-row').forEach(row => {
    const status = row.dataset.status;
    const neg    = row.dataset.neg === 'true';
    const header = row.dataset.header.toLowerCase();

    const statusOk = statusMap[status] ?? true;
    const negOk    = !neg || chkNeg;
    const searchOk = !q || header.includes(q);

    const show = statusOk && negOk && searchOk;
    row.style.display = show ? '' : 'none';

    // Keep detail row visibility consistent with its parent
    const detailId = row.querySelector('.toggle-btn')?.getAttribute('onclick')
                        ?.match(/'([^']+)'/)?.[1];
    if (detailId) {
      const detailRow = document.getElementById(detailId)?.closest('tr');
      if (detailRow) detailRow.style.display = show && detailRow.id ? '' : 'none';
    }
    if (show) visible++;
  });

  document.getElementById('no-match').style.display = visible === 0 ? '' : 'none';
}

// ── Detail toggle ─────────────────────────────────────────────────────────────
function toggleDetail(id, btn) {
  const row = document.getElementById(id).closest('tr');
  const open = row.style.display !== 'none';
  row.style.display = open ? 'none' : '';
  btn.textContent   = open ? '▶ detail' : '▼ detail';
  btn.classList.toggle('open', !open);
}

function expandAll() {
  document.querySelectorAll('.detail-row').forEach(r => {
    const parentRow = r.previousElementSibling;
    if (parentRow && parentRow.style.display !== 'none') {
      r.style.display = '';
    }
  });
  document.querySelectorAll('.toggle-btn').forEach(b => {
    b.textContent = '▼ detail'; b.classList.add('open');
  });
}

function collapseAll() {
  document.querySelectorAll('.detail-row').forEach(r => r.style.display = 'none');
  document.querySelectorAll('.toggle-btn').forEach(b => {
    b.textContent = '▶ detail'; b.classList.remove('open');
  });
}
"""
