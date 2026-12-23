import os
import re
import sys
import json
import time
import psycopg2
from psycopg2.extras import Json, RealDictCursor
from google import genai
from google.genai import types
from pydantic import BaseModel
from pathlib import Path
from dotenv import load_dotenv

env_path = Path(__file__).resolve().parent / "database-pg.env"
load_dotenv(dotenv_path=env_path)


MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
BATCH_SIZE = 50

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


class TranslatedItem(BaseModel):
    id: int
    msgstr: str


class BatchTranslationResponse(BaseModel):
    results: list[TranslatedItem]


# 맨 앞에 '%%|'를 추가하여 리터럴 퍼센트(%%)를 먼저 걸러냄
PRINTF_SPEC_RE = re.compile(
    r'%%|%(?:([1-9]\d*)\$)?([-+0 #]*(?:\*|\d+)?(?:\.(?:\*|\d+))?(?:hh|h|ll|l|j|z|t|L)?[diuoxXfFeEgGaAcspn])'
)

def parse_format_specs(text: str) -> list[tuple[int | None, str]]:
    """[(위치번호 또는 None, '%포맷타입'), ...] 형태로 반환 (%%는 제외)"""
    if not text:
        return []
    result = []
    for pos, spec in PRINTF_SPEC_RE.findall(text):
        if not spec:  # '%%'에 매칭된 경우 건너뜀
            continue
        result.append((int(pos) if pos else None, f"%{spec}"))
    return result

def validate_translation(item: dict, translated_msgstr: str) -> tuple[bool, str]:
    if not translated_msgstr or not translated_msgstr.strip():
        return False, "번역 결과가 비어 있음"

    flags = item.get("flags") or []
    is_c_format = "c-format" in flags
    no_c_format = "no-c-format" in flags

    source_text = item.get("msgid_plural") or item.get("msgid") or ""
    src_parsed = parse_format_specs(source_text)

    if is_c_format or (not no_c_format and src_parsed):
        dst_parsed = parse_format_specs(translated_msgstr)

        # 1. 전체 포맷 지정자 개수가 다르면 실패
        if len(src_parsed) != len(dst_parsed):
            return False, f"포맷 개수 불일치: 원문 {len(src_parsed)}개 != 번역 {len(dst_parsed)}개"

        # 원문의 인자 순서별 타입 리스트 (예: ['%s', '%s'])
        src_types = [spec for _, spec in src_parsed]
        # 원문에 이미 위치 지정자가 있는 경우 정규화
        for idx, (pos, spec) in enumerate(src_parsed):
            if pos is not None and 1 <= pos <= len(src_types):
                src_types[pos - 1] = spec

        dst_has_pos = any(pos is not None for pos, _ in dst_parsed)
        dst_all_pos = all(pos is not None for pos, _ in dst_parsed)

        # 2. 번역문에 위치 지정자($)를 썼다면 모든 지정자에 번호를 붙여야 함 (C 표준 규칙)
        if dst_has_pos and not dst_all_pos:
            return False, "위치 지정자($) 혼용 오류: 일부만 %1$s 형태를 사용함"

        if dst_all_pos:
            # 각 위치 번호(1..N)가 원문의 해당 번째 포맷 타입과 일치하는지 검증
            for pos, spec in dst_parsed:
                if pos < 1 or pos > len(src_types):
                    return False, f"잘못된 위치 번호: %{pos}$..."
                if src_types[pos - 1] != spec:
                    return False, f"%{pos}$ 타입 불일치: 원문 {src_types[pos - 1]} != 번역 {spec}"
        else:
            # 위치 지정자가 없으면 순서대로 타입이 일치해야 함
            dst_types = [spec for _, spec in dst_parsed]
            if src_types != dst_types:
                return False, f"포맷 순서/타입 불일치: 원문 {src_types} != 번역 {dst_types}"

    # 끝 줄바꿈(\n) 일치 여부 확인
    if source_text.endswith("\n") and not translated_msgstr.endswith("\n"):
        return False, "끝 줄바꿈(\\n) 누락"
    if not source_text.endswith("\n") and translated_msgstr.endswith("\n"):
        return False, "불필요한 끝 줄바꿈(\\n) 추가"

    return True, "OK"



