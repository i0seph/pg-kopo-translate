import json
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
import psycopg2
from psycopg2.extras import Json, RealDictCursor
from pathlib import Path
from dotenv import load_dotenv

env_path = Path(__file__).resolve().parent / "database-pg.env"
load_dotenv(dotenv_path=env_path)

PORT = 8080

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<title>PO 번역 충돌 해결기</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #f4f6f8; color: #222; margin: 0; padding: 20px; }
  .container { max-width: 960px; margin: 0 auto; background: #fff; padding: 24px 32px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.08); }
  .header { display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #eee; padding-bottom: 14px; margin-bottom: 20px; }
  .header h1 { font-size: 20px; margin: 0; }
  .badge { background: #e3f2fd; color: #1565c0; padding: 6px 12px; border-radius: 20px; font-weight: bold; font-size: 14px; }
  .box { background: #f8f9fa; border: 1px solid #dee2e6; border-radius: 6px; padding: 14px; margin-bottom: 18px; }
  .label { font-size: 12px; font-weight: bold; color: #666; text-transform: uppercase; margin-bottom: 6px; display: block; }
  pre.code { margin: 0; white-space: pre-wrap; word-break: break-all; font-family: "JetBrains Mono", Consolas, monospace; font-size: 14px; line-height: 1.5; background: #fff; padding: 10px; border: 1px solid #e9ecef; border-radius: 4px; }
  .variant-card { border: 2px solid #dee2e6; border-radius: 8px; padding: 14px; margin-bottom: 12px; cursor: pointer; transition: all 0.15s; position: relative; }
  .variant-card:hover { border-color: #90caf9; background: #f8fbff; }
  .variant-card.selected { border-color: #1976d2; background: #e3f2fd44; }
  .variant-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 13px; }
  .file-tags { display: flex; flex-wrap: wrap; gap: 6px; }
  .file-tag { background: #e9ecef; color: #333; padding: 2px 8px; border-radius: 4px; font-size: 12px; }
  .fuzzy-tag { background: #fff3cd; color: #856404; padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: bold; }
  textarea { width: 100%; box-sizing: border-box; font-family: "JetBrains Mono", Consolas, monospace; font-size: 14px; padding: 10px; border: 1px solid #ced4da; border-radius: 6px; line-height: 1.5; resize: vertical; }
  textarea:focus { outline: none; border-color: #1976d2; box-shadow: 0 0 0 3px rgba(25,118,210,0.15); }
  .actions { display: flex; justify-content: space-between; align-items: center; margin-top: 20px; padding-top: 16px; border-top: 1px solid #eee; flex-wrap: wrap; gap: 10px; }
  .nav-group { display: flex; align-items: center; gap: 8px; }
  button { padding: 10px 18px; font-size: 14px; font-weight: bold; border: none; border-radius: 6px; cursor: pointer; }
  .btn-primary { background: #1976d2; color: white; font-size: 15px; padding: 10px 22px; }
  .btn-primary:hover { background: #1565c0; }
  .btn-secondary { background: #e9ecef; color: #495057; }
  .btn-secondary:hover { background: #dee2e6; }
  .shortcut-hint { font-size: 12px; color: #777; margin-left: 6px; }
  .empty-state { text-align: center; padding: 60px 20px; color: #2e7d32; }
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <h1>PO 중복 번역 충돌 해결기</h1>
    <div id="status-badge" class="badge">로딩 중...</div>
  </div>

  <div id="main-content"></div>
</div>

<script>
let conflicts = [];
let currentIndex = 0;

async function loadConflicts() {
  const res = await fetch('/api/conflicts');
  conflicts = await res.json();
  currentIndex = 0;
  render();
}

function escapeHtml(str) {
  if (!str) return '';
  return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function visualizeWhitespace(str) {
  if (!str) return '<span style="color:#999;">(빈 문자열)</span>';
  return escapeHtml(str).replace(/\n/g, '<span style="color:#d32f2f;font-weight:bold;">↵</span>');
}

function render() {
  const badge = document.getElementById('status-badge');
  const container = document.getElementById('main-content');

  if (conflicts.length === 0) {
    badge.textContent = '남은 충돌: 0건';
    container.innerHTML = `<div class="empty-state"><h2>🎉 모든 번역 충돌이 해결되었습니다!</h2><p>이제 <code>pg2po.py</code>를 실행해 최종 PO 파일을 생성할 수 있습니다.</p></div>`;
    return;
  }

  if (currentIndex >= conflicts.length) currentIndex = 0;
  if (currentIndex < 0) currentIndex = conflicts.length - 1;

  const item = conflicts[currentIndex];
  badge.textContent = `남은 충돌: ${conflicts.length}건 (현재 ${currentIndex + 1}번째 | ID: ${item.message_id})`;

  const isPlural = Boolean(item.msgid_plural);

  const groups = [];
  item.variants.forEach(v => {
    const key = isPlural ? JSON.stringify(v.msgstr_plural || {}) : v.msgstr;
    let found = groups.find(g => g.key === key);
    if (!found) {
      found = { key, msgstr: v.msgstr, msgstr_plural: v.msgstr_plural, files: [] };
      groups.push(found);
    }
    found.files.push({ filename: v.filename, flags: v.flags || [], comment: v.comment });
  });

  let html = '';
  if (item.msgctxt) {
    html += `<div class="box"><span class="label">Context (msgctxt)</span><pre class="code">${escapeHtml(item.msgctxt)}</pre></div>`;
  }

  html += `<div class="box">
    <span class="label">원문 (msgid)</span>
    <pre class="code">${visualizeWhitespace(item.msgid)}</pre>
    ${isPlural ? `<span class="label" style="margin-top:10px;">복수 원문 (msgid_plural)</span><pre class="code">${visualizeWhitespace(item.msgid_plural)}</pre>` : ''}
  </div>`;

  html += `<span class="label">후보 번역 선택 (숫자키 1~${groups.length}로 빠른 선택)</span>`;
  groups.forEach((g, idx) => {
    const fileBadges = g.files.map(f => {
      const isFuzzy = f.flags.includes('fuzzy');
      return `<span class="file-tag">${escapeHtml(f.filename)} ${isFuzzy ? '<span class="fuzzy-tag">fuzzy</span>' : ''}</span>`;
    }).join('');

    let previewHtml = '';
    if (isPlural) {
      const entries = Object.entries(g.msgstr_plural || {});
      previewHtml = entries.map(([k, val]) => `<div><strong>[${k}]</strong> <pre class="code" style="margin-top:4px;">${visualizeWhitespace(val)}</pre></div>`).join('');
    } else {
      previewHtml = `<pre class="code">${visualizeWhitespace(g.msgstr)}</pre>`;
    }

    html += `
      <div class="variant-card" id="card-${idx}" onclick="selectVariant(${idx})">
        <div class="variant-header">
          <div><strong>옵션 ${idx + 1}</strong> (${g.files.length}개 파일)</div>
          <div class="file-tags">${fileBadges}</div>
        </div>
        ${previewHtml}
      </div>
    `;
  });

  html += `<div class="box" style="margin-top:18px; background:#fff; border-color:#1976d2;">
    <span class="label" style="color:#1976d2;">최종 확정 번역 (직접 수정 가능)</span>`;
  
  if (isPlural) {
    const keys = Object.keys(item.current_msgstr_plural || groups[0].msgstr_plural || {"0": ""});
    keys.forEach(k => {
      html += `<div style="margin-bottom:8px;">
        <span class="label">msgstr[${k}]</span>
        <textarea id="editor-plural-${k}" rows="3"></textarea>
      </div>`;
    });
  } else {
    html += `<textarea id="editor-single" rows="4"></textarea>`;
  }
  html += `</div>`;

  html += `
    <div class="actions">
      <div class="nav-group">
        <button class="btn-secondary" onclick="prevItem()">← 이전</button>
        <button class="btn-secondary" onclick="nextItem()">다음 (건너뛰기) →</button>
        <span class="shortcut-hint">단축키: <b>←/→</b> 이동 | <b>1~9</b> 선택 | <b>Ctrl+Enter</b> 확정</span>
      </div>
      <button class="btn-primary" onclick="saveResolution()">이 번역으로 확정 (is_reviewed = TRUE)</button>
    </div>
  `;

  container.innerHTML = html;
  window.currentGroups = groups;
  selectVariant(0);
}

function selectVariant(idx) {
  if (!window.currentGroups || !window.currentGroups[idx]) return;
  document.querySelectorAll('.variant-card').forEach(el => el.classList.remove('selected'));
  const card = document.getElementById(`card-${idx}`);
  if (card) card.classList.add('selected');

  const g = window.currentGroups[idx];
  const item = conflicts[currentIndex];
  if (item.msgid_plural) {
    const pluralObj = g.msgstr_plural || {};
    Object.keys(pluralObj).forEach(k => {
      const ta = document.getElementById(`editor-plural-${k}`);
      if (ta) ta.value = pluralObj[k];
    });
  } else {
    const ta = document.getElementById('editor-single');
    if (ta) ta.value = g.msgstr || '';
  }
}

function prevItem() {
  if (conflicts.length === 0) return;
  currentIndex = (currentIndex - 1 + conflicts.length) % conflicts.length;
  render();
}

function nextItem() {
  if (conflicts.length === 0) return;
  currentIndex = (currentIndex + 1) % conflicts.length;
  render();
}

async function saveResolution() {
  const item = conflicts[currentIndex];
  const payload = { message_id: item.message_id };

  if (item.msgid_plural) {
    const pluralData = {};
    document.querySelectorAll('[id^="editor-plural-"]').forEach(ta => {
      const k = ta.id.replace('editor-plural-', '');
      pluralData[k] = ta.value;
    });
    payload.msgstr = '';
    payload.msgstr_plural = pluralData;
  } else {
    payload.msgstr = document.getElementById('editor-single').value;
    payload.msgstr_plural = null;
  }

  const res = await fetch('/api/resolve', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });

  if (res.ok) {
    conflicts.splice(currentIndex, 1);
    if (currentIndex >= conflicts.length) {
      currentIndex = 0;
    }
    render();
  } else {
    alert('저장 중 오류가 발생했습니다.');
  }
}

document.addEventListener('keydown', (e) => {
  const isEditing = document.activeElement.tagName === 'TEXTAREA';
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    e.preventDefault();
    saveResolution();
  } else if (!isEditing && e.key === 'ArrowLeft') {
    e.preventDefault();
    prevItem();
  } else if (!isEditing && e.key === 'ArrowRight') {
    e.preventDefault();
    nextItem();
  } else if (!isEditing && e.key >= '1' && e.key <= '9') {
    const idx = parseInt(e.key, 10) - 1;
    if (window.currentGroups && idx < window.currentGroups.length) {
      selectVariant(idx);
    }
  }
});

loadConflicts();
</script>
</body>
</html>
"""

class ConflictHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/':
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(HTML_PAGE.encode('utf-8'))
        elif self.path == '/api/conflicts':
            data = self.fetch_conflicts()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.end_headers()
            self.wfile.write(json.dumps(data, ensure_ascii=False).encode('utf-8'))
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == '/api/resolve':
            content_length = int(self.headers['Content-Length'])
            post_data = json.loads(self.rfile.read(content_length).decode('utf-8'))
            self.update_message(post_data)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"status": "ok"}')
        else:
            self.send_error(404)

    def fetch_conflicts(self):
        conn = psycopg2.connect()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        try:
            cur.execute("""
                WITH conflict_ids AS (
                    SELECT e.message_id
                    FROM po_file_entries e
                    JOIN po_messages m ON e.message_id = m.id
                    WHERE m.msgid != ''
                      AND m.is_reviewed = FALSE
                      AND (
                          e.original_msgstr != '' 
                          OR (e.original_msgstr_plural IS NOT NULL AND e.original_msgstr_plural != '{}'::jsonb)
                      )
                    GROUP BY e.message_id
                    HAVING COUNT(DISTINCT (
                        e.original_msgstr, 
                        COALESCE(e.original_msgstr_plural::text, '')
                    )) > 1
                )
                SELECT 
                    m.id AS message_id,
                    m.msgctxt,
                    m.msgid,
                    m.msgid_plural,
                    m.msgstr AS current_msgstr,
                    m.msgstr_plural AS current_msgstr_plural,
                    jsonb_agg(
                        jsonb_build_object(
                            'filename', f.filename,
                            'msgstr', e.original_msgstr,
                            'msgstr_plural', e.original_msgstr_plural,
                            'flags', e.flags,
                            'comment', e.comment
                        ) ORDER BY f.filename
                    ) AS variants
                FROM conflict_ids c
                JOIN po_messages m ON c.message_id = m.id
                JOIN po_file_entries e ON m.id = e.message_id
                JOIN po_files f ON e.file_id = f.id
                WHERE e.original_msgstr != '' 
                   OR (e.original_msgstr_plural IS NOT NULL AND e.original_msgstr_plural != '{}'::jsonb)
                GROUP BY m.id, m.msgctxt, m.msgid, m.msgid_plural, m.msgstr, m.msgstr_plural
                ORDER BY m.id ASC;
            """)
            return cur.fetchall()
        finally:
            cur.close()
            conn.close()

    def update_message(self, data):
        conn = psycopg2.connect()
        cur = conn.cursor()
        try:
            msg_id = data['message_id']
            msgstr = data.get('msgstr', '')
            msgstr_plural = data.get('msgstr_plural')
            
            cur.execute("""
                UPDATE po_messages
                SET msgstr = %s,
                    msgstr_plural = %s,
                    is_reviewed = TRUE
                WHERE id = %s;
            """, (
                msgstr,
                Json(msgstr_plural) if msgstr_plural is not None else None,
                msg_id
            ))
            conn.commit()
        finally:
            cur.close()
            conn.close()

    def log_message(self, format, *args):
        pass

if __name__ == "__main__":
    server = HTTPServer(('0.0.0.0', PORT), ConflictHandler)
    url = f"http://127.0.0.1:{PORT}"
    print(f"서버가 시작되었습니다: {url}")
    print("종료하려면 Ctrl+C를 누르세요.")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("서버를 종료합니다.")
        server.server_close()
