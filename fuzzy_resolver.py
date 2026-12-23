import os
import webbrowser
from flask import Flask, jsonify, render_template_string, request
from google import genai
from google.genai import types
import psycopg2
from psycopg2.extras import Json, RealDictCursor
from pydantic import BaseModel
from pathlib import Path
from dotenv import load_dotenv

env_path = Path(__file__).resolve().parent / "database-pg.env"
load_dotenv(dotenv_path=env_path)

PORT = int(os.environ.get("PORT", "8080"))
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
THINKING_LEVEL = os.environ.get("GEMINI_THINKING_LEVEL", "low")

SYSTEM_PROMPT = r"""당신은 PostgreSQL 소스 코드와 도구의 gettext(.po) 메시지를 한국어로 번역하는 전문 번역가입니다.
독자는 현업 DBA와 시스템 엔지니어입니다.
입력으로 여러 개의 번역 대상 항목이 JSON 배열로 주어집니다. 각 항목의 'id'를 정확히 유지하여 번역 결과를 반환하세요.

[문체와 종결]
- 오류·상태·경고 메시지는 명사형으로 간결하게 끝낸다. (~없음, ~함, ~안 됨)
- CLI 도움말에서 행동을 안내할 때만 하십시오체를 쓴다. (예: 자세한 사용법은 "%s --help" 명령으로 살펴보십시오.)
- GUC 설정 설명은 서술어 없이 명사구로 끝낸다.
- 불필요한 한자어 동사 대신 뜻이 정확한 고유어 동사를 우선한다. (확인하다/참조하다 대신 살펴보다 등)
- 이미 굳어진 명사(명령, 설정, 연결 등)는 억지로 바꾸지 않는다.

[번역투 제거]
- 영어 무생물 주어와 존재 구문(~이 있음, ~이 보고됨)을 그대로 옮기지 말고 원인·동작 중심으로 고친다.
- 피동 남용(~되었음)을 피한다.
- 한국어에는 복수형 번역(msgstr_plural)을 두지 않는다. msgid_plural이 함께 오면 복수 문맥을 기준으로 자연스러운 단수형 한국어 문장 하나만 만든다.

[용어 기준]
- 원어 유지: null pointer, record 같은 C·PostgreSQL 고유 타입/개념은 억지로 음차·번역하지 않는다. 한영 병기 괄호도 넣지 않는다.
- build -> 빌드 (버전·서버로 바꾸지 않음)
- duplicate -> 복제
- C include file -> C 헤더 파일
- directory -> 디렉터리 ("비어 있지 않음"처럼 띄어쓰기 준수)
- qualified name -> 정규화된 이름
- private key -> 개인키, public key -> 공개키 (붙여 씀, secret key와 구분)
- connection string -> 연결 문자열
- password -> 비밀번호
- SQL 문법 자리표시자 count -> 개수

[원인 보존]
- 원문의 디버깅 단서를 지우지 않는다.
- 원인과 주체를 뒤집지 않는다.
- 부정·실패 문맥을 정상 상태처럼 읽히게 줄이지 않는다.
- previous_msgid와 current_msgstr가 함께 주어진 경우(fuzzy 항목), 원문이 어떻게 바뀌었는지 파악하여 기존 번역의 톤을 살리되 변경된 원문에 맞게 정확히 수정한다.

[포맷 보존]
- %s, %d, %u, %.*s 같은 printf 자리표시자의 개수·형식을 바꾸지 않는다.
- 한국어 어순에 맞춰 자리표시자의 출현 순서를 바꿀 때는 반드시 원문 출현 순서대로 위치 지정자(%1$s, %2$d 등)를 붙인다. (예: 원문 "%.*s ... %s"의 순서를 바꿀 때 "%s ... %.*s"로 쓰면 안 되며, 반드시 "%2$s ... %1$.*s"로 표기한다.)
- 한 문장 안에서 위치 지정자($)를 하나라도 사용하면, 해당 문장의 모든 자리표시자에 빠짐없이 번호를 붙여야 한다. (나쁜 예: "%u ... %3$s ... %2$u" / 좋은 예: "%1$u ... %3$s ... %2$u")
- 원문의 큰따옴표("...")와 \n 같은 이스케이프 시퀀스를 유지한다.
- \h 시놉시스 자리표시자는 공백 없는 토큰으로 둔다.
- 설명, 주석, 대안 없이 JSON 스키마에 맞춰 id와 최종 번역 문자열(msgstr)만 반환한다.
- %.*s, %*d처럼 너비나 정밀도에 별표(*)가 포함된 포맷 지정자가 하나라도 있는 문장은 절대 인자 순서를 바꾸거나 위치 지정자($)를 쓰지 말고, 원문의 포맷 지정자 출현 순서 그대로 번역한다."""

