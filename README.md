# PostgreSQL `gettext`(.po) 번역 데이터 통합 및 AI 자동화 파이프라인 구축 보고서

## 1. 프로젝트 개요 및 목표
* **배경**: 다수의 `.po` 파일에 동일한 `msgid`가 중복 존재하며, 파일별로 상이한 번역(`msgstr`)과 미검수(`fuzzy`), 미번역(`empty`) 항목이 혼재되어 일관성 유지 및 수작업 관리에 한계가 발생함.
* **목표**:
  1. 분산된 `.po` 파일을 중앙 PostgreSQL 데이터베이스로 정규화하여 무손실 적재 및 통합 관리.
  2. 중복 `msgid`의 상충 번역을 통일하고, 확정된 번역 스타일을 기반으로 Gemini API를 활용한 자동 번역 및 문법 검증 파이프라인 구축.
  3. 최종 검수 완료된 데이터를 원본 `.po` 파일의 구조·순서·주석을 유지한 채 무결성 있게 재출력.

---

## 2. 시스템 아키텍처 및 데이터 모델링
파일의 물리적 구조(순서, 헤더, 주석)와 번역 데이터(`msgid`/`msgstr`)를 분리하여, 중앙에서 번역을 수정하면 모든 `.po` 파일에 일괄 반영되면서도 각 파일의 고유 메타정보가 유실되지 않도록 **3개 테이블로 정규화**함.

* **`po_files`**: 파일별 상단 헤더 주석, 메타데이터(`Plural-Forms`, `Content-Type` 등 `JSONB`), 줄바꿈 너비(`wrapwidth=78`), 인코딩 정보 보존.
* **`po_messages` (통합 번역 사전)**: `(msgctxt, msgid, msgid_plural)`를 복합 유니크 키로 설정해 중복을 제거하고, 확정 번역문(`msgstr`, `msgstr_plural`) 및 검수 상태(`is_reviewed`)를 중앙 관리.
* **`po_file_entries` (파일별 매핑 테이블)**: 파일 내 원래 항목 순서(`entry_order`), 파일별 원본 번역 이력(`original_msgstr`), 주석(`comment`, `tcomment`), 소스 위치(`occurrences`), 플래그(`fuzzy`, `c-format`), 폐기 여부(`obsolete`), 이전 원문 이력(`#| previous_msgid`) 보존.

---

## 3. 단계별 수행 내역 및 주요 산출물

### 1단계: PO ↔ PostgreSQL 양방향 무손실 변환기 구축
* **`po2pg.py`**: `polib`를 활용해 기존 `.po` 파일을 파싱하여 DB에 적재. `metadata_is_fuzzy` 등의 비표준 반환 타입을 순수 `bool`로 정규화하여 데이터 무결성 확보.
* **`pg2po.py`**: DB의 통합 번역을 기반으로 원본 순서대로 `new-<filename>` 생성. `is_reviewed = TRUE`인 항목은 출력 시 `fuzzy` 플래그와 `#| ` 이전 원문 이력을 자동 제거하고, 미검수 항목은 원본 상태를 유지.

### 2단계: 기존 데이터 정제 및 웹 기반 검수 도구 개발
* **확정 번역 일괄 승격**: 파일 간 충돌이 없고 `fuzzy` 및 이전 원문 이력이 없는 정상 번역 항목을 SQL로 일괄 식별하여 `is_reviewed = TRUE`로 자동 분류.
* **`conflict_resolver-v3.py`**: 동일 `msgid`에 대해 파일별로 다르게 번역된 충돌 항목만 추출하여 동일 번역끼리 그룹화하고, 브라우저에서 키보드 단축키만으로 번역을 통일할 수 있는 경량 웹 GUI 도구 구축.
* **`fuzzy_resolver-v4.py`**: 변경 전후 원문(`#| previous_msgid` vs `msgid`)을 비교하며 검수하고, 단건 Gemini API 호출 및 토큰 사용량(입력/출력/thinking)을 실시간 확인할 수 있는 Flask 기반 검수 앱 구축.

### 3단계: AI 번역 지침 수립 및 배치 자동화 (`batch_translate.py`)
* **도메인 특화 시스템 프롬프트 설계**: 현업 DBA 및 시스템 엔지니어를 대상으로 하는 문체 규칙(오류·상태 메시지의 명사형 간결 종결, CLI 도움말 하십시오체, GUC 설정 명사구 종결), 번역투 제거, 기술 용어 표준(예: `build`→빌드, `duplicate`→복제, `private key`→개인키)을 프롬프트에 명시.
* **한국어 복수형 처리**: `Plural-Forms: nplurals=1; plural=0;` 규칙에 따라 `msgid_plural` 항목도 자연스러운 단수형 한국어 문장 1개로 통일하여 `msgstr_plural` (`{"0": "..."}`)에 반영.

---

