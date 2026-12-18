# 국내 해조류 DNA 서열 DB (Korean Seaweed DNA Sequence DB)

> **프로젝트 목표 (에이전트 및 참여자 필독)**
> 이 저장소는 연구실이 직접 검토·수정한 한국 해조류 서열 DB이다.
> 자동 수집은 **원자료만** 바꿀 수 있다.
> 연구실 수정본은 저장소에 **파일로써 자동으로 쌓이고**, 자동 수집이 덮어쓰면 안 된다.
> 다운로드 파일은 **‘원자료에 수정본을 반영한 결과’**로 다룬다.

---

## 1. 현재 운영 범위 (2026년판 기준)

- **대상 종목록**: 『2026년 국가 해양수산생물 종목록집』 해양식물 편 **950종** (홍조류 590 · 갈조류 210 · 녹조류 150)
- **통합 원자료 출처 (3종)**:
  - **NCBI Nucleotide**: 758종 · 536,245건 (로컬 샤드 488,950건 + 요청 시 수신 47,202건 + 프로젝트 대표 93건)
  - **BOLD Systems**: 512종 · 9,670건 (주간 공개 Parquet에서 선별)
  - **SILVA Parc**: 423종 · 4,347구간 (SSU 144판 2,662건 + LSU 138.2판 1,685건)
- **자동 수집 주기**: 매일 1회 (KST 04:23 MBRIS → 04:38 NCBI → 04:53 BOLD 점검 → 05:23 SILVA 확인)
- **한 페이지 전체 구조 설명서**: [ARCHITECTURE.md](ARCHITECTURE.md)
- **국제 해조류 DB 비교표 및 등재 준비 현황**: [DATABASE_BENCHMARK.md](DATABASE_BENCHMARK.md)

---

## 2. 연구실 수정본 운영 원칙 (항상 인지할 4가지)

1. **무엇을 고칠 수 있나 (`kind`)**
   - `sequence`: 염기서열 또는 FASTA 헤더 교정 (사이트 `서열 수정` 탭의 `이 이력 백업` JSON을 그대로 제출 단위로 사용)
   - `taxonomy`: 오동정 서열의 기준 학명 재지정
   - `exclude`: 오염·키메라·오류 서열을 검색/다운로드에서 제외 (원자료 삭제가 아니라 제외 표시로 누적해 재수집 차단)
2. **누가 승인하나**
   - `curations/` 폴더에 제출된 수정본은 `.github/CODEOWNERS`에 지정된 책임자(교수님/관리자)의 PR 승인 후에만 반영됩니다.
   - PR 시 `.github/workflows/curations.yml`이 파일 형식·SHA-256 무결성·등록번호 유효성을 자동 검증합니다.
3. **NCBI 원본이 바뀌면 연구실 수정본은 어떻게 하나**
   - 모든 수정본은 수정 당시 원본의 `originalHash`와 버전 포함 등록번호(`PX555716.1`)를 보관합니다.
   - `curations_build.py`가 현재 원자료와 대조해 상태를 자동 판정합니다:
     - `active`: 원본 변화 없음 → 수정본 그대로 적용
     - `needs_recheck`: NCBI 버전 상승 또는 원본 변경 감지 → 수정본을 덮어쓰거나 삭제하지 않고 **재검토 필요**로 표시
     - `retired`: 현행 원자료 목록에서 사라짐 → 이력 보존 상태로 격리
4. **외부 공개 여부 및 Private → NAS 이관 원칙**
   - 당장은 GitHub를 유지하되, **미공개 연구실 수정본은 Private 저장소(또는 비공개 브랜치/저장소)**에서 관리합니다.
   - 각 수정본 JSON의 기본 공개 범위는 `"visibility": "lab"`(비공개)입니다. 공개용 빌드(`curations_build.py --visibility public`)에는 `"visibility": "public"`으로 명시 승인된 건만 포함되며, 연구실 전용/NAS 빌드(`--visibility all`)에는 전체 연구실 수정본이 포함됩니다.
   - 추후 프로젝트 전체를 **연구실 NAS**로 이전할 때는 `site/index.html`을 수정하지 않고 `window.SWDB_CONFIG`의 `curationsEndpoint`·`boldEndpoint`·`silvaEndpoint`·`mbrisEndpoint`만 NAS 내부 경로로 연결하면 즉시 전환됩니다.

---

## 3. 수정 1건 반영 및 검증 명령

```sh
# 1) 연구실 수정본 검증 및 색인 생성 (공개용: --visibility public / 연구실·NAS용: --visibility all)
python3 -B curations_build.py --visibility all

# 2) 대표 대조군 16종(AlgaeBase 수동 대조용) 정합성 검사
python3 -B check_gold_species.py --site /path/to/rebuilt/site
```

---

## 4. 작업 습관

- 변경은 **한 번에 하나의 주제**만 진행합니다.
- 변경 후 반드시 브라우저로 실제 동작을 확인합니다.
- 커밋 메시지에는 **무엇을 왜 바꿨는지** 명확히 기록합니다.
