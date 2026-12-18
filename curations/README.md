# 연구실 수정본 제출 폴더 (`curations/`)

이 폴더에는 사이트의 **서열 수정 → 이 이력 백업** 버튼으로 저장한 `SWDB-LAB-1` JSON 파일을 수정 1건당 1개 파일로 누적합니다.

## 규칙
- **자동 수집은 이 폴더를 수정하거나 덮어쓰지 않습니다.**
- 기존 수정본 파일을 삭제·덮어쓰기하지 않고, 새 수정이 필요하면 새 JSON 파일을 추가합니다(append-only).
- 파일명 권장 형식: `<등록번호>_<YYYYMMDD>_<짧은해시>.json` (예: `PX555716.1_20261218_a1b2c3d4.json`)
- 선택 메타데이터(`curation` 객체, 생략 시 기본값 적용):
  ```json
  "curation": {
    "kind": "sequence",
    "visibility": "lab",
    "approved_by": "교수님 또는 책임자",
    "approved_at": "2026-12-18"
  }
  ```
  - `kind`: `"sequence"` (기본값, 서열/헤더 수정) | `"taxonomy"` (학명 재지정) | `"exclude"` (오염/오류 제외)
  - `visibility`: `"lab"` (기본값, Private/NAS 연구실 전용) | `"public"` (공개 사이트 반영 승인)

## 검증 및 색인 생성
```sh
python3 -B curations_build.py --visibility public   # 공개 사이트용
python3 -B curations_build.py --visibility all      # Private / 연구실 NAS용
```