## 4. 토큰 최적화 및 비용 성과
초기 가용 예산 **20,000원** 범위 내에서 전체 미번역·`fuzzy` 항목의 일괄 자동 번역을 완료하기 위해 API 호출 구조를 최적화하였으며, **총 약 18만 토큰(예상 청구액 약 400원대, 초기 예산의 약 2% 수준)**만으로 전체 작업을 마무리함.

| 최적화 전략 | 구현 내용 | 비용 및 성능 효과 |
| :--- | :--- | :--- |
| **50건 단위 배치 처리** (`batch_translate.py`) | 단건 호출 대신 `is_reviewed = FALSE` 항목을 50건 단위 JSON 배열로 묶어 구조화된 출력(`response_schema`)으로 일괄 요청 | 매 호출마다 반복 전송되는 `SYSTEM_PROMPT` 입력 토큰을 **1/50 수준으로 압축** |
| **무상태(Stateless) 호출 유지** | 대화 이력이 누적(`O(N²)`)되는 채팅 세션 대신 독립 호출 방식을 유지 | 불필요한 컨텍스트 누적 비용 차단 및 앞선 번역 오류의 전이 방지 |
| **추론(Thinking) 예산 최소화** | `thinking_level="low"` 설정 적용 | 짧은 기술 문자열 번역에 불필요한 과도한 사고 토큰 발생을 억제하여 **출력 단가 비중 최소화** |

---

## 5. 주요 트러블슈팅 및 품질 검증 결과

| 이슈 항목 | 원인 분석 | 해결 방안 |
| :--- | :--- | :--- |
| **C `printf` 위치 지정자 검증 오류** | 한국어 어순 변경을 위해 `%2$s`, `%1$s`를 사용한 정상 번역이 단순 문자열 비교 검증에서 보류 처리됨 | 위치 번호(`1$`, `2$`)와 기본 포맷 타입을 분리 파싱하여 인자 개수 및 타입 일치 여부를 정밀 검증하도록 로직 개선 |
| **리터럴 퍼센트(`%%`) 오탐** | `%.2f%% of` 구문의 `% o`를 8진수 서식 지정자로 오인하여 포맷 개수 불일치 발생 | 정규식 최상단에 `%%\|` 패턴을 추가하여 리터럴 퍼센트 기호를 선제 필터링 |
| **정밀도 별표(`%.*s`) 인자 순서 충돌** | `%.*s`는 길이(`int`)와 문자열(`char*`) 2개 인자를 소비하므로 위치 지정자(`$`) 결합 시 GNU `msgfmt` 컴파일 오류 발생 | 별표(`*`)가 포함된 포맷 스트링은 어순 변경 및 `$` 사용을 금지하고 원문 순서를 고정하도록 프롬프트 및 검증 코드에 강제 규칙 적용 |

### 최종 무결성 검증 (`msgfmt` / `msgunfmt`)
* 생성된 모든 `new-*.po` 파일에 대해 `msgfmt -c` 컴파일 검사를 수행하여 `c-format` 구문 오류 0건 달성.
* 기존 `.po`와 신규 `.po`를 각각 `.mo`로 컴파일 후 `msgunfmt`로 역컴파일하여 `diff` 비교함으로써, 줄바꿈(wrapping) 등 불필요한 서식 차이를 배제한 순수 런타임 번역 데이터의 정합성 검증 완료.

---

## 6. 향후 운영 방안
* 신규 PostgreSQL 버전 릴리스 시 `msgmerge --width=78`로 `.pot` 템플릿을 병합한 뒤, `po2pg.py` → `batch_translate.py` → `pg2po.py` 순으로 실행하여 추가된 `fuzzy` 및 미번역 항목을 동일한 용어·문체 기준으로 신속하게 현행화 가능.

### 작업 개요

```bash
# 데이터베이스 접속 환경 설정 (필요하다면, 비밀번호는 ~/.pgpass 파일에 지정)
vi database-pg.env
# 테이블 drop  & create
psql transpo < db_tables.sql
# pot file download
sh potdown.sh
# 기본 kopo 파일 기반 새 pot 파일 기준 새 kopo 파일 만들기
for i in `ls *.pot`; do kopo=`echo $i | sed -e 's/\.pot$/-ko.po/g'`; msgmerge oldkopo/$kopo $i > $kopo; done
# 만들어진 kopo 파일을 db에 넣기
for i in `ls *-ko.po`; do python po2pg.py $i; done
# db에 들어간 자료들 가운데, 지워야할 것들과 이미 번역 완료된 것들을 제외 처리하기
psql transpo < clean_messages.sql
# gemini key 지정
export GEMINI_API_KEY=...brabrabra...
# 한번에 50개씩 LLM으로 번역하기
python batch_translator.py
# db에 있는 자료 기반으로 다시 kopo 파일 다시 만들기
for i in `ls *-ko.po`; do python pg2po.py $i && mv -f new-$i $i; done
# msgfmt 으로 생성된 파일 체크
sh mkmo.sh
```

