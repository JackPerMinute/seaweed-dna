# 해조류·조류 생물학 DB 비교표 및 국제 등재(Database Commons) 준비 현황

기준일: 2026-12-18 · 참고 포털: [Database Commons (CNCB-NGDC)](https://ngdc.cncb.ac.cn/databasecommons/)

이 문서는 Database Commons에 등재되었거나 조류학(Phycology)·해양생물학에서 널리 쓰이는 주요 데이터베이스와 **우리 DB(가제: 국내 해조류 DNA 서열 DB)**를 비교해 **차별점·추가 연동 후보·향후 국제 등재 체크리스트**를 정리한 문서입니다.

---

## 1. 주요 해조류·조류·서열 데이터베이스 비교표

| 데이터베이스 | 운영 기관 | 주요 데이터 유형 | 분류군 범위 | 갱신 방식 | 전문가 큐레이션 | 우리 DB 대비 한계 / 차이점 |
|---|---|---|---|---|---|---|
| **우리 DB (가제)** | 국내 연구실 (예정) | **NCBI·BOLD·SILVA 통합 염기서열 + 연구실 수정본 Overlay** | **한국 해양기록 해조류 950종** (홍조·갈조·녹조) | **매일 자동 수집** (NCBI·SILVA·MBRIS) + 주간 BOLD | **O** (`curations/` 승인 누적, `gold_species.json` 16종 대조) | **국가 공식 종목록(MBRIS 2026) + 3출처 통합 + 연구실 수정본 반영 다운로드 + 정적/NAS 무중단 구조** |
| **AlgaeBase** | University of Galway | 분류·학명·이명·분포·문헌 | 전 세계 조류 전반 | 지속 수동 갱신 | **O** (세계 표준 분류) | DNA 염기서열 자체를 통합 저장·일괄 다운로드하는 DB가 아님 (우리 DB의 분류 대조 기준) |
| **NCBI GenBank / Nucleotide** | NCBI (NIH) | 모든 공개 염기서열 원시 아카이브 | 전 생물 | 실시간 제출 | 낮음 (제출자 의존, 오동정·이명 혼재) | 국내 종목록 기준 필터·국명·이명 통합 검색·연구실 교정본 관리 기능 없음 |
| **BOLD Systems** | CBG (Univ. of Guelph) | DNA 바코드 마커(COI, rbcL 등) + 표본 메타데이터 | 전 생물 | 주간 공개판(Parquet) | 부분적 | 바코드 마커 위주(전장/rRNA 제한), 한국 종목록·국명·SILVA 통합 불가 |
| **SILVA** | DSMZ (Leibniz) | 정렬·절단된 SSU/LSU rRNA | 진핵·원핵 전반 | 버전별 비정기 배포 | **O** (rRNA 정렬·분류) | rRNA(16S/18S/23S/28S) 전용. rbcL·COI 등 핵심 해조류 마커 미포함 |
| **PR2** | 국제 컨소시엄 | 진핵생물 18S/16S rRNA 참조 서열 | 원생생물·조류 rRNA | 버전별 배포 | **O** (계통 수동 검수) | 진핵 rRNA 특화(메타바코딩용). 대형 해조류 단백질 코딩 마커 미포함 (**향후 rRNA 보조 후보**) |
| **PhycoCosm** | DOE JGI | 조류 비교유전체·주석·다중오믹스 | 유전체 해독 완료 조류(소수 종) | 프로젝트별 갱신 | **O** | 전장 유전체 완성 종 위주라 950종 규모 마커·동정 서열 포괄 불가 |
| **realDB** | 학술 연구팀 | 홍조류 유전체·전사체 | **홍조류(Rhodophyta) 전용** | 비정기 | **O** | 갈조·녹조 미포함, 소수 대표 종 중심 |
| **OGDA** | 학술 연구팀 | 조류 세포소기관(엽록체·미토콘드리아) 유전체 | 조류 소기관 유전체 | 비정기 | **O** | 핵 유전자·부분 마커(rbcL/ITS/COI 단편) 미포함 |
| **Hawaiian Algal Database** | Univ. of Hawaii | 지역 해조류 표본 사진 + DNA 바코드 | **하와이 해조류 한정** | 수동 갱신 | **O** | **우리 DB와 가장 유사한 지역 해조류 모델**이나, 일일 국제 DB 자동 수집·다출처 통합·버전 추적 없음 |
| **CNCB GenBase** | CNCB-NGDC (중국) | 공개 염기서열·바코드·유전체 아카이브 | 전 생물 (동아시아 비중 높음) | 실시간 제출 | 제출 검수 | 중국·동아시아 해조류 신규 서열이 NCBI보다 먼저 공개되는 사례 존재 (**향후 4번째 출처 후보**) |

---

## 2. 우리 DB의 학술적 차별성 (논문·등재 핵심 포인트)

1. **국가 단위 공식 종목록(MBRIS 2026, 950종) 기반 완전성**: 단순 키워드 수집이 아니라 950종 전체의 연결·미확인·개별 검토 상태를 투명하게 추적합니다.
2. **3대 국제 서열 DB(NCBI · BOLD · SILVA) 단일 통합 + 출처별 중복 검증**: 동일 표본·동일 전체 서열이 확인된 NCBI·BOLD만 합치고, SILVA rRNA 구간은 RNA/DNA 선택을 지원하며 모든 FASTA 헤더에 출처와 라이선스·인용 정보를 보존합니다.
3. **자동 수집(Raw)과 연구실 큐레이션(Overlay)의 물리적 분리**: 매일 새벽 원자료가 자동 갱신되면서도 연구실이 승인한 수정본(`curations/`)은 절대 덮어쓰지 않으며, 원본 변경 시 `originalHash`로 재검토 필요 상태를 자동 감지합니다.
4. **장기 지속성(Zero-Downtime Sustainability)**: Database Commons에서 다수의 대학 연구실 DB가 서버 종료로 사라지는 문제를 해결하기 위해, GitHub Pages(무료·무중단 공개)와 연구실 NAS(`nas_server/`, `SWDB_CONFIG` 무수정 전환)를 결합했습니다.

---

## 3. 향후 Database Commons 정식 등재 체크리스트

| 항목 | 현재 상태 | 향후 확정할 사항 |
|---|---|---|
| **정식 영문 명칭 및 약어 (Acronym)** | 가제 (미정) | 교수님·연구실과 협의 후 영문명·약어 확정 |
| **영구 공개 도메인 / 기관 URL** | 임시 (`jackperminute.github.io/seaweed-dna/`) | 연구실 공식 GitHub Organization 또는 대학/기관 도메인 결정 |
| **영문 1~3문장 소개 및 How to Cite** | 한국어 중심 | 영문 소개·인용 문구 및 KR/EN 전환 UI 추가 |
| **분류군·데이터 유형 표준 태그** | 준비 완료 | `Rhodophyta`, `Phaeophyceae`, `Chlorophyta`, `DNA barcode`, `rRNA`, `Curated nucleotide sequences` |
| **대표 대조군 검증 (`gold_species.json`)** | 16종 자동 색인 일치 (수동 `0/16`) | AlgaeBase 수동 대조 완료 |
| **연구실 큐레이션 실데이터 누적** | 파이프라인·E2E 완료 (`0건`) | 실사용 시점부터 승인 수정본 누적 |
| **4번째 원자료 출처 검토** | 후보 선정 완료 | **CNCB GenBase** (동아시아 신규 서열) / **PR2** (진핵 rRNA) 우선 검토 |
| **논문 발표 (PubMed ID / DOI)** | 추후 진행 | *Database*, *Algae*, *NAR* 등 투고 후 Database Commons 제출 |
