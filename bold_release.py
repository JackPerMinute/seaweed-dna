"""Check the BOLD public release notice, without credentials or sequence requests."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import urllib.request

URL = 'https://bench.boldsystems.org/index.php/datapackages/Latest'


def release_date(page):
    dates = re.findall(r'<h2>\s*BOLD DNA Barcode Reference Library (\d{1,2}-[A-Za-z]{3}-\d{4})\s*</h2>', page, re.I)
    if (len(dates) != 1 or 'https://creativecommons.org/licenses/by-sa/4.0/' not in page
            or 'doi.org/10.5883/DP-Latest' not in page):
        raise ValueError('Check the package identifier and license before use')
    date = dt.datetime.strptime(dates[0], '%d-%b-%Y').date()
    if date > dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=1):
        raise ValueError('Invalid release date')
    return date


def main():
    with urllib.request.urlopen(URL, timeout=35) as response:
        if response.status != 200 or response.geturl() != URL:
            raise ValueError('Release page unavailable')
        current = release_date(response.read(2000000).decode('utf-8'))
    manifest = Path('bold-index.json')
    index = json.loads(manifest.read_bytes()) if manifest.exists() else {}
    installed = index.get('release')
    if installed and dt.date.fromisoformat(installed) > current:
        raise ValueError('Check unexpected rollback')
    print('BOLD latest', current, 'stored', installed or 'pending')
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
            print('release=' + current.isoformat(), file=out)
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as summary:
            print(f'[BOLD reference library]({URL}) · {current}', file=summary)
            print('\nStored release matches.' if installed == current.isoformat()
                  else '\nNew package pending review. No data was replaced.', file=summary)


if __name__ == '__main__':
    main()
