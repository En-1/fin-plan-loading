// Смоук слоя данных прототипа 023-и7: формулы ФД §4 (вкл. M0+M1, ручные замки) на фикстурах
// + итерация 5: редактор переноса «база ± плановый запуск» (итог-абсолют, ⟲ — остаток
// заявки), компактный кг-формат и строки тултипов «Изм от "дата"» (cmpTipData).
// Итерация 7 (исправление итерации 6, 24.11): строки тултипов — изменения по направлениям
// (заявки) + переносы с комментарием, состав итерации 5 п.(а)–(б) возвращён; служебная
// подпись-пояснение тултипа — UI-слой, убрана там.
// Запуск: node specs/023-e2-design/design/smoke.js
'use strict';
const fs = require('fs');
const path = require('path');
const html = fs.readFileSync(path.join(__dirname, 'prototype.html'), 'utf8');
const m = html.match(/\/\*@@DATA_START@@\*\/([\s\S]*?)\/\*@@DATA_END@@\*\//);
if (!m) { console.error('FAIL: маркеры слоя данных не найдены'); process.exit(1); }
const src = m[1];
(0, eval)(src); // слой данных выставляет globalThis.FPDATA
const D = globalThis.FPDATA;
if (!D) { console.error('FAIL: FPDATA не выставлен'); process.exit(1); }

const t = D.selfTest();
console.log('=== смоук слоя данных (023 Э2-Д итерация 7) ===');
console.log('ok:', t.ok, ' fail:', t.fail.length);
if (t.fail.length) { t.fail.forEach(f => console.log('  FAIL:', f)); process.exit(1); }
console.log('рабочий пример (Бриллианты, ноябрь 2026):');
console.log('  ' + t.brillNov);
console.log('первый открытый месяц (дек):');
console.log('  ' + t.firstOpen);
console.log('кейсы фикстур: строк с недобором M0 (ноя): ' + t.shortNovRows + ' · строк с отрицательным ЕщеЗаяв: ' + t.negEz);
console.log('редактор переноса (итерация 5, ввод — ⋯/двойной клик с итерации 6):');
console.log('  ' + t.editorExample);
console.log('тултипы «Изм от "дата"» (строки, кг — направления + переносы):');
t.tipStrings.forEach(s => console.log('  ' + s));
console.log('балансы (месяц, Б1, Б2, Δ1, Δ2, расх):');
t.bal.forEach(b => console.log('  ' + b.key + '  ' + b.b1.toFixed(2) + '  ' + b.b2.toFixed(2) + '  ' +
  (b.d1 == null ? '—' : b.d1.toFixed(2)) + '  ' + (b.d2 == null ? '—' : b.d2.toFixed(2)) + '  ' + (b.div == null ? '—' : b.div.toFixed(2))));

// доп. проверка правдоподобия чисел (граммы, 2 знака, десятки тысяч–сотни тысяч)
const fx = D.buildFixture(1);
let min = Infinity, max = -Infinity, bad2 = 0;
fx.dirs.forEach(d => d.rows.concat(d.silverRows).forEach(r => r.planPrev.forEach(v => {
  min = Math.min(min, v); max = Math.max(max, v);
  if (Math.abs(v * 100 - Math.round(v * 100)) > 1e-6) bad2++;
})));
console.log('диапазон planPrev: ' + min.toFixed(2) + ' … ' + max.toFixed(2) + ' г; дробей >2 знаков: ' + bad2);
if (bad2 > 0) { console.error('FAIL: числа не по 2 знака'); process.exit(1); }
console.log('PASS');