def fetch_unreviewed_batch(conn, limit: int = BATCH_SIZE, exclude_ids: set[int] | None = None) -> list[dict]:
    exclude_list = list(exclude_ids) if exclude_ids else []
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT
                m.id,
                m.msgctxt,
                m.msgid,
                m.msgid_plural,
                m.msgstr AS current_msgstr,
                MAX(e.previous_msgid) AS previous_msgid,
                COALESCE(
                    jsonb_agg(DISTINCT f_elem) FILTER (WHERE f_elem IS NOT NULL),
                    '[]'::jsonb
                ) AS flags
            FROM po_messages m
            LEFT JOIN po_file_entries e ON m.id = e.message_id
            LEFT JOIN LATERAL jsonb_array_elements_text(COALESCE(e.flags, '[]'::jsonb)) AS f_elem ON TRUE
            WHERE m.msgid != ''
              AND m.is_reviewed = FALSE
              AND NOT (m.id = ANY(%s))
            GROUP BY m.id, m.msgctxt, m.msgid, m.msgid_plural, m.msgstr
            ORDER BY m.id ASC
            LIMIT %s;
        """, (exclude_list, limit))
        return [dict(row) for row in cur.fetchall()]


def count_remaining(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT COUNT(*)
            FROM po_messages
            WHERE msgid != '' AND is_reviewed = FALSE;
        """)
        return cur.fetchone()[0]


def call_gemini_batch(client: genai.Client, batch: list[dict]) -> tuple[dict[int, str], dict]:
    payload_items = []
    for item in batch:
        entry = {
            "id": item["id"],
            "msgid": item["msgid"],
        }
        if item.get("msgctxt"):
            entry["msgctxt"] = item["msgctxt"]
        if item.get("msgid_plural"):
            entry["msgid_plural"] = item["msgid_plural"]
        if item.get("previous_msgid"):
            entry["previous_msgid"] = item["previous_msgid"]
        if item.get("current_msgstr"):
            entry["current_msgstr"] = item["current_msgstr"]
        if item.get("flags"):
            entry["flags"] = item["flags"]
        payload_items.append(entry)

    user_prompt = json.dumps(payload_items, ensure_ascii=False, indent=2)

    config_kwargs = {
        "system_instruction": SYSTEM_PROMPT,
        "temperature": 0.1,
        "response_mime_type": "application/json",
        "response_schema": BatchTranslationResponse,
    }

    thinking_level = os.environ.get("GEMINI_THINKING_LEVEL", "low")
    if "2.5" in MODEL:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    else:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)

    response = client.models.generate_content(
        model=MODEL,
        contents=user_prompt,
        config=types.GenerateContentConfig(**config_kwargs),
    )

    parsed = BatchTranslationResponse.model_validate_json(response.text)
    result_map = {res.id: res.msgstr for res in parsed.results}

    usage = {}
    if response.usage_metadata:
        usage = {
            "prompt": response.usage_metadata.prompt_token_count or 0,
            "output": response.usage_metadata.candidates_token_count or 0,
            "thoughts": response.usage_metadata.thoughts_token_count or 0,
            "total": response.usage_metadata.total_token_count or 0,
        }

    return result_map, usage


def update_database(conn, updates: list[tuple[int, str, bool]]):
    """updates: [(message_id, msgstr, is_plural), ...]"""
    with conn.cursor() as cur:
        for msg_id, msgstr, is_plural in updates:
            if is_plural:
                cur.execute("""
                    UPDATE po_messages
                    SET msgstr = '',
                        msgstr_plural = %s,
                        is_reviewed = TRUE
                    WHERE id = %s;
                """, (Json({"0": msgstr}), msg_id))
            else:
                cur.execute("""
                    UPDATE po_messages
                    SET msgstr = %s,
                        msgstr_plural = NULL,
                        is_reviewed = TRUE
                    WHERE id = %s;
                """, (msgstr, msg_id))
    conn.commit()


