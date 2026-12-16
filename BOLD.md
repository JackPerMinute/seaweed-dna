# BOLD 공개 서열의 출처와 갱신

이 저장소의 BOLD 자료는 [BOLD DNA Barcode Reference Library](https://doi.org/10.5883/DP-Latest)의 공개 주간판에서 국내 해조류 기준 학명에 맞는 기록을 선별한 것입니다. DOI가 가리키는 파일은 매주 달라집니다. 사용한 판의 날짜는 [목록](bold-index.json)의 release와 BOLD TXT 헤더에 남깁니다. 자료를 검색용으로 색인하고 압축했으며, 내려받을 때 FASTA로 변환합니다. 정렬용 기호와 대소문자, 모호한 염기 기호를 유지합니다. 화면의 길이는 정렬용 기호를 뺀 길이이며 BOLD basecount는 A, C, G, T의 개수입니다. 원래 등록번호와 BOLD Process ID, 표본별 마커를 구분합니다.

## 출처 표시

BOLD Systems, International DNA Barcoding community 및 레코드별 자료 제공자와 표본 소유기관에 귀속됩니다. 원자료의 기여 기관에는 Canada Foundation for Innovation Major Science Initiatives Fund, Genome Canada & Ontario Genomics, New Frontiers in Research Fund – Transformation, Ontario Ministry of Colleges and Universities가 포함됩니다.

추출한 BOLD 자료에는 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)을 적용합니다. 출처와 가공 내역을 표시하고 해당 가공 자료를 같은 조건으로 공유해 주세요. 기록별 소유자의 이용 조건이 있으면 해당 조건이 우선합니다. 논문에는 사용한 판과 열람일, Process ID, Sample ID, 마커, 표본기관, 등록번호, 연결된 연구의 DOI 등 확인 가능한 식별자를 함께 인용하세요. [BOLD 인용 안내](https://boldsystems.org/about/citation/)와 [배포 조건](https://bench.boldsystems.org/index.php/datapackages/Latest)을 확인하세요.

Ratnasingham S et al. (2024). BOLD v4: A Centralized Bioinformatics Platform for DNA-Based Biodiversity Data. In *DNA Barcoding: Methods and Protocols*, 403–441. Springer.

## 갱신과 점검

- 공식 배포 페이지에서 판과 이용 조건을 대조하고 로그인한 계정으로 해당 판의 Parquet 파일을 받습니다. 원본은 저장소 밖에 둡니다. 발급 링크, 세션, 계정 정보는 저장소와 로그에 남기지 않습니다.
- 별도 작업본에서 Python과 DuckDB로 아래 명령을 실행합니다. 실제 파일명과 배포일을 사용합니다. 전체 행 수와 배포 페이지 수치를 대조하고 이용 조건이 변경되면 반영을 중단합니다.

      python3 bold_package.py --license-confirmed --release YYYY-MM-DD /path/to/BOLD_Public.DD-Mon-YYYY.parquet
      python3 bold_review.py --old /path/to/previous

- 첫 반영 때는 --old 옵션을 생략합니다. bold-index.json과 해당 파일에서 참조하는 bold-data의 압축 묶음만 함께 교체합니다. 공개 자료에서 빠진 기록은 새 판에 남기지 않습니다. 철회나 오류가 의심되는 기록은 출처를 확인합니다.
- 공개 검색, 각 출처의 TXT와 인용, 중복 보존·제외, 이전 TXT 비교를 확인합니다. GitHub의 일일 BOLD 검사는 이미 선별한 저장본의 건수·식별자·길이·체크섬을 검사합니다. 공식 배포본을 받는 작업은 별도로 이루어집니다. 오류 시 기존 저장본과 NCBI 서비스는 유지합니다.
