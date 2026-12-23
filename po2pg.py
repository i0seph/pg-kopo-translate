import sys
import os
import polib
import psycopg2
from psycopg2.extras import Json
from pathlib import Path
from dotenv import load_dotenv

env_path = Path(__file__).resolve().parent / "database-pg.env"
load_dotenv(dotenv_path=env_path)

def import_po_to_pg(filepath):
    if not os.path.exists(filepath):
        print(f"Error: 파일을 찾을 수 없습니다 -> {filepath}")
        sys.exit(1)

    filename = os.path.basename(filepath)
    po = polib.pofile(filepath)

    conn = psycopg2.connect()
    cur = conn.cursor()

    try:
        is_fuzzy = True if po.metadata_is_fuzzy else False
        cur.execute("""
            INSERT INTO po_files (filename, header, metadata, metadata_is_fuzzy, wrapwidth, encoding, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (filename) DO UPDATE SET
                header = EXCLUDED.header,
                metadata = EXCLUDED.metadata,
                metadata_is_fuzzy = EXCLUDED.metadata_is_fuzzy,
                wrapwidth = EXCLUDED.wrapwidth,
                encoding = EXCLUDED.encoding,
                updated_at = CURRENT_TIMESTAMP
            RETURNING id;
        """, (filename, po.header, Json(po.metadata), is_fuzzy, po.wrapwidth, po.encoding))
        file_id = cur.fetchone()[0]

        cur.execute("DELETE FROM po_file_entries WHERE file_id = %s;", (file_id,))

        for idx, entry in enumerate(po):
            msgctxt = entry.msgctxt or ''
            msgid = entry.msgid
            msgid_plural = entry.msgid_plural or ''
            msgstr = entry.msgstr or ''
            msgstr_plural = {str(k): v for k, v in entry.msgstr_plural.items()} if entry.msgstr_plural else None

            # 1. 통합 메시지 테이블(po_messages)에 적재
            cur.execute("""
                INSERT INTO po_messages (msgctxt, msgid, msgid_plural, msgstr, msgstr_plural)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (msgctxt, msgid, msgid_plural) DO UPDATE SET
                    msgstr = CASE 
                        WHEN po_messages.msgstr = '' THEN EXCLUDED.msgstr 
                        ELSE po_messages.msgstr 
                    END,
                    msgstr_plural = CASE 
                        WHEN po_messages.msgstr_plural IS NULL OR po_messages.msgstr_plural = '{}'::jsonb THEN EXCLUDED.msgstr_plural 
                        ELSE po_messages.msgstr_plural 
                    END
                RETURNING id;
            """, (msgctxt, msgid, msgid_plural, msgstr, Json(msgstr_plural) if msgstr_plural is not None else None))
            message_id = cur.fetchone()[0]

            # 2. 파일별 엔트리 및 '해당 파일의 원본 번역(original_msgstr)' 저장
            is_obsolete = True if entry.obsolete else False
            cur.execute("""
                INSERT INTO po_file_entries (
                    file_id, message_id, entry_order, original_msgstr, original_msgstr_plural,
                    comment, tcomment, occurrences, flags, obsolete, 
                    previous_msgctxt, previous_msgid, previous_msgid_plural
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
            """, (
                file_id, message_id, idx, msgstr, Json(msgstr_plural) if msgstr_plural is not None else None,
                entry.comment, entry.tcomment, Json(entry.occurrences), Json(entry.flags), is_obsolete,
                entry.previous_msgctxt, entry.previous_msgid, entry.previous_msgid_plural
            ))

        conn.commit()
        print(f"성공: '{filename}' (총 {len(po)}개 항목) DB 저장 완료.")

    except Exception as e:
        conn.rollback()
        print(f"DB 오류 발생: {e}")
    finally:
        cur.close()
        conn.close()

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("사용법: python po2pg.py <pofilename>")
        sys.exit(1)
    import_po_to_pg(sys.argv[1])