def main():
    dry_run = "--dry-run" in sys.argv
    run_once = "--once" in sys.argv

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("Error: GEMINI_API_KEY 환경 변수가 설정되지 않았습니다.")
        sys.exit(1)

    client = genai.Client(api_key=api_key)
    conn = psycopg2.connect()

    skipped_ids: set[int] = set()
    total_updated = 0
    total_tokens = {"prompt": 0, "output": 0, "thoughts": 0, "total": 0}

    try:
        initial_remaining = count_remaining(conn)
        print(f"시작: 미검수 항목 총 {initial_remaining}건 (모델: {MODEL}, 배치 크기: {BATCH_SIZE})")
        if dry_run:
            print("[DRY-RUN 모드] DB를 수정하지 않고 첫 배치 결과만 출력합니다.\n")

        batch_num = 0
        while True:
            batch = fetch_unreviewed_batch(conn, limit=BATCH_SIZE, exclude_ids=skipped_ids)
            if not batch:
                break

            batch_num += 1
            print(f"\n--- [배치 #{batch_num}] {len(batch)}건 요청 중 (ID: {batch[0]['id']} ~ {batch[-1]['id']}) ---")

            try:
                result_map, usage = call_gemini_batch(client, batch)
            except Exception as e:
                print(f"API 호출 실패: {e}")
                print("5초 대기 후 재시도합니다...")
                time.sleep(5)
                continue

            for k in total_tokens:
                total_tokens[k] += usage.get(k, 0)

            print(f"토큰 사용량: 입력={usage.get('prompt', 0)}, 출력={usage.get('output', 0)}, thinking={usage.get('thoughts', 0)}")

            valid_updates = []
            for item in batch:
                msg_id = item["id"]
                if msg_id not in result_map:
                    print(f"  [보류] ID {msg_id}: AI 응답에서 누락됨")
                    skipped_ids.add(msg_id)
                    continue

                translated = result_map[msg_id]
                is_valid, reason = validate_translation(item, translated)

                if not is_valid:
                    print(f"  [보류] ID {msg_id}: 검증 실패 ({reason})")
                    print(f"         원문: {repr(item['msgid'])}")
                    print(f"         번역: {repr(translated)}")
                    skipped_ids.add(msg_id)
                    continue

                is_plural = bool(item.get("msgid_plural"))
                if dry_run:
                    print(f"  [{is_plural}, ID {msg_id}] {repr(item['msgid'])} -> {repr(translated)}")
                else:
                    valid_updates.append((msg_id, translated, is_plural))

            if dry_run:
                print("\n[DRY-RUN 완료] 실제 DB 업데이트는 수행하지 않았습니다.")
                break

            if valid_updates:
                update_database(conn, valid_updates)
                total_updated += len(valid_updates)
                print(f"  -> {len(valid_updates)}건 DB 반영 및 is_reviewed=TRUE 완료 (누적: {total_updated}건)")

            if run_once:
                print("\n[--once 옵션] 1회 배치 실행 후 종료합니다.")
                break
            # API Rate Limit 여유 확보
            time.sleep(1)
    finally:
        conn.close()
        print("\n================ 작업 요약 ================")
        print(f"총 반영 완료: {total_updated}건")
        print(f"검증 보류(is_reviewed=FALSE 유지): {len(skipped_ids)}건")
        if skipped_ids:
            print(f"보류된 message_id 목록: {sorted(skipped_ids)}")
            print(f"누적 토큰: 입력={total_tokens['prompt']:,}, 출력={total_tokens['output']:,}, thinking={total_tokens['thoughts']:,}, 합계={total_tokens['total']:,}")

if __name__ == "__main__":
    main()
