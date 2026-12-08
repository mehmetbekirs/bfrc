"""Excel çalışma kitabını (net-fx-altınsız.xlsx) repo için referansa çevirir.

Kullanım:  python tools/import_workbook.py excel/net-fx-altinsiz.xlsx
Çıktı:     excel/workbook_reference.json

Çalışma kitabı tek doğru kaynaktır. build.py bu dosyayı okur:
  * rows   -> günlük seviye/değişim arşivi (P, Q, AE, AF, Sheet3!G, AG, R, R değişimi)
  * weekly -> haftalık girdiler: swap toplamı (K+L), altın ons (X), altın pasifi (AA)
Kitabı Excel'de açıp kaydettikten sonra (hesaplanmış değerler dosyada olmalı) bu betiği çalıştırın.
"""
import json
import sys
from pathlib import Path

import openpyxl

COL = {'P': 16, 'Q': 17, 'AE': 31, 'AF': 32, 'AG': 33, 'R': 18, 'K': 11, 'L': 12, 'X': 24, 'AA': 27}


def num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def convert(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    ws, s3 = wb['data'], wb['Sheet3']
    rows, weekly, prev_r = [], [], None
    for r in range(2, ws.max_row + 1):
        d = ws.cell(r, 1).value
        if d is None:
            continue
        day = d.date().isoformat()
        g = lambda k: num(ws.cell(r, COL[k]).value)
        p, q, ae, af, ag, rr = g('P'), g('Q'), g('AE'), g('AF'), g('AG'), g('R')
        lvl_ex_gold = num(s3.cell(r, 7).value)
        if p is None:  # swap girdisi başlamadan önce Excel boş hücreyi 0 gösterir; arşivde boş kalsın
            lvl_ex_gold = None
        if p is None or ae is None:
            af = None
        if q is None:
            ag = None
        r_change = rr - prev_r if rr is not None and prev_r is not None else None
        if rr is not None:
            prev_r = rr
        rows.append([day, p, q, ae, af, lvl_ex_gold, ag, rr, r_change])
        k, l = g('K'), g('L')
        if k is not None and l is not None:
            weekly.append({'date': day, 'total': k + l, 'gold_million_ounces': g('X'),
                           'gold_liability_million_usd': g('AA')})
    stat = {'source': Path(path).name, 'last_date': rows[-1][0], 'rows': rows, 'weekly': weekly}
    return stat


if __name__ == '__main__':
    src = Path(sys.argv[1])
    out = Path(__file__).resolve().parent.parent / 'excel' / 'workbook_reference.json'
    data = convert(src)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f"{out}: {len(data['rows'])} gün, {len(data['weekly'])} hafta, son gün {data['last_date']}")
