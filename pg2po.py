import sys
import os
import csv
import json
import polib
import psycopg2
from pathlib import Path
from dotenv import load_dotenv

env_path = Path(__file__).resolve().parent / "database-pg.env"
load_dotenv(dotenv_path=env_path)

def generate_conflict_report(output_csv="translation_conflicts.csv"):
    """여러 PO 파일 간에 서로 다르게 번역된 msgid 충돌 목록을 추출합니다."""
    conn = psycopg2.connect()
    cur = conn.cursor()

    try:
        # 비어있지 않은 번역(original_msgstr 또는 original_msgstr_plural)이 2가지 이상 다른 경우 조회
        query = """
            WITH conflict_messages AS (
                SELECT 
                    e.message_id
                FROM po_file_entries e
                WHERE e.original_msgstr != '' 
                   OR (e.original_msgstr_plural IS NOT NULL AND e.original_msgstr_plural != '{}'::jsonb)
                GROUP BY e.message_id
                HAVING COUNT(DISTINCT (e.original_msgstr, COALESCE(e.original_msgstr_plural::text, ''))) > 1
            )
            SELECT 
                m.id AS message_id,
                m.msgctxt,
                m.msgid,
                m.msgid_plural,
                m.msgstr AS current_db_msgstr,
                m.msgstr_plural AS current_db_msgstr_plural,
                f.filename,
                e.original_msgstr,
                e.original_msgstr_plural
            FROM conflict_messages cm
            JOIN po_messages m ON cm.message_id = m.id
            JOIN po_file_entries e ON m.id = e.message_id
            JOIN po_files f ON e.file_id = f.id
            ORDER BY m.id ASC, f.filename ASC;
        """
        cur.execute(query)
        rows = cur.fetchall()

        if not rows:
            print("충돌 내역 없음: 모든 파일의 중복 msgid 번역이 일치합니다.")
            return

        # CSV 파일로 리포트 저장
        with open(output_csv, mode="w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow([
                "message_id", "msgctxt", "msgid", "msgid_plural", 
                "filename", "file_original_msgstr", "file_original_msgstr_plural",
                "current_integrated_msgstr", "current_integrated_msgstr_plural"
            ])
            for row in rows:
                (msg_id, msgctxt, msgid, msgid_plural, 
                 cur_msgstr, cur_plural, filename, orig_msgstr, orig_plural) = row
                
                writer.writerow([
                    msg_id,
                    msgctxt,
                    msgid,
                    msgid_plural,
                    filename,
                    orig_msgstr,
                    json.dumps(orig_plural, ensure_ascii=False) if orig_plural else "",
                    cur_msgstr,
                    json.dumps(cur_plural, ensure_ascii=False) if cur_plural else ""
                ])

        # 콘솔 요약 출력
        unique_msg_ids = len(set(r[0] for r in rows))
        print(f"총 {unique_msg_ids}개의 msgid에서 번역 충돌이 발견되었습니다.")
        print(f"상세 리포트가 '{output_csv}' 파일로 저장되었습니다.\n")

        current_id = None
        for row in rows:
            msg_id, msgctxt, msgid, _, cur_msgstr, _, filename, orig_msgstr, _ = row
            if msg_id != current_id:
                current_id = msg_id
                ctx_str = f"[{msgctxt}] " if msgctxt else ""
                print(f"--- [ID: {msg_id}] {ctx_str}msgid: {repr(msgid)} (현재 통합본: {repr(cur_msgstr)}) ---")
            print(f"  * {filename}: {repr(orig_msgstr)}")

    except Exception as e:
        print(f"리포트 생성 중 오류 발생: {e}")
    finally:
        cur.close()
        conn.close()

def export_pg_to_po(filepath):
    """DB에 저장된 통합 번역본을 바탕으로 new-<pofilename>을 생성합니다."""
    filename = os.path.basename(filepath)
    dirname = os.path.dirname(filepath)
    out_filepath = os.path.join(dirname, f"new-{filename}")

    conn = psycopg2.connect()
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT id, header, metadata, metadata_is_fuzzy, wrapwidth, encoding
            FROM po_files
            WHERE filename = %s;
        """, (filename,))
        file_row = cur.fetchone()

        if not file_row:
            print(f"Error: DB에 '{filename}' 정보가 존재하지 않습니다.")
            sys.exit(1)

        file_id, header, metadata, metadata_is_fuzzy, wrapwidth, encoding = file_row

        new_po = polib.POFile(
            wrapwidth=wrapwidth,
            encoding=encoding,
            check_for_duplicates=False
        )
        new_po.header = header or ''
        new_po.metadata = metadata or {}
        new_po.metadata_is_fuzzy = True if metadata_is_fuzzy else False

        # m.is_reviewed 컬럼을 함께 SELECT 합니다.
        cur.execute("""
            SELECT 
                m.msgctxt, m.msgid, m.msgid_plural, m.msgstr, m.msgstr_plural, m.is_reviewed,
                e.comment, e.tcomment, e.occurrences, e.flags, e.obsolete,
                e.previous_msgctxt, e.previous_msgid, e.previous_msgid_plural
            FROM po_file_entries e
            JOIN po_messages m ON e.message_id = m.id
            WHERE e.file_id = %s
            ORDER BY e.entry_order ASC;
        """, (file_id,))

        rows = cur.fetchall()

        for row in rows:
            (msgctxt, msgid, msgid_plural, msgstr, msgstr_plural, is_reviewed,
             comment, tcomment, occurrences, flags, obsolete,
             prev_msgctxt, prev_msgid, prev_msgid_plural) = row

            entry_flags = list(flags) if flags else []

            # 검수 완료(is_reviewed = True)된 항목 처리
            if is_reviewed:
                # 1. 'fuzzy' 플래그 제거
                entry_flags = [f for f in entry_flags if f != 'fuzzy']
                # 2. '#|' 형태의 이전 원문 주석 데이터 초기화
                prev_msgctxt = None
                prev_msgid = None
                prev_msgid_plural = None

            entry = polib.POEntry(
                msgctxt=msgctxt if msgctxt != '' else None,
                msgid=msgid,
                msgid_plural=msgid_plural if msgid_plural != '' else '',
                msgstr=msgstr or '',
                comment=comment or '',
                tcomment=tcomment or '',
                occurrences=[tuple(occ) for occ in occurrences] if occurrences else [],
                flags=entry_flags,
                obsolete=obsolete,
                previous_msgctxt=prev_msgctxt,
                previous_msgid=prev_msgid,
                previous_msgid_plural=prev_msgid_plural
            )

            if msgstr_plural:
                entry.msgstr_plural = {int(k): v for k, v in msgstr_plural.items()}

            new_po.append(entry)

        new_po.save(out_filepath)
        print(f"성공: '{out_filepath}' (총 {len(new_po)}개 항목) 생성 완료.")

    except Exception as e:
        print(f"오류 발생: {e}")
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("사용법:")
        print("  1) PO 파일 생성: python pg2po.py <pofilename>")
        print("  2) 충돌 리포트 추출: python pg2po.py --report [출력파일명.csv]")
        sys.exit(1)

    if sys.argv[1] == "--report":
        out_csv = sys.argv[2] if len(sys.argv) >= 3 else "translation_conflicts.csv"
        generate_conflict_report(out_csv)
    else:
        export_pg_to_po(sys.argv[1])
