# 국내 해조류 서열 탐색기
site/index.html을 브라우저에서 열면 저장된 NCBI 공개 기록을 조회할 수 있습니다. Python 3.11 이상에서 의존성 없이 python3 update.py를 실행한 뒤 새로고침하세요.

## GitHub Pages
새 공개 저장소의 main 루트에 이 패키지의 내용만 넣으세요. 숨김 폴더 .github도 포함합니다. Settings → Pages → Source에서 GitHub Actions를 선택합니다. main에 Actions의 커밋이 허용되어야 합니다. Actions → Marine data → Run workflow로 처음 배포합니다. 매시 02분부터 5분 간격으로 자동 갱신을 예약합니다. GitHub Actions 상황에 따라 실행이 지연되거나 건너뛸 수 있습니다. 최초 실행 후 Pages URL에서 확인하세요.
https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages

## 데이터
공개 NCBI 종 표본 세 개에서 각각 nuccore Organism:noexp, rbcL Gene Name, 원기록 500–3000 bp를 적용해 앞 3건씩 추가 탐색합니다. 기존 accession은 버전을 떼고 매번 다시 받습니다. 별도 대조용 6건도 갱신합니다. 상위 3건 밖의 신규 등록을 모두 감지하지는 않습니다. gene 주석이 없는 경우 단백질 설명으로 추정하고 원래 헤더를 유지합니다. 조회 건수는 중복 제거 후 검증한 등록번호 수입니다. 성공한 일괄 조회만 반영합니다. 누락 또는 CDS 선택 모호성 등은 실패로 처리하고 기존 데이터를 표시합니다. 실패 시 미완료 집계는 —로 표시합니다. 직전 변경본은 site/previous.js와 git 기록에 보관합니다. 워크플로 자체가 시작되지 않거나 게시에 실패하면 기존 사이트는 이전 상태를 유지합니다.
https://www.ncbi.nlm.nih.gov/nuccore/
