# 연구실 교정·제외 이력 제출 폴더 (`curations/`)

이 폴더에는 사이트에서 내보낸 `SWDB-LAB-1` JSON 파일을 교정·제외 1건당 1개 파일로 누적합니다. 교수님 또는 책임자가 승인한 이력과 DB 열람은 모두 공개합니다. [프로젝트 운영 원칙](../README.md)과 [DB 구조 설명](../ARCHITECTURE.md)을 따릅니다.

## 규칙

- **염기서열 본문 무수정(Immutable Sequence)**. NCBI·BOLD·SILVA 원본 염기서열을 100% 그대로 유지합니다.
- 허용 교정 유형은 두 가지입니다.
  - `taxonomy` · 학명·분류군·유전자명 등 이름 오류 교정. 교정값은 메타데이터로 적용합니다.
  - `exclude` · 오동정·오염·키메라 등의 검색·다운로드 제외 표시. 원자료 및 제외 결정은 보존합니다.
- **자동 수집은 이 폴더를 수정하거나 덮어쓰지 않습니다.**
- 기존 교정·제외 파일을 영구 보존하고, 새 결정이 필요하면 새 JSON 파일을 추가합니다(append-only).
- 교정 당시 원본 식별자(버전 포함 등록번호 등)와 SHA-256 `originalHash`를 보관합니다. 자동 수집 후에도 학명·이름 교정과 제외 결정이 유지되며, 원본 본문·버전의 변경은 `needs_recheck` 상태로 자동 표시하여 재검토합니다. 원본이 계속 일치하면 `active`, 현행 원자료 목록에서 사라지면 `retired`로 관리합니다.
- API 키·토큰 및 교수님 원본 엑셀 파일은 비공개로 유지합니다.
- 권장 파일명은 `<등록번호>_<YYYYMMDD>_<짧은해시>.json`입니다(예: `PX555716.1_20261218_a1b2c3d4.json`).
- 제출 JSON에 포함되는 `curation` 교정 메타데이터 예시(학명 교정).
  ```json
  {
    "curation": {
      "kind": "taxonomy",
      "visibility": "public",
      "species": "교정된 학명",
      "approved_by": "교수님 또는 책임자",
      "approved_at": "2026-12-19"
    }
  }
  ```
  - `kind`는 교정 내용에 따라 `"taxonomy"` 또는 `"exclude"`를 지정합니다.
  - `visibility`의 기본값은 `"public"`입니다. 모든 승인된 교정·제외 이력을 공개 색인에 반영합니다.

## 검증 및 색인 생성

```sh
python3 -B curations_build.py --visibility public
```