class TranslationResponse(BaseModel):
    msgstr: str


app = Flask(__name__)
_genai_client = None


def get_genai_client():
    global _genai_client
    if _genai_client is None:
        _genai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _genai_client


def build_thinking_config(model_name):
    lower = model_name.lower()
    if "gemini-2.5" in lower or "gemini-2.0" in lower:
        return types.ThinkingConfig(thinking_budget=0)
    level = THINKING_LEVEL.strip().lower()
    if level == "minimal" and ("gemini-3.8" in lower or "gemini-4" in lower):
        level = "low"
    return types.ThinkingConfig(thinking_level=level)


def extract_usage(response):
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return {
            "input_tokens": None,
            "output_tokens": None,
            "thinking_tokens": None,
            "total_tokens": None,
        }
    input_tokens = getattr(meta, "prompt_token_count", None)
    output_tokens = getattr(meta, "candidates_token_count", None)
    thinking_tokens = getattr(meta, "thoughts_token_count", None)
    total_tokens = getattr(meta, "total_token_count", None)
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "thinking_tokens": thinking_tokens,
        "total_tokens": total_tokens,
    }


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<title>PO Fuzzy 검수기</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #f4f6f8; color: #222; margin: 0; padding: 20px; }
  .container { max-width: 960px; margin: 0 auto; background: #fff; padding: 24px 32px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.08); }
  .header { display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #eee; padding-bottom: 14px; margin-bottom: 20px; gap: 12px; flex-wrap: wrap; }
  .header h1 { font-size: 20px; margin: 0; }
  .badge { background: #fff3cd; color: #856404; padding: 6px 12px; border-radius: 20px; font-weight: bold; font-size: 14px; }
  .box { background: #f8f9fa; border: 1px solid #dee2e6; border-radius: 6px; padding: 14px; margin-bottom: 16px; }
  .box-prev { background: #fffaf0; border-color: #f5d08a; }
  .label { font-size: 12px; font-weight: bold; color: #666; text-transform: uppercase; margin-bottom: 6px; display: block; }
  pre.code { margin: 0; white-space: pre-wrap; word-break: break-all; font-family: "JetBrains Mono", Consolas, monospace; font-size: 14px; line-height: 1.5; background: #fff; padding: 10px; border: 1px solid #e9ecef; border-radius: 4px; }
  .meta-row { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; align-items: center; }
  .tag { background: #e9ecef; color: #333; padding: 2px 8px; border-radius: 4px; font-size: 12px; }
  .tag-flag { background: #e3f2fd; color: #1565c0; font-weight: bold; }
  .tag-obs { background: #f8d7da; color: #842029; font-weight: bold; }
  .comment-note { font-size: 13px; color: #495057; margin-top: 6px; white-space: pre-wrap; }
  textarea { width: 100%; box-sizing: border-box; font-family: "JetBrains Mono", Consolas, monospace; font-size: 14px; padding: 10px; border: 1px solid #ced4da; border-radius: 6px; line-height: 1.5; resize: vertical; }
  textarea:focus { outline: none; border-color: #1976d2; box-shadow: 0 0 0 3px rgba(25,118,210,0.15); }
  .actions { display: flex; justify-content: space-between; align-items: center; margin-top: 20px; padding-top: 16px; border-top: 1px solid #eee; flex-wrap: wrap; gap: 10px; }
  .nav-group { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  button { padding: 10px 18px; font-size: 14px; font-weight: bold; border: none; border-radius: 6px; cursor: pointer; }
  button:disabled { opacity: 0.6; cursor: not-allowed; }
  .btn-primary { background: #1976d2; color: white; font-size: 15px; padding: 10px 22px; }
  .btn-primary:hover:not(:disabled) { background: #1565c0; }
  .btn-ai { background: #6a1b9a; color: white; }
  .btn-ai:hover:not(:disabled) { background: #4a148c; }
  .btn-secondary { background: #e9ecef; color: #495057; }
  .btn-secondary:hover:not(:disabled) { background: #dee2e6; }
  .shortcut-hint { font-size: 12px; color: #777; margin-left: 6px; }
  .ai-status { font-size: 13px; margin-top: 8px; min-height: 18px; color: #4a148c; }
  .ai-status.error { color: #c62828; }
  .empty-state { text-align: center; padding: 60px 20px; color: #2e7d32; }
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <h1>PO Fuzzy 메시지 검수기</h1>
    <div id="status-badge" class="badge">로딩 중...</div>
  </div>
  <div id="main-content"></div>
</div>

<script>
let items = [];
let currentIndex = 0;

async function loadItems() {
  const res = await fetch('/api/fuzzy');
  items = await res.json();
  currentIndex = 0;
  render();
}

function escapeHtml(str) {
  if (!str) return '';
  return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function visualizeWhitespace(str) {
  if (!str) return '<span style="color:#999;">(빈 문자열)</span>';
  return escapeHtml(str).replace(/\n/g, '<span style="color:#d32f2f;font-weight:bold;">↵</span>\n');
}

function formatTokenCount(val) {
  return val === null || val === undefined ? '-' : String(val);
}

function render() {
  const badge = document.getElementById('status-badge');
  const container = document.getElementById('main-content');

  if (items.length === 0) {
    badge.textContent = '남은 fuzzy: 0건';
    container.innerHTML = `<div class="empty-state"><h2>미검수 fuzzy 항목이 없습니다.</h2><p><code>pg2po.py</code>로 내보낼 때 확정된 항목은 <code>fuzzy</code>와 <code>#|</code> 주석이 제거됩니다.</p></div>`;
    return;
  }

  if (currentIndex >= items.length) currentIndex = 0;
  if (currentIndex < 0) currentIndex = items.length - 1;

  const item = items[currentIndex];
  badge.textContent = `남은 fuzzy: ${items.length}건 (현재 ${currentIndex + 1}번째 | ID: ${item.message_id})`;

  const isPlural = Boolean(item.msgid_plural);
  let html = '';

  const entryTags = (item.entries || []).map(e => {
    const flags = (e.flags || []).map(f => `<span class="tag tag-flag">${escapeHtml(f)}</span>`).join('');
    const obs = e.obsolete ? `<span class="tag tag-obs">obsolete</span>` : '';
    return `<span class="tag">${escapeHtml(e.filename)}</span>${flags}${obs}`;
  }).join('');

  const comments = (item.entries || [])
    .filter(e => e.comment || e.tcomment)
    .map(e => {
      const parts = [];
      if (e.comment) parts.push(`# ${e.comment}`);
      if (e.tcomment) parts.push(`#. ${e.tcomment}`);
      return `[${e.filename}]\n${parts.join('\n')}`;
    })
    .join('\n\n');

  html += `<div class="box">
    <span class="label">포함 파일 / 플래그</span>
    <div class="meta-row">${entryTags}</div>
    ${comments ? `<div class="comment-note">${escapeHtml(comments)}</div>` : ''}
  </div>`;

  if (item.msgctxt) {
    html += `<div class="box"><span class="label">Context (msgctxt)</span><pre class="code">${escapeHtml(item.msgctxt)}</pre></div>`;
  }

  if (item.previous_msgctxt || item.previous_msgid || item.previous_msgid_plural) {
    html += `<div class="box box-prev">
      <span class="label">변경 전 원문 (#|)</span>
      ${item.previous_msgctxt ? `<div style="margin-bottom:6px;"><strong>msgctxt</strong><pre class="code">${escapeHtml(item.previous_msgctxt)}</pre></div>` : ''}
      ${item.previous_msgid ? `<pre class="code">${visualizeWhitespace(item.previous_msgid)}</pre>` : ''}
      ${item.previous_msgid_plural ? `<div style="margin-top:8px;"><strong>msgid_plural</strong><pre class="code">${visualizeWhitespace(item.previous_msgid_plural)}</pre></div>` : ''}
    </div>`;
  }

  html += `<div class="box">
    <span class="label">현재 원문 (msgid)</span>
    <pre class="code">${visualizeWhitespace(item.msgid)}</pre>
    ${isPlural ? `<span class="label" style="margin-top:10px;">현재 복수 원문 (msgid_plural)</span><pre class="code">${visualizeWhitespace(item.msgid_plural)}</pre>` : ''}
  </div>`;

  html += `<div class="box" style="background:#fff; border-color:#1976d2;">
    <span class="label" style="color:#1976d2;">번역문 (수정 후 확정)</span>`;

  if (isPlural) {
    const keys = Object.keys(item.msgstr_plural || {"0": ""});
    keys.forEach(k => {
      html += `<div style="margin-bottom:8px;">
        <span class="label">msgstr[${escapeHtml(k)}]</span>
        <textarea id="editor-plural-${escapeHtml(k)}" rows="3"></textarea>
      </div>`;
    });
  } else {
    html += `<textarea id="editor-single" rows="4"></textarea>`;
  }
  html += `<div id="ai-status" class="ai-status"></div>`;
  html += `</div>`;

  html += `
    <div class="actions">
      <div class="nav-group">
        <button class="btn-secondary" onclick="prevItem()">← 이전</button>
        <button class="btn-secondary" onclick="nextItem()">다음 (건너뛰기) →</button>
        <button class="btn-secondary" onclick="resetEditor()">원래 값으로</button>
        <button id="btn-ai" class="btn-ai" onclick="translateWithAI()">AI번역</button>
        <span class="shortcut-hint">단축키: <b>←/→</b> 이동 | <b>Ctrl+Enter</b> 확정</span>
      </div>
      <button class="btn-primary" onclick="saveResolution()">확정 (is_reviewed = TRUE)</button>
    </div>
  `;

  container.innerHTML = html;
  fillEditor(item);
}

function fillEditor(item) {
  if (item.msgid_plural) {
    const pluralObj = item.msgstr_plural || {"0": ""};
    Object.keys(pluralObj).forEach(k => {
      const ta = document.getElementById(`editor-plural-${k}`);
      if (ta) ta.value = pluralObj[k] || '';
    });
  } else {
    const ta = document.getElementById('editor-single');
    if (ta) ta.value = item.msgstr || '';
  }
}

function resetEditor() {
  if (items.length === 0) return;
  fillEditor(items[currentIndex]);
  const statusEl = document.getElementById('ai-status');
  if (statusEl) {
    statusEl.textContent = '';
    statusEl.className = 'ai-status';
  }
}

async function translateWithAI() {
  if (items.length === 0) return;
  const item = items[currentIndex];
  const btn = document.getElementById('btn-ai');
  const statusEl = document.getElementById('ai-status');

  btn.disabled = true;
  statusEl.className = 'ai-status';
  statusEl.textContent = 'AI 번역 요청 중...';

  try {
    const res = await fetch('/translate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        msgid: item.msgid,
        msgid_plural: item.msgid_plural || null
      })
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || 'AI 번역 요청 실패');
    }

    const translated = data.msgstr || '';
    if (item.msgid_plural) {
      const target = document.getElementById('editor-plural-0') || document.querySelector('[id^="editor-plural-"]');
      if (target) target.value = translated;
    } else {
      const ta = document.getElementById('editor-single');
      if (ta) ta.value = translated;
    }

    const usage = data.usage || {};
    statusEl.textContent =
      `AI 번역 반영 완료 | 입력: ${formatTokenCount(usage.input_tokens)} · 출력: ${formatTokenCount(usage.output_tokens)} · thinking: ${formatTokenCount(usage.thinking_tokens)}`;
  } catch (err) {
    statusEl.className = 'ai-status error';
    statusEl.textContent = `오류: ${err.message}`;
  } finally {
    btn.disabled = false;
  }
}

function prevItem() {
  if (items.length === 0) return;
  currentIndex = (currentIndex - 1 + items.length) % items.length;
  render();
}

function nextItem() {
  if (items.length === 0) return;
  currentIndex = (currentIndex + 1) % items.length;
  render();
}

async function saveResolution() {
  if (items.length === 0) return;
  const item = items[currentIndex];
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
    items.splice(currentIndex, 1);
    if (currentIndex >= items.length) {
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
  }
});

loadItems();
</script>
</body>
</html>
"""


@app.get("/")
def index():
    return render_template_string(HTML_PAGE)


@app.get("/api/fuzzy")
def get_fuzzy():
    conn = psycopg2.connect()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    try:
        cur.execute("""
            SELECT
                m.id AS message_id,
                m.msgctxt,
                m.msgid,
                m.msgid_plural,
                m.msgstr,
                m.msgstr_plural,
                MAX(e.previous_msgctxt) AS previous_msgctxt,
                MAX(e.previous_msgid) AS previous_msgid,
                MAX(e.previous_msgid_plural) AS previous_msgid_plural,
                jsonb_agg(
                    jsonb_build_object(
                        'filename', f.filename,
                        'flags', e.flags,
                        'obsolete', e.obsolete,
                        'comment', e.comment,
                        'tcomment', e.tcomment
                    ) ORDER BY f.filename
                ) AS entries
            FROM po_messages m
            JOIN po_file_entries e ON m.id = e.message_id
            JOIN po_files f ON e.file_id = f.id
            WHERE m.msgid != ''
              AND m.is_reviewed = FALSE
              AND e.obsolete = FALSE
              AND COALESCE(e.flags, '[]'::jsonb) @> '["fuzzy"]'::jsonb
            GROUP BY
                m.id, m.msgctxt, m.msgid, m.msgid_plural,
                m.msgstr, m.msgstr_plural
            ORDER BY m.id ASC;
        """)
        return jsonify(cur.fetchall())
    finally:
        cur.close()
        conn.close()


@app.post("/api/resolve")
def resolve_fuzzy():
    data = request.get_json(silent=True) or {}
    msg_id = data.get("message_id")
    if msg_id is None:
        return jsonify({"error": "message_id is required"}), 400

    msgstr = data.get("msgstr", "")
    msgstr_plural = data.get("msgstr_plural")

    conn = psycopg2.connect()
    cur = conn.cursor()
    try:
        cur.execute("""
            UPDATE po_messages
            SET msgstr = %s,
                msgstr_plural = %s,
                is_reviewed = TRUE
            WHERE id = %s;
        """, (
            msgstr,
            Json(msgstr_plural) if msgstr_plural is not None else None,
            msg_id,
        ))
        conn.commit()
        return jsonify({"status": "ok"})
    finally:
        cur.close()
        conn.close()


@app.post("/translate")
def translate():
    payload = request.get_json(silent=True) or {}
    msgid = payload.get("msgid")
    msgid_plural = payload.get("msgid_plural")

    if not isinstance(msgid, str) or not msgid:
        return jsonify({"error": "msgid is required"}), 400
    if msgid_plural is not None and not isinstance(msgid_plural, str):
        return jsonify({"error": "msgid_plural must be a string"}), 400

    parts = [f"msgid: {msgid}"]
    if msgid_plural:
        parts.append(f"msgid_plural: {msgid_plural}")

    try:
        response = get_genai_client().models.generate_content(
            model=MODEL,
            contents="\n".join(parts),
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.1,
                thinking_config=build_thinking_config(MODEL),
                response_mime_type="application/json",
                response_schema=TranslationResponse,
            ),
        )
        parsed = TranslationResponse.model_validate_json(response.text)
        return jsonify({
            "msgstr": parsed.msgstr,
            "usage": extract_usage(response),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 502


if __name__ == "__main__":
    url = f"http://127.0.0.1:{PORT}"
    print(f"서버가 시작되었습니다: {url}")
    if os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        webbrowser.open(url)
    app.run(host="0.0.0.0", port=PORT)
